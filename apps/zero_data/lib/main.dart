import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'catalog.dart';
import 'dataset_editor.dart';
import 'design.dart';
import 'editors.dart';
import 'l10n.dart';
import 'platform_web.dart' if (dart.library.io) 'platform_io.dart' as platform;
import 'procedural_editor.dart';
import 'save_web.dart' if (dart.library.io) 'save_io.dart' as files;
import 'visual_editors.dart';

enum _BuilderMode { tables, scenarios }

void main([List<String> args = const []]) {
  String? apiUrl;
  String apiToken = '';
  for (final arg in args) {
    if (arg.startsWith('--api-url=')) {
      apiUrl = arg.substring('--api-url='.length);
    } else if (arg.startsWith('--api-token=')) {
      apiToken = arg.substring('--api-token='.length);
    }
  }
  ZeroApi? initialApi;
  if (apiUrl != null && apiUrl.isNotEmpty) {
    initialApi = ZeroApi(baseUrl: apiUrl)..configure(apiUrl, apiToken);
  }
  final savedLang = platform.loadLang();
  if (savedLang != null) setAppLang(savedLang);
  runApp(
    ZeroDataApp(
      api: initialApi,
      sidecarMode: apiUrl != null && apiUrl.isNotEmpty,
    ),
  );
}

class ZeroDataApp extends StatelessWidget {
  const ZeroDataApp({super.key, this.api, this.sidecarMode = false});
  final ZeroApi? api;
  final bool sidecarMode;
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<AppLang>(
    valueListenable: appLang,
    builder: (context, _, _) => MaterialApp(
      title: 'Zero-Data',
      debugShowCheckedModeBanner: false,
      theme: workspaceTheme(),
      home: Workspace(api: api, sidecarMode: sidecarMode),
    ),
  );
}

class Workspace extends StatefulWidget {
  const Workspace({super.key, this.api, this.sidecarMode = false});
  final ZeroApi? api;
  final bool sidecarMode;
  @override
  State<Workspace> createState() => _WorkspaceState();
}

class _WorkspaceState extends State<Workspace> {
  late final _api = widget.api ?? ZeroApi();
  final _prompt = TextEditingController();
  Json _schema = emptySchema(),
      _health = {},
      _aiStatus = {},
      _preview = {},
      _benchmark = {};
  Json _proceduralPreview = {};
  Json _execution = {};
  List<dynamic> _qualityNotes = [];
  List<Json> _sources = [], _jobs = [];
  Map<String, String> _fieldErrors = {};
  final List<String> _undoStack = [], _redoStack = [];
  late String _schemaCheckpoint = jsonEncode(_schema);
  bool _busy = false,
      _connected = false,
      _refreshing = false,
      _previewBusy = false,
      _benchmarkBusy = false,
      _dirty = false;
  CancelToken? _previewCancel, _benchmarkCancel;
  int _pageIndex = 0, _revision = 0, _previewRows = 10;
  _BuilderMode _builderMode = _BuilderMode.tables;
  String? _connectionError;
  Timer? _poll, _draftTimer;
  void Function()? _unlistenRoute;
  final Map<String, StreamSubscription<Json>> _sseSubs = {};
  final Map<String, int> _sseRetries = {};

  static const _routes = ['#/builder', '#/documents', '#/exports'];

  @override
  void initState() {
    super.initState();
    if (widget.api == null) {
      final draft = platform.loadDraft();
      if (draft != null && draft.isNotEmpty) {
        try {
          final decoded = jsonDecode(draft);
          if (decoded is Json && decoded['tables'] is List) {
            _schema = decoded;
            _schemaCheckpoint = jsonEncode(_schema);
          }
        } catch (_) {}
      }
      final route = platform.currentRoute();
      final idx = _routes.indexOf(route);
      if (idx >= 0) _pageIndex = idx;
      _unlistenRoute = platform.listenRoute((hash) {
        final next = _routes.indexOf(hash);
        if (next >= 0 && next != _pageIndex && mounted) {
          setState(() => _pageIndex = next);
        }
      });
    }
    unawaited(_run(_connect, quiet: true));
  }

  @override
  void dispose() {
    _poll?.cancel();
    _draftTimer?.cancel();
    _previewCancel?.cancel();
    _benchmarkCancel?.cancel();
    _unlistenRoute?.call();
    for (final sub in _sseSubs.values) {
      unawaited(sub.cancel());
    }
    _sseSubs.clear();
    platform.setDirtyWarning(false);
    _prompt.dispose();
    _api.close();
    super.dispose();
  }

  void _setPage(int index) {
    setState(() => _pageIndex = index);
    if (widget.api == null && index >= 0 && index < _routes.length) {
      platform.pushRoute(_routes[index]);
    }
  }

  void _markDirty() {
    if (!_dirty) {
      _dirty = true;
      platform.setDirtyWarning(true);
    }
    if (widget.api == null) {
      _draftTimer?.cancel();
      _draftTimer = Timer(const Duration(milliseconds: 800), () {
        platform.saveDraft(jsonEncode(_schema));
      });
    }
  }

  void _pushUndoCheckpoint() {
    final encoded = jsonEncode(_schema);
    if (encoded != _schemaCheckpoint) {
      _undoStack.add(_schemaCheckpoint);
      if (_undoStack.length > 30) _undoStack.removeAt(0);
      _redoStack.clear();
      _schemaCheckpoint = encoded;
    }
  }

  void _undoSchema() {
    if (_undoStack.isEmpty) return;
    _redoStack.add(jsonEncode(_schema));
    final prev = jsonDecode(_undoStack.removeLast()) as Json;
    _schemaCheckpoint = jsonEncode(prev);
    _replaceSchema(prev, rebuild: true, recordHistory: false);
  }

  void _redoSchema() {
    if (_redoStack.isEmpty) return;
    _undoStack.add(jsonEncode(_schema));
    final next = jsonDecode(_redoStack.removeLast()) as Json;
    _schemaCheckpoint = jsonEncode(next);
    _replaceSchema(next, rebuild: true, recordHistory: false);
  }

  void _message(String text) {
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
    }
  }

  Future<void> _run(
    Future<void> Function() action, {
    bool quiet = false,
  }) async {
    if (_busy) return;
    setState(() => _busy = true);
    try {
      await action();
    } catch (error) {
      if (error is CancelledException) return;
      if (!mounted) return;
      final text =
          error is ApiException ||
              error is FormatException ||
              error is StateError
          ? '$error'
          : tr(
              'Could not read or write the file. Check permissions, disk space and the backend.',
              'Не вдалося прочитати або записати файл. Перевірте права, місце на диску та бекенд.',
            );
      if (error is ApiException) {
        _parseFieldErrors(error.message);
      }
      if (quiet) {
        setState(() => _connectionError = text);
      } else {
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: Text(tr('Action needs attention', 'Дія потребує уваги')),
            content: SingleChildScrollView(child: SelectableText(text)),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: Text(tr('Close', 'Закрити')),
              ),
            ],
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  void _parseFieldErrors(String message) {
    final parsed = <String, String>{};
    final tableRegex = RegExp(
      r'tables\[(\d+)\]\.fields\[(\d+)\](?:\.[^:]*)?:\s*(.+)',
    );
    final tables = _schema['tables'] as List? ?? const [];
    for (final line in message.split('\n')) {
      final m = tableRegex.firstMatch(line);
      if (m != null) {
        final tIdx = int.tryParse(m.group(1) ?? '');
        final fIdx = int.tryParse(m.group(2) ?? '');
        final err = m.group(3)?.trim() ?? line;
        if (tIdx != null &&
            fIdx != null &&
            tIdx < tables.length &&
            tables[tIdx] is Json) {
          final fields = (tables[tIdx] as Json)['fields'] as List? ?? const [];
          if (fIdx < fields.length && fields[fIdx] is Json) {
            final tName = (tables[tIdx] as Json)['name'] as String? ?? '';
            final fName = (fields[fIdx] as Json)['name'] as String? ?? '';
            parsed['$tName.$fName'] = err;
          }
        }
      }
    }
    if (mounted) setState(() => _fieldErrors = parsed);
  }

  Future<void> _connect() async {
    _poll?.cancel();
    setState(() {
      _connected = false;
      _connectionError = null;
    });
    final attempts = widget.sidecarMode ? 15 : 1;
    late List<Object> values;
    for (var attempt = 0; attempt < attempts; attempt++) {
      try {
        values = await Future.wait<Object>([
          _api.health(),
          _api.sources(),
          _api.jobs(),
        ]);
        break;
      } catch (e) {
        if (attempt == attempts - 1) rethrow;
        await Future<void>.delayed(const Duration(milliseconds: 300));
      }
    }
    Json ai = {};
    try {
      ai = await _api.aiStatus();
    } catch (_) {}
    if (!mounted) return;
    setState(() {
      _health = values[0] as Json;
      _aiStatus = ai;
      _sources = values[1] as List<Json>;
      _jobs = values[2] as List<Json>;
      _connected = true;
    });
    _syncTelemetry();
    _schedulePoll();
  }

  void _syncTelemetry() {
    final activeIds = {
      for (final j in _jobs)
        if (['PENDING', 'PROGRESS'].contains(j['status']) &&
            j['task_id'] is String)
          j['task_id'] as String,
    };
    for (final id in _sseSubs.keys.toList()) {
      if (!activeIds.contains(id)) {
        unawaited(_sseSubs.remove(id)?.cancel());
        _sseRetries.remove(id);
      }
    }
    for (final id in activeIds) {
      if (!_sseSubs.containsKey(id)) {
        _subscribeJob(id);
      }
    }
  }

  void _subscribeJob(String taskId) {
    _sseSubs[taskId] = _api
        .taskEvents(taskId)
        .listen(
          (event) {
            if (!mounted) return;
            _sseRetries[taskId] = 0;
            setState(() {
              final idx = _jobs.indexWhere((j) => j['task_id'] == taskId);
              if (idx >= 0) {
                _jobs[idx] = {..._jobs[idx], ...event};
              }
            });
            if (!['PENDING', 'PROGRESS'].contains(event['status'])) {
              unawaited(_sseSubs.remove(taskId)?.cancel());
              unawaited(_refreshJobs());
            }
          },
          onError: (_) => _reconnectSse(taskId),
          onDone: () {
            if (!mounted) return;
            final job = _jobs.cast<Json?>().firstWhere(
              (j) => j?['task_id'] == taskId,
              orElse: () => null,
            );
            if (job != null &&
                ['PENDING', 'PROGRESS'].contains(job['status'])) {
              _reconnectSse(taskId);
            } else {
              _sseSubs.remove(taskId);
            }
          },
        );
  }

  void _reconnectSse(String taskId) {
    _sseSubs.remove(taskId);
    if (!mounted || !_connected) return;
    final retry = (_sseRetries[taskId] ?? 0) + 1;
    _sseRetries[taskId] = retry;
    final delaySeconds = retry == 1 ? 1 : (retry == 2 ? 2 : 5);
    Timer(Duration(seconds: delaySeconds), () {
      if (!mounted || !_connected) return;
      final stillActive = _jobs.any(
        (j) =>
            j['task_id'] == taskId &&
            ['PENDING', 'PROGRESS'].contains(j['status']),
      );
      if (stillActive && !_sseSubs.containsKey(taskId)) {
        _subscribeJob(taskId);
      }
    });
  }

  void _schedulePoll() {
    _poll?.cancel();
    if (!mounted ||
        !_connected ||
        !_jobs.any((j) => ['PENDING', 'PROGRESS'].contains(j['status']))) {
      return;
    }
    _poll = Timer(const Duration(seconds: 2), () => unawaited(_refreshJobs()));
  }

  Future<void> _refreshJobs() async {
    if (_refreshing || !mounted) return;
    _refreshing = true;
    try {
      final jobs = await _api.jobs();
      if (mounted) {
        setState(() => _jobs = jobs);
        _syncTelemetry();
      }
    } on ApiException {
      if (mounted) setState(() => _connected = false);
    } finally {
      _refreshing = false;
      _schedulePoll();
    }
  }

  void _replaceSchema(
    Json config, {
    bool rebuild = false,
    bool recordHistory = true,
  }) {
    if (!mounted) return;
    if (recordHistory) _pushUndoCheckpoint();
    _markDirty();
    setState(() {
      _schema = config;
      _fieldErrors = {};
      _preview = {};
      _proceduralPreview = {};
      _qualityNotes = [];
      _benchmark = {};
      _execution = {};
      final tables = config['tables'] as List? ?? const [];
      final hasOrdinary = tables.any((t) => t is Map && t['scenario'] == null);
      final hasScenario = tables.any((t) => t is Map && t['scenario'] != null);
      if (hasScenario && !hasOrdinary) {
        _builderMode = _BuilderMode.scenarios;
      } else if (hasOrdinary && !hasScenario) {
        _builderMode = _BuilderMode.tables;
      }
      if (rebuild) _revision++;
    });
  }

  bool get _isBlankSchema {
    final tables = _schema['tables'] as List? ?? const [];
    final packs = _schema['rule_packs'] as Map?;
    if (tables.length != 1 || (packs != null && packs.isNotEmpty)) return false;
    final t = tables.first as Json;
    final fields = t['fields'] as List? ?? const [];
    return t['scenario'] == null &&
        t['name'] == 'data' &&
        fields.length == 1 &&
        fields.first['name'] == 'id' &&
        fields.first['generator'] == 'sequence';
  }

  Future<void> _connectionSettings() async {
    if (await editConnection(
              context,
              _api,
              llmConfigured: _health['llm_configured'] == true,
              aiStatus: _aiStatus,
            ) ==
            true &&
        mounted) {
      await _run(_connect);
    }
  }

  Future<void> _importSchema() async {
    final file = await openFile(
      acceptedTypeGroups: [
        const XTypeGroup(label: 'JSON schema', extensions: ['json']),
      ],
    );
    if (file == null) return;
    if (await file.length() > 2200000) {
      throw const ApiException('Schema files are limited to 2.2 MB.');
    }
    final raw = jsonDecode(await file.readAsString());
    if (raw is! Json) {
      throw const ApiException('A schema must be a JSON object.');
    }
    _replaceSchema(await _api.validate(raw), rebuild: true);
    _message('Schema imported and validated.');
  }

  Future<void> _editSchemaJson() async {
    final edited = await editJson(
      context,
      'Full dataset schema',
      _schema,
      help:
          'Expert contract: docs/guide.md. Changes are applied only after backend validation.',
    );
    if (edited == null) return;
    if (edited is! Json) {
      throw const ApiException('A schema must be a JSON object.');
    }
    _replaceSchema(await _api.validate(edited), rebuild: true);
  }

  Future<void> _plan() async {
    if (_prompt.text.trim().isEmpty) {
      throw ApiException(
        tr(
          'Describe the structure, language and rules you want.',
          'Опишіть бажану структуру, мову та правила.',
        ),
      );
    }
    final result =
        await _api.call('POST', 'ai/prompt/', {
              'prompt': _prompt.text,
              'current_schema': _schema,
              'options': _schema['llm'],
            })
            as Json;
    if (!mounted) return;
    final proposed = result['config'] as Json;
    final refs = (result['references'] as List?)?.length ?? 0;
    final accepted = await showSchemaDiffDialog(
      context,
      currentSchema: _schema,
      proposedSchema: proposed,
      referencesUsed: refs,
    );
    if (accepted && mounted) {
      _replaceSchema(proposed, rebuild: true);
      _message(
        tr(
          'Model-generated schema applied ($refs retrieved references used).',
          'Схему від моделі застосовано (використано $refs фрагментів).',
        ),
      );
    }
  }

  Future<void> _showPreview() async {
    final token = CancelToken();
    setState(() {
      _previewBusy = true;
      _previewCancel = token;
    });
    try {
      final result =
          await _api.call('POST', 'preview/', {
                'config': _schema,
                'rows': _previewRows,
              }, token)
              as Json;
      if (mounted && !token.isCancelled) {
        setState(() {
          _preview = result['tables'] as Json;
          _proceduralPreview = result['procedural'] as Json? ?? {};
          _qualityNotes = result['quality_notes'] as List? ?? [];
          _execution = result['execution'] as Json? ?? {};
          _fieldErrors = {};
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _previewBusy = false;
          _previewCancel = null;
        });
      }
    }
  }

  Future<void> _runBenchmark() async {
    final token = CancelToken();
    setState(() {
      _benchmarkBusy = true;
      _benchmarkCancel = token;
    });
    try {
      final result =
          await _api.call('POST', 'benchmark/', {
                'config': _schema,
                'rows': 200000,
              }, token)
              as Json;
      if (mounted && !token.isCancelled) {
        setState(() => _benchmark = result);
      }
    } finally {
      if (mounted) {
        setState(() {
          _benchmarkBusy = false;
          _benchmarkCancel = null;
        });
      }
    }
  }

  Future<void> _generate() async {
    final config = await _api.validate(_schema);
    if (!mounted) return;
    final rows = (config['tables'] as List).fold<num>(
      0,
      (sum, t) => sum + (t['rows_count'] is num ? t['rows_count'] as num : 0),
    );
    if (rows >= 10000000 &&
        !await confirm(
          context,
          'Generate ${groupedNumber(rows)} rows? This can use substantial disk space. A sample benchmark is recommended. Continue?',
        )) {
      return;
    }
    final job = await _api.call('POST', 'generate/', config) as Json;
    if (!mounted) return;
    setState(() {
      _jobs = [job, ..._jobs];
      _dirty = false;
      platform.setDirtyWarning(false);
    });
    _setPage(2);
    _syncTelemetry();
    _schedulePoll();
  }

  Future<void> _addSource({bool fromFile = false}) async {
    String name = '', text = '';
    if (fromFile) {
      final file = await openFile(
        acceptedTypeGroups: [
          const XTypeGroup(
            label: 'Text documents',
            extensions: ['txt', 'md', 'csv', 'json', 'jsonl'],
          ),
        ],
      );
      if (file == null) return;
      if (await file.length() > 2000000) {
        throw const ApiException('Document files are limited to 2 MB.');
      }
      name = file.name;
      text = await file.readAsString();
    }
    if (!mounted) return;
    final source = await editSource(context, name: name, text: text);
    if (source == null) return;
    await _api.call('POST', 'sources/', source);
    final sources = await _api.sources();
    if (mounted) setState(() => _sources = sources);
  }

  Future<void> _deleteSource(Json source) async {
    if (!await confirm(
      context,
      'Delete reference document “${source['name']}”?',
    )) {
      return;
    }
    await _api.call('DELETE', 'sources/${source['id']}/');
    final sources = await _api.sources();
    if (mounted) {
      setState(() {
        _sources = sources;
        (_schema['llm']['source_ids'] as List).remove(source['id']);
        _preview = {};
      });
    }
  }

  Future<void> _searchSources() async {
    final query = await editText(
      context,
      'Test document retrieval',
      '',
      label: 'Search query',
    );
    if (query == null || query.trim().isEmpty) return;
    final matches = await _api.call(
      'GET',
      'sources/search/?query=${Uri.encodeQueryComponent(query)}',
    );
    if (mounted) {
      await editJson(context, 'Retrieved fragments', matches, readOnly: true);
    }
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final wide = constraints.maxWidth >= 1000;
      final content = Column(
        children: [
          _topbar(wide),
          if (_busy)
            const LinearProgressIndicator(minHeight: 2)
          else
            const SizedBox(height: 2),
          if (_pageIndex == 0) _builderActionBar(wide),
          Expanded(
            child: SingleChildScrollView(
              key: ValueKey('page-$_pageIndex'),
              padding: EdgeInsets.all(wide ? 24 : 16),
              child: Align(
                alignment: Alignment.topCenter,
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 1320),
                  child: switch (_pageIndex) {
                    0 => _dataset(),
                    1 => _documents(),
                    _ => _exports(),
                  },
                ),
              ),
            ),
          ),
        ],
      );
      return CallbackShortcuts(
        bindings: <ShortcutActivator, VoidCallback>{
          const SingleActivator(LogicalKeyboardKey.keyS, control: true): () {
            if (_connected && !_busy) {
              unawaited(
                _run(() async {
                  final config = await _api.validate(_schema);
                  if (await _api.saveSchema(config)) {
                    _message(tr('Schema saved.', 'Схему збережено.'));
                  }
                }),
              );
            }
          },
          const SingleActivator(LogicalKeyboardKey.keyO, control: true): () {
            if (_connected && !_busy) unawaited(_run(_importSchema));
          },
          const SingleActivator(LogicalKeyboardKey.enter, control: true): () {
            if (_connected && !_busy) unawaited(_run(_showPreview));
          },
          const SingleActivator(LogicalKeyboardKey.keyZ, control: true):
              _undoSchema,
          const SingleActivator(
            LogicalKeyboardKey.keyZ,
            control: true,
            shift: true,
          ): _redoSchema,
        },
        child: Focus(
          autofocus: true,
          child: Scaffold(
            body: SafeArea(
              child: Row(
                children: [
                  if (wide) _sidebar(),
                  Expanded(child: content),
                ],
              ),
            ),
            bottomNavigationBar: wide
                ? null
                : NavigationBar(
                    selectedIndex: _pageIndex,
                    onDestinationSelected: _setPage,
                    destinations: [
                      NavigationDestination(
                        icon: const Icon(Icons.table_chart_outlined),
                        label: tr('Dataset', 'Датасет'),
                      ),
                      NavigationDestination(
                        icon: const Icon(Icons.description_outlined),
                        label: tr('Documents', 'Документи'),
                      ),
                      NavigationDestination(
                        icon: const Icon(Icons.download_outlined),
                        label: tr('Exports', 'Експорт'),
                      ),
                    ],
                  ),
          ),
        ),
      );
    },
  );

  Widget _sidebar() => Container(
    width: 216,
    decoration: const BoxDecoration(
      color: panel,
      border: Border(right: BorderSide(color: stroke)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(22, 28, 22, 34),
          child: Row(
            children: [
              Container(
                width: 34,
                height: 34,
                decoration: BoxDecoration(
                  color: mint,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: const Icon(Icons.grain, color: ink, size: 23),
              ),
              const SizedBox(width: 10),
              const Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Text(
                    'Zero-Data',
                    style: TextStyle(
                      fontSize: 19,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -0.6,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
        const Padding(
          padding: EdgeInsets.symmetric(horizontal: 24),
          child: Text(
            'WORKSPACE',
            style: TextStyle(color: muted, fontSize: 10, letterSpacing: 1.8),
          ),
        ),
        const SizedBox(height: 14),
        for (final (i, icon, label, detail) in [
          (
            0,
            Icons.table_chart_outlined,
            'Dataset builder',
            'Design & generate',
          ),
          (
            1,
            Icons.description_outlined,
            'Documents',
            'Optional model context',
          ),
          (2, Icons.download_outlined, 'Exports', 'Files & running jobs'),
        ])
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
            child: Material(
              color: _pageIndex == i
                  ? mint.withValues(alpha: 0.08)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(10),
              child: ListTile(
                dense: true,
                leading: Icon(
                  icon,
                  color: _pageIndex == i ? mint : muted,
                  size: 20,
                ),
                title: Text(
                  label,
                  style: TextStyle(
                    color: _pageIndex == i ? mint : null,
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                subtitle: Text(
                  detail,
                  style: const TextStyle(fontSize: 10, color: muted),
                ),
                onTap: () => _setPage(i),
              ),
            ),
          ),
        const Spacer(),
        const Padding(
          padding: EdgeInsets.fromLTRB(24, 4, 24, 22),
          child: Text(
            'Web + Linux  /  v2',
            style: TextStyle(color: muted, fontSize: 10),
          ),
        ),
      ],
    ),
  );

  Widget _topbar(bool wide) => Container(
    padding: EdgeInsets.symmetric(horizontal: wide ? 32 : 18, vertical: 14),
    decoration: const BoxDecoration(
      border: Border(bottom: BorderSide(color: stroke)),
    ),
    child: Row(
      children: [
        Expanded(
          child: Text(
            wide
                ? [
                    'Workspace / Dataset builder',
                    'Workspace / Reference documents',
                    'Workspace / Exports',
                  ][_pageIndex]
                : 'Zero-Data',
            style: const TextStyle(fontSize: 12, color: muted),
          ),
        ),
        Container(
          width: 7,
          height: 7,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: _connected ? mint : Colors.amber,
          ),
        ),
        const SizedBox(width: 8),
        Text(
          _connected
              ? tr('Backend ready', 'Бекенд готовий')
              : tr('Not connected', 'Немає з’єднання'),
          style: const TextStyle(fontSize: 11, color: muted),
        ),
        const SizedBox(width: 8),
        TextButton(
          onPressed: () {
            final next = appLang.value == AppLang.en ? 'uk' : 'en';
            setAppLang(next);
            platform.saveLang(next);
          },
          child: Text(
            appLang.value == AppLang.en ? 'EN' : 'UK',
            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700),
          ),
        ),
        IconButton(
          tooltip: tr('Connection', 'Підключення'),
          onPressed: _busy ? null : _connectionSettings,
          icon: const Icon(Icons.settings_ethernet, size: 19),
        ),
        IconButton(
          tooltip: tr('Refresh', 'Оновити'),
          onPressed: _busy ? null : () => _run(_connect, quiet: true),
          icon: const Icon(Icons.refresh, size: 19),
        ),
      ],
    ),
  );

  void _applyArchetype(ArchetypeInfo arch) {
    final next = arch.build();
    next['project_name'] = _schema['project_name'] ?? 'dataset';
    _replaceSchema(next, rebuild: true);
    setState(() {
      _builderMode = arch.id == 'sft_dsl'
          ? _BuilderMode.scenarios
          : _BuilderMode.tables;
    });
  }

  Future<void> _pickArchetype() async {
    final chosen = await showDialog<ArchetypeInfo>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(tr('Templates & archetypes', 'Шаблони та архетипи')),
        content: SizedBox(
          width: 460,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (final arch in structuralArchetypes)
                ListTile(
                  leading: Icon(arch.icon, color: mint),
                  title: Text(tr(arch.titleEn, arch.titleUk)),
                  onTap: () => Navigator.pop(context, arch),
                ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: Text(tr('Cancel', 'Скасувати')),
          ),
        ],
      ),
    );
    if (chosen != null && mounted) _applyArchetype(chosen);
  }

  Future<void> _openAiDialog() async {
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(tr('AI Config Assistant', 'AI-помічник схеми')),
        content: SizedBox(
          width: 520,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                '${_aiStatus['model'] ?? 'LLM'} · ${_aiStatus['status'] ?? 'ready'} · ${tr('generated data stays 100% offline', 'генерація даних залишається 100% офлайн')}',
                style: const TextStyle(color: muted, fontSize: 12),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _prompt,
                minLines: 3,
                maxLines: 6,
                decoration: InputDecoration(
                  labelText: tr(
                    'Describe the dataset or schema changes',
                    'Опишіть датасет або зміни схеми',
                  ),
                  hintText: tr(
                    'Include language, field meanings, row count and any relationships.',
                    'Вкажіть мову, значення полів, кількість рядків та зв’язки.',
                  ),
                ),
              ),
              const SizedBox(height: 12),
              const InfoNote(
                'Model requests use your configured provider. Offline rules and generators never call a model.',
                warning: true,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: Text(tr('Close', 'Закрити')),
          ),
          FilledButton.tonalIcon(
            onPressed: _busy || !_connected || _health['llm_configured'] != true
                ? null
                : () {
                    Navigator.pop(dialogContext);
                    unawaited(_run(_plan));
                  },
            icon: const Icon(Icons.auto_awesome_outlined, size: 18),
            label: Text(tr('Apply with model', 'Застосувати з моделлю')),
          ),
        ],
      ),
    );
  }

  Widget _builderActionBar(bool wide) => Container(
    width: double.infinity,
    padding: EdgeInsets.symmetric(horizontal: wide ? 24 : 14, vertical: 10),
    decoration: const BoxDecoration(
      color: panel,
      border: Border(bottom: BorderSide(color: stroke)),
    ),
    child: Wrap(
      spacing: 8,
      runSpacing: 8,
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Wrap(
          spacing: 6,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            SizedBox(
              width: wide ? 185 : 145,
              child: TextFormField(
                key: ValueKey('project-$_revision'),
                initialValue: _schema['project_name'] as String,
                decoration: InputDecoration(
                  labelText: tr('Dataset name', 'Назва датасету'),
                ),
                onChanged: (v) {
                  _schema['project_name'] = v;
                  _markDirty();
                },
              ),
            ),
            IconButton(
              tooltip: tr('Undo (Ctrl+Z)', 'Скасувати (Ctrl+Z)'),
              onPressed: _undoStack.isEmpty ? null : _undoSchema,
              icon: const Icon(Icons.undo, size: 19),
            ),
            IconButton(
              tooltip: tr('Redo (Ctrl+Shift+Z)', 'Повторити (Ctrl+Shift+Z)'),
              onPressed: _redoStack.isEmpty ? null : _redoSchema,
              icon: const Icon(Icons.redo, size: 19),
            ),
            PopupMenuButton<String>(
              tooltip: tr('Schema menu', 'Меню схеми'),
              onSelected: (action) {
                switch (action) {
                  case 'new':
                    unawaited(
                      _run(() async {
                        if (await confirm(
                          context,
                          'Start a new blank schema? Unsaved changes will be lost.',
                        )) {
                          _replaceSchema(emptySchema(), rebuild: true);
                          _prompt.clear();
                        }
                      }),
                    );
                  case 'templates':
                    unawaited(_pickArchetype());
                  case 'import':
                    unawaited(_run(_importSchema));
                  case 'save':
                    unawaited(
                      _run(() async {
                        final config = await _api.validate(_schema);
                        if (await _api.saveSchema(config)) {
                          _message(tr('Schema saved.', 'Схему збережено.'));
                        }
                      }),
                    );
                  case 'json':
                    unawaited(_run(_editSchemaJson));
                  case 'options':
                    unawaited(
                      _run(() async {
                        final config = await editSettings(context, _schema);
                        if (config != null) {
                          _replaceSchema(config, rebuild: true);
                        }
                      }),
                    );
                }
              },
              itemBuilder: (_) => [
                PopupMenuItem(
                  value: 'new',
                  enabled: !_busy,
                  child: Text(tr('New blank schema', 'Нова схема')),
                ),
                PopupMenuItem(
                  value: 'templates',
                  enabled: !_busy,
                  child: Text(tr('Templates…', 'Шаблони…')),
                ),
                PopupMenuItem(
                  value: 'import',
                  enabled: !_busy && _connected,
                  child: Text(tr('Import JSON…', 'Імпорт JSON…')),
                ),
                PopupMenuItem(
                  value: 'save',
                  enabled: !_busy && _connected,
                  child: Text(tr('Save schema', 'Зберегти схему')),
                ),
                PopupMenuItem(
                  value: 'json',
                  enabled: !_busy && _connected,
                  child: Text(tr('Edit full JSON', 'Редагувати JSON')),
                ),
                const PopupMenuDivider(),
                PopupMenuItem(
                  value: 'options',
                  enabled: !_busy,
                  child: Text(tr('Dataset options', 'Опції датасету')),
                ),
              ],
              child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  border: Border.all(color: stroke),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      tr('Schema', 'Схема'),
                      style: const TextStyle(fontSize: 13),
                    ),
                    const SizedBox(width: 4),
                    const Icon(Icons.arrow_drop_down, size: 18),
                  ],
                ),
              ),
            ),
            if (_health['llm_configured'] == true)
              OutlinedButton.icon(
                onPressed: _busy || !_connected ? null : _openAiDialog,
                icon: const Icon(
                  Icons.auto_awesome_outlined,
                  size: 17,
                  color: mint,
                ),
                label: const Text('AI'),
              ),
          ],
        ),
        Wrap(
          spacing: 8,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            DropdownButton<int>(
              value: _previewRows,
              underline: const SizedBox.shrink(),
              items: [5, 10, 20, 50]
                  .map(
                    (n) => DropdownMenuItem(
                      value: n,
                      child: Text(
                        '$n ${tr('rows', 'ряд.')}',
                        style: const TextStyle(fontSize: 12),
                      ),
                    ),
                  )
                  .toList(),
              onChanged: _busy
                  ? null
                  : (n) => setState(() => _previewRows = n!),
            ),
            OutlinedButton.icon(
              onPressed: _busy || !_connected ? null : () => _run(_showPreview),
              icon: const Icon(Icons.visibility_outlined, size: 17),
              label: Text(tr('Preview', 'Прев’ю')),
            ),
            if (_previewBusy)
              OutlinedButton.icon(
                onPressed: () => _previewCancel?.cancel(),
                icon: const Icon(Icons.stop, size: 17),
                label: Text(tr('Cancel', 'Скасувати')),
              ),
            FilledButton.icon(
              onPressed: _busy || !_connected ? null : () => _run(_generate),
              icon: const Icon(Icons.play_arrow, size: 18),
              label: Text(tr('Generate', 'Згенерувати')),
            ),
          ],
        ),
      ],
    ),
  );

  Widget _dataset() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (_connectionError != null)
        Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: InfoNote(
            'Backend unavailable. You can still design your columns. Start the server, then reconnect. $_connectionError',
            warning: true,
          ),
        ),
      OutputPicker(
        config: _schema,
        onChanged: _replaceSchema,
        modeSwitcher: SegmentedButton<_BuilderMode>(
          showSelectedIcon: false,
          segments: [
            ButtonSegment(
              value: _BuilderMode.tables,
              icon: const Icon(Icons.table_chart_outlined, size: 16),
              label: Text(tr('Tables', 'Таблиці')),
            ),
            ButtonSegment(
              value: _BuilderMode.scenarios,
              icon: const Icon(Icons.auto_stories_outlined, size: 16),
              label: Text(tr('Scenarios (DSL)', 'Сценарії (DSL)')),
            ),
          ],
          selected: {_builderMode},
          onSelectionChanged: (s) => setState(() => _builderMode = s.first),
        ),
      ),
      if (_isBlankSchema) ...[
        const SizedBox(height: 12),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              tr('Quick templates:', 'Швидкі шаблони:'),
              style: const TextStyle(fontSize: 12, color: muted),
            ),
            for (final arch in structuralArchetypes)
              ActionChip(
                avatar: Icon(arch.icon, size: 15, color: mint),
                label: Text(
                  tr(arch.titleEn, arch.titleUk),
                  style: const TextStyle(fontSize: 12),
                ),
                onPressed: () => _applyArchetype(arch),
              ),
          ],
        ),
      ],
      const SizedBox(height: 16),
      if (_builderMode == _BuilderMode.tables)
        SchemaPanel(
          key: ValueKey('schema-$_revision'),
          config: _schema,
          fieldErrors: _fieldErrors,
          onInPlaceEdit: _markDirty,
          onChanged: _replaceSchema,
        )
      else
        ProceduralPanel(
          config: _schema,
          api: _api,
          connected: _connected,
          onChanged: _replaceSchema,
          preview: _proceduralPreview,
          qualityNotes: _qualityNotes,
        ),
      if (_preview.isNotEmpty) ...[
        const SizedBox(height: 16),
        SectionCard(
          padding: 18,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      tr('Preview', 'Попередній перегляд'),
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                  IconButton(
                    tooltip: tr('Close preview', 'Закрити прев’ю'),
                    onPressed: () => setState(() {
                      _preview = {};
                      _proceduralPreview = {};
                    }),
                    icon: const Icon(Icons.close, size: 18),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              for (final table in _preview.entries)
                if (_proceduralPreview.containsKey(table.key))
                  ScenarioPreview(
                    name: table.key,
                    rows: List<Json>.from(table.value as List),
                    fieldNames:
                        (_schema['rule_packs']
                                as Json?)?[(_schema['tables'] as List).firstWhere(
                              (t) => t['name'] == table.key,
                            )['scenario']['pack']]?['profile']?['field_names']
                            as Json? ??
                        {},
                  )
                else
                  _previewTable(
                    table.key,
                    List<Json>.from(table.value as List),
                  ),
              for (final note in _qualityNotes) InfoNote('$note'),
            ],
          ),
        ),
      ],
      const SizedBox(height: 16),
      ExecutionPanel(
        key: ValueKey('execution-$_revision'),
        config: _schema,
        health: _health,
        onChanged: _replaceSchema,
        benchmark: _benchmark,
        busy: _benchmarkBusy,
        onBenchmark: _connected ? () => _run(_runBenchmark) : null,
        execution: _execution,
        scenarioPlans: _proceduralPreview,
      ),
      if (_benchmarkBusy)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Align(
            alignment: Alignment.centerRight,
            child: OutlinedButton.icon(
              onPressed: () => _benchmarkCancel?.cancel(),
              icon: const Icon(Icons.stop, size: 17),
              label: Text(tr('Cancel sample', 'Скасувати тест')),
            ),
          ),
        ),
      const SizedBox(height: 18),
    ],
  );

  Widget _previewTable(String name, List<Json> rows) {
    if (rows.isEmpty) return const SizedBox.shrink();
    final names = rows.first.keys.toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text('$name · preview', style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 10),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: DataTable(
            dataRowMaxHeight: 70,
            headingRowColor: const WidgetStatePropertyAll(ink),
            columns: names
                .map(
                  (c) => DataColumn(
                    label: Text(
                      c,
                      style: const TextStyle(color: mint, fontSize: 12),
                    ),
                  ),
                )
                .toList(),
            rows: rows
                .map(
                  (row) => DataRow(
                    cells: names.map((c) {
                      final value = row[c] is String
                          ? row[c] as String
                          : jsonEncode(row[c]);
                      return DataCell(
                        SizedBox(
                          width: math
                              .min(260, math.max(100, value.length * 6))
                              .toDouble(),
                          child: Text(
                            value,
                            maxLines: 3,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(fontSize: 12),
                          ),
                        ),
                        onTap: () => unawaited(
                          editJson(context, c, row[c], readOnly: true),
                        ),
                      );
                    }).toList(),
                  ),
                )
                .toList(),
          ),
        ),
      ],
    );
  }

  Widget _documents() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      const Eyebrow('Optional / model context'),
      const SizedBox(height: 10),
      Text(
        'Bring your own references.',
        style: Theme.of(context).textTheme.headlineLarge,
      ),
      const SizedBox(height: 10),
      const Text(
        'Documents guide model requests. They are never required for fast offline generation.',
        style: TextStyle(color: muted),
      ),
      const SizedBox(height: 24),
      SectionCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                FilledButton.tonalIcon(
                  onPressed: _busy || !_connected
                      ? null
                      : () => _run(() => _addSource(fromFile: true)),
                  icon: const Icon(Icons.upload_file),
                  label: const Text('Add file'),
                ),
                OutlinedButton.icon(
                  onPressed: _busy || !_connected
                      ? null
                      : () => _run(_addSource),
                  icon: const Icon(Icons.note_add_outlined),
                  label: const Text('Paste text'),
                ),
                OutlinedButton.icon(
                  onPressed: _busy || !_connected || _sources.isEmpty
                      ? null
                      : () => _run(_searchSources),
                  icon: const Icon(Icons.search),
                  label: const Text('Test retrieval'),
                ),
              ],
            ),
            const SizedBox(height: 18),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Use retrieved context (RAG)'),
              subtitle: const Text(
                'No selection means search all documents. Only relevant fragments are sent to the model.',
              ),
              value: _schema['llm']['use_rag'] == true,
              onChanged: _busy
                  ? null
                  : (v) => setState(() {
                      _schema['llm']['use_rag'] = v;
                      _preview = {};
                    }),
            ),
            const SizedBox(height: 12),
            const InfoNote(
              'UTF-8 TXT, Markdown, CSV, JSON and JSONL are read as text. Documents stay on your backend; selected excerpts leave it only when a model is called. Do not upload private data without permission.',
              warning: true,
            ),
          ],
        ),
      ),
      const SizedBox(height: 24),
      if (_sources.isEmpty)
        const SectionCard(
          child: Padding(
            padding: EdgeInsets.symmetric(vertical: 40),
            child: Column(
              children: [
                Icon(Icons.description_outlined, size: 38, color: muted),
                SizedBox(height: 14),
                Text(
                  'A clean reference library',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
                ),
                SizedBox(height: 7),
                Text(
                  'Add your documents when you need model grounding.',
                  style: TextStyle(color: muted),
                ),
              ],
            ),
          ),
        ),
      for (final source in _sources)
        Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Card(
            child: CheckboxListTile(
              title: Text(source['name'] as String),
              subtitle: Text(
                '${groupedNumber(source['characters'] as num)} characters',
                style: const TextStyle(color: muted, fontSize: 12),
              ),
              value: (_schema['llm']['source_ids'] as List).contains(
                source['id'],
              ),
              onChanged: _busy
                  ? null
                  : (v) => setState(() {
                      final ids = List<String>.from(
                        _schema['llm']['source_ids'] as List,
                      );
                      if (v == true) {
                        ids.add(source['id'] as String);
                      } else {
                        ids.remove(source['id']);
                      }
                      _schema['llm']['source_ids'] = ids;
                      _preview = {};
                    }),
              secondary: IconButton(
                tooltip: 'Delete document',
                onPressed: _busy
                    ? null
                    : () => _run(() => _deleteSource(source)),
                icon: const Icon(Icons.delete_outline),
              ),
            ),
          ),
        ),
    ],
  );

  Widget _exports() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      const Eyebrow('Generated / local files'),
      const SizedBox(height: 10),
      Text(
        'From rules to results.',
        style: Theme.of(context).textTheme.headlineLarge,
      ),
      const SizedBox(height: 9),
      const Text(
        'Watch throughput, inspect the files and download only what you need.',
        style: TextStyle(color: muted),
      ),
      const SizedBox(height: 24),
      if (_jobs.isEmpty)
        SectionCard(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 45),
            child: Column(
              children: [
                const Icon(Icons.folder_open_outlined, size: 42, color: muted),
                const SizedBox(height: 14),
                const Text(
                  'Your next dataset starts here.',
                  style: TextStyle(fontSize: 19, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 9),
                const Text(
                  'Build a schema, preview a few rows, then generate.',
                  style: TextStyle(color: muted),
                ),
                const SizedBox(height: 18),
                FilledButton.tonal(
                  onPressed: () => _setPage(0),
                  child: const Text('Open dataset builder'),
                ),
              ],
            ),
          ),
        ),
      for (final job in _jobs)
        Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: _jobCard(job),
        ),
      const SizedBox(height: 14),
      const InfoNote(
        'Separate files avoid a duplicate ZIP-sized disk copy. Every export includes schema.json and manifest.json. Web downloads stream natively via one-time browser tickets without size caps.',
      ),
    ],
  );

  Widget _jobCard(Json job) {
    final active = ['PENDING', 'PROGRESS'].contains(job['status']);
    final ready = job['status'] == 'SUCCESS';
    final workers = job['execution'] is Map
        ? job['execution']['effective_workers']
        : null;
    final phase = job['phase'] == 'auditing'
        ? 'Auditing actual files'
        : job['phase'] == 'packaging'
        ? 'Packaging ZIP'
        : const {
                'PENDING': 'Queued',
                'PROGRESS': 'Generating',
                'SUCCESS': 'Ready',
                'FAILURE': 'Failed',
                'CANCELLED': 'Cancelled',
              }[job['status']] ??
              '${job['status']}';
    return SectionCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                width: 38,
                height: 38,
                decoration: BoxDecoration(
                  color: mint.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(
                  ready ? Icons.folder_outlined : Icons.memory,
                  color: mint,
                  size: 21,
                ),
              ),
              const SizedBox(width: 13),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      job['project_name'] as String,
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                    Text(
                      '${(job['format'] as String? ?? 'data').toUpperCase()} · ${job['package'] == 'zip' ? 'ZIP delivery' : 'separate files'}${workers == null ? '' : ' · $workers workers'}',
                      style: const TextStyle(color: muted, fontSize: 12),
                    ),
                  ],
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 6,
                ),
                decoration: BoxDecoration(
                  color: (ready ? mint : muted).withValues(alpha: 0.1),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  phase,
                  style: TextStyle(color: ready ? mint : muted, fontSize: 12),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          LinearProgressIndicator(
            value: ((job['percent'] as num? ?? 0) / 100).clamp(0, 1).toDouble(),
            minHeight: 4,
            borderRadius: BorderRadius.circular(8),
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 22,
            runSpacing: 8,
            children: [
              Text(
                '${groupedNumber(job['current'] as num? ?? 0)} / ${groupedNumber(job['total'] as num? ?? 0)} rows',
                style: const TextStyle(fontSize: 12, color: muted),
              ),
              if (job['rows_per_second'] is num)
                Text(
                  '${groupedNumber(job['rows_per_second'] as num)} rows/s',
                  style: const TextStyle(fontSize: 12, color: mint),
                ),
              if (job['elapsed_seconds'] is num)
                Text(
                  '${durationLabel(job['elapsed_seconds'] as num)} elapsed',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (active && job['eta_seconds'] is num)
                Text(
                  '~${durationLabel(job['eta_seconds'] as num)} remaining',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (ready && job['bytes'] is num)
                Text(
                  byteSize(job['bytes'] as num),
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (active && job['cpu_percent'] is num)
                Text(
                  'CPU ${(job['cpu_percent'] as num).toStringAsFixed(0)}%${job['governor_status'] != null ? ' (${job['governor_status']})' : ''}',
                  style: const TextStyle(fontSize: 12, color: mint),
                ),
              if (active && job['rss_mib'] is num)
                Text(
                  'RAM ${(job['rss_mib'] as num).toStringAsFixed(0)} MiB',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (active && job['disk_mb_per_s'] is num)
                Text(
                  'Disk ${(job['disk_mb_per_s'] as num).toStringAsFixed(1)} MB/s',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
            ],
          ),
          if (job['phase'] == 'auditing') ...[
            const SizedBox(height: 10),
            Text(
              'Audited ${groupedNumber(job['audit_current'] as num? ?? 0)} / ${groupedNumber(job['audit_total'] as num? ?? 0)} records · ${groupedNumber(job['audit_rows_per_second'] as num? ?? 0)} records/s',
              style: const TextStyle(color: muted, fontSize: 12),
            ),
          ],
          if (job['error'] != null)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: SelectableText(
                job['error'] as String,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
          const SizedBox(height: 16),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              if (ready &&
                  (job['package'] == 'zip' || job['download_url'] != null))
                FilledButton.tonalIcon(
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          if (await _api.download(job)) {
                            _message('Export saved.');
                          }
                        }),
                  icon: const Icon(Icons.download, size: 18),
                  label: const Text('Download ZIP'),
                ),
              if (ready && job['package'] != 'zip')
                FilledButton.tonalIcon(
                  onPressed: _busy ? null : () => _run(() => _showFiles(job)),
                  icon: const Icon(Icons.folder_open_outlined, size: 18),
                  label: Text('Browse ${job['file_count'] ?? ''} files'),
                ),
              if (ready &&
                  job['quality'] is Json &&
                  (job['quality'] as Json).isNotEmpty)
                OutlinedButton.icon(
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          final report =
                              await _api.call(
                                    'GET',
                                    'tasks/${job['task_id']}/quality/',
                                  )
                                  as Json;
                          if (!mounted) return;
                          await showDialog<void>(
                            context: context,
                            builder: (_) => AlertDialog(
                              title: const Text('Actual-file quality report'),
                              content: SizedBox(
                                width: 760,
                                height: MediaQuery.sizeOf(context).height * 0.7,
                                child: SingleChildScrollView(
                                  child: QualityView(report: report),
                                ),
                              ),
                              actions: [
                                TextButton(
                                  onPressed: () => Navigator.pop(context),
                                  child: const Text('Close'),
                                ),
                              ],
                            ),
                          );
                        }),
                  icon: const Icon(Icons.fact_check_outlined, size: 18),
                  label: const Text('Quality report'),
                ),
              if (active)
                OutlinedButton.icon(
                  onPressed: _busy || job['cancel_requested'] == true
                      ? null
                      : () => _run(() async {
                          await _api.call(
                            'POST',
                            'tasks/${job['task_id']}/cancel/',
                          );
                          await _refreshJobs();
                        }),
                  icon: const Icon(Icons.stop, size: 18),
                  label: Text(
                    job['cancel_requested'] == true ? 'Stopping…' : 'Cancel',
                  ),
                ),
              if (!active)
                TextButton.icon(
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          if (await confirm(
                            context,
                            'Delete this task and its generated files?',
                          )) {
                            await _api.call(
                              'DELETE',
                              'tasks/${job['task_id']}/',
                            );
                            await _refreshJobs();
                          }
                        }),
                  icon: const Icon(Icons.delete_outline, size: 17),
                  label: const Text('Delete'),
                ),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _showFiles(Json job) async {
    final detail = await _api.call('GET', 'tasks/${job['task_id']}/') as Json;
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (_) => _FilesDialog(api: _api, job: detail),
    );
  }
}

class _FilesDialog extends StatefulWidget {
  const _FilesDialog({required this.api, required this.job});
  final ZeroApi api;
  final Json job;
  @override
  State<_FilesDialog> createState() => _FilesDialogState();
}

class _FilesDialogState extends State<_FilesDialog> {
  final _search = TextEditingController();
  String? _saving, _error;
  bool _savingAll = false, _cancelAll = false;
  int _doneAll = 0, _totalAll = 0;
  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _saveAll(List<Json> filesList) async {
    setState(() {
      _savingAll = true;
      _cancelAll = false;
      _doneAll = 0;
      _totalAll = filesList.length;
      _error = null;
    });
    try {
      await widget.api.downloadAllToDirectory(
        widget.job['task_id'] as String,
        [for (final f in filesList) f['name'] as String],
        onProgress: (done, total, current) {
          if (mounted) {
            setState(() {
              _doneAll = done;
              _totalAll = total;
              _saving = current;
            });
          }
        },
        isCancelled: () => _cancelAll,
      );
    } catch (e) {
      if (mounted && !_cancelAll) setState(() => _error = '$e');
    } finally {
      if (mounted) {
        setState(() {
          _savingAll = false;
          _saving = null;
        });
      }
    }
  }

  Future<void> _download(Json file) async {
    setState(() {
      _saving = file['name'] as String;
      _error = null;
    });
    try {
      await widget.api.downloadFile(
        widget.job['task_id'] as String,
        file['name'] as String,
      );
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _saving = null);
    }
  }

  @override
  Widget build(BuildContext context) {
    final filtered = List<Json>.from(widget.job['files'] as List? ?? [])
        .where(
          (f) => (f['name'] as String).toLowerCase().contains(
            _search.text.toLowerCase(),
          ),
        )
        .toList();
    return AlertDialog(
      title: Text('${widget.job['project_name']} · files'),
      content: SizedBox(
        width: 760,
        height: MediaQuery.sizeOf(context).height * 0.65,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: _search,
              decoration: const InputDecoration(
                labelText: 'Find a table, split or part',
                prefixIcon: Icon(Icons.search),
              ),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: 14),
            const Text(
              'Named, ordered shards · no hidden file pile',
              style: TextStyle(color: muted, fontSize: 12),
            ),
            const SizedBox(height: 10),
            Expanded(
              child: ListView.separated(
                itemCount: filtered.length,
                separatorBuilder: (_, _) => const Divider(height: 1),
                itemBuilder: (_, i) {
                  final f = filtered[i];
                  return ListTile(
                    contentPadding: const EdgeInsets.symmetric(horizontal: 4),
                    leading: Icon(
                      (f['name'] as String).endsWith('.json')
                          ? Icons.description_outlined
                          : Icons.insert_drive_file_outlined,
                      size: 20,
                      color: mint,
                    ),
                    title: Text(
                      f['name'] as String,
                      style: const TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 12,
                      ),
                    ),
                    subtitle: Text(
                      byteSize(f['bytes'] as num),
                      style: const TextStyle(color: muted, fontSize: 11),
                    ),
                    trailing: _saving == f['name']
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : IconButton(
                            tooltip: 'Download file',
                            onPressed: _saving != null
                                ? null
                                : () => _download(f),
                            icon: const Icon(Icons.download, size: 20),
                          ),
                  );
                },
              ),
            ),
            if (_error != null)
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
          ],
        ),
      ),
      actions: [
        if (files.supportsDirectorySave && !_savingAll && filtered.isNotEmpty)
          FilledButton.tonalIcon(
            onPressed: _saving != null ? null : () => _saveAll(filtered),
            icon: const Icon(Icons.drive_folder_upload_outlined, size: 18),
            label: Text(tr('Save all to folder', 'Зберегти всі файли в папку')),
          ),
        if (_savingAll) ...[
          Text(
            '$_doneAll / $_totalAll',
            style: const TextStyle(fontSize: 12, color: mint),
          ),
          OutlinedButton(
            onPressed: () => setState(() => _cancelAll = true),
            child: Text(tr('Cancel', 'Скасувати')),
          ),
        ],
        TextButton(
          onPressed: (_saving != null || _savingAll)
              ? null
              : () => Navigator.pop(context),
          child: Text(tr('Close', 'Закрити')),
        ),
      ],
    );
  }
}
