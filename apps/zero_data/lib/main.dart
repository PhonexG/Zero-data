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
import 'field_editor.dart';
import 'l10n.dart';
import 'platform_web.dart' if (dart.library.io) 'platform_io.dart' as platform;
import 'preview_panel.dart';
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
  final _previewNotifier = ValueNotifier<int>(0);
  final List<Json> _aiHistory = [];

  Json _schema = emptySchema(),
      _health = {},
      _aiStatus = {},
      _preview = {},
      _previewFormatted = {},
      _previewStats = {},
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
      _connecting = false,
      _refreshing = false,
      _previewOpen = false,
      _previewBusy = false,
      _previewOutdated = false,
      _benchmarkBusy = false,
      _dirty = false;
  CancelToken? _previewCancel, _benchmarkCancel;
  int _pageIndex = 0, _revision = 0, _previewRows = 10, _activeTableIndex = 0;
  int? _previewEffectiveSeed;
  _BuilderMode _builderMode = _BuilderMode.tables;
  String? _connectionError, _previewError;
  Timer? _poll, _draftTimer;
  void Function()? _unlistenRoute;
  final Map<String, StreamSubscription<Json>> _sseSubs = {};
  final Map<String, int> _sseRetries = {};

  static const _routes = ['#/builder', '#/documents', '#/exports'];
  static final _projectNameRegex = RegExp(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$');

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
    unawaited(_connectQuiet());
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
    _previewNotifier.dispose();
    _api.close();
    super.dispose();
  }

  void _notifyPreview() {
    if (mounted) _previewNotifier.value++;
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
    if (_preview.isNotEmpty && !_previewOutdated) {
      setState(() => _previewOutdated = true);
      _notifyPreview();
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

  Future<void> _connectQuiet() async {
    try {
      await _connect();
    } catch (error) {
      if (mounted) setState(() => _connectionError = '$error');
    }
  }

  /// Progressive cold sidecar retry (up to ~20s) without blocking the UI thread.
  Future<void> _connect() async {
    _poll?.cancel();
    if (mounted) {
      setState(() {
        _connected = false;
        _connecting = true;
        _connectionError = null;
      });
    }
    final attempts = widget.sidecarMode ? 40 : 1;
    try {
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
          final delayMs = attempt < 10 ? 250 : 500;
          await Future<void>.delayed(Duration(milliseconds: delayMs));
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
        _connectionError = null;
      });
      _syncTelemetry();
      _schedulePoll();
    } finally {
      if (mounted) setState(() => _connecting = false);
    }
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
    bool clearPreview = false,
  }) {
    if (!mounted) return;
    final formatChanged =
        (_schema['format'] as String?) != (config['format'] as String?);
    if (recordHistory) _pushUndoCheckpoint();
    _markDirty();
    setState(() {
      _schema = config;
      _fieldErrors = {};
      if (clearPreview) {
        _preview = {};
        _proceduralPreview = {};
        _previewFormatted = {};
        _previewStats = {};
        _previewEffectiveSeed = null;
        _previewOutdated = false;
        _previewError = null;
      } else if (_preview.isNotEmpty) {
        _previewOutdated = true;
      }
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
    _notifyPreview();
    if (!clearPreview && formatChanged && _previewOpen && _connected) {
      unawaited(_refreshPreview());
    }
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

  String _sanitizeProjectName(String raw) {
    final trimmed = raw.trim();
    if (_projectNameRegex.hasMatch(trimmed)) return trimmed;
    final cleaned = trimmed
        .replaceAll(RegExp(r'[^A-Za-z0-9_]'), '_')
        .replaceAll(RegExp(r'_+'), '_')
        .replaceAll(RegExp(r'^_+|_+$'), '');
    if (cleaned.isEmpty) return 'dataset';
    final prefixed = RegExp(r'^[0-9]').hasMatch(cleaned)
        ? 'ds_$cleaned'
        : cleaned;
    return prefixed.length > 64 ? prefixed.substring(0, 64) : prefixed;
  }

  Json _schemaForBackend() {
    final rawName = _schema['project_name'] as String? ?? '';
    final safeName = _sanitizeProjectName(rawName);
    if (safeName == rawName) return _schema;
    return cloneJson(_schema)..['project_name'] = safeName;
  }

  Future<void> _connectionSettings() async {
    final changed = await editConnection(
      context,
      _api,
      llmConfigured: _health['llm_configured'] == true,
      aiStatus: _aiStatus,
      connected: _connected,
    );
    if (changed == true && mounted) {
      await _run(_connect);
    } else if (_connected && mounted) {
      // Local AI may have been started/stopped inside the dialog; refresh health/AI status quietly.
      try {
        final health = await _api.health();
        Json ai = {};
        try {
          ai = await _api.aiStatus();
        } catch (_) {}
        if (mounted) {
          setState(() {
            _health = health;
            _aiStatus = ai;
          });
        }
      } catch (_) {}
    }
  }

  Future<void> _openSettings({int initialTab = 0}) async {
    final config = await editSettings(
      context,
      _schema,
      initialTab: initialTab,
      health: _health,
      activeTableIndex: _activeTableIndex,
    );
    if (config != null && mounted) {
      _replaceSchema(config, rebuild: true);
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
    _message(
      tr('Schema imported and validated.', 'Схему імпортовано та перевірено.'),
    );
  }

  Future<void> _inferFromFile() async {
    final file = await openFile(
      acceptedTypeGroups: [
        const XTypeGroup(
          label: 'Data files (CSV, TSV, JSONL, Parquet, SQL)',
          extensions: ['csv', 'tsv', 'jsonl', 'parquet', 'sql'],
        ),
      ],
    );
    if (file == null) return;
    if (await file.length() > 2097152) {
      throw ApiException(
        tr(
          'Sample files for inference are limited to 2 MB.',
          'Файли для автоматичного виведення схеми обмежені 2 МБ.',
        ),
      );
    }
    final isBinary = file.name.toLowerCase().endsWith('.parquet');
    final Json inferredResult;
    if (isBinary) {
      final bytes = await file.readAsBytes();
      inferredResult = await _api.inferSchema(
        filename: file.name,
        contentBase64: base64Encode(bytes),
        projectName: _sanitizeProjectName(file.name.split('.').first),
      );
    } else {
      final text = await file.readAsString();
      inferredResult = await _api.inferSchema(
        filename: file.name,
        content: text,
        projectName: _sanitizeProjectName(file.name.split('.').first),
      );
    }
    if (!mounted) return;
    final config = inferredResult['config'] as Json;
    _replaceSchema(config, rebuild: true);
    setState(() => _previewOpen = true);
    _message(
      tr(
        'Schema inferred from ${file.name}.',
        'Схему автоматично побудовано з ${file.name}.',
      ),
    );
    unawaited(_refreshPreview());
  }

  Future<void> _copyCliCommand() async {
    final name = _sanitizeProjectName(
      _schema['project_name'] as String? ?? 'dataset',
    );
    final cmd =
        'python -m zero_data generate --config $name.schema.json --output ./output';
    await Clipboard.setData(ClipboardData(text: cmd));
    _message(
      tr(
        'CLI command copied (save $name.schema.json first).',
        'Команду CLI скопійовано (спочатку збережіть $name.schema.json).',
      ),
    );
  }

  Future<void> _editSchemaJson() async {
    final edited = await editJson(
      context,
      tr('Full dataset schema', 'Повна JSON-схема датасету'),
      _schema,
      help:
          'Expert contract: docs/03-architecture/guide.md. Changes are applied after backend validation.',
    );
    if (edited == null) return;
    if (edited is! Json) {
      throw const ApiException('A schema must be a JSON object.');
    }
    _replaceSchema(await _api.validate(edited), rebuild: true);
  }

  Future<bool> _submitAiPrompt(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty) {
      throw ApiException(
        tr(
          'Describe the structure, language and rules you want.',
          'Опишіть бажану структуру, мову та правила.',
        ),
      );
    }
    final result =
        await _api.call('POST', 'ai/prompt/', {
              'prompt': trimmed,
              'current_schema': _schemaForBackend(),
              'history': _aiHistory,
              'options': _schema['llm'],
            })
            as Json;
    if (!mounted) return false;
    final proposed = result['config'] as Json;
    final refs = (result['references'] as List?)?.length ?? 0;
    final tablesCount = (proposed['tables'] as List?)?.length ?? 0;
    final summary =
        'Proposed schema (${proposed['format'] ?? 'csv'}, $tablesCount table(s), $refs ref(s)).';
    _aiHistory.add({'role': 'user', 'content': trimmed});
    _aiHistory.add({'role': 'assistant', 'content': summary});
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
      return true;
    }
    return false;
  }

  /// Non-blocking preview request; auto-connects if currently disconnected.
  Future<void> _refreshPreview() async {
    _previewCancel?.cancel();
    final token = CancelToken();
    setState(() {
      _previewBusy = true;
      _previewError = null;
      _previewCancel = token;
    });
    _notifyPreview();
    try {
      if (!_connected) {
        await _connect();
        if (!mounted || token.isCancelled) return;
      }
      final result = await _api.preview(
        _schemaForBackend(),
        _previewRows,
        token,
      );
      if (mounted && !token.isCancelled) {
        final rawSeed = result['effective_seed'];
        setState(() {
          _preview = result['tables'] is Json
              ? Map<String, dynamic>.from(result['tables'] as Map)
              : {};
          _proceduralPreview = result['procedural'] is Json
              ? Map<String, dynamic>.from(result['procedural'] as Map)
              : {};
          _previewFormatted = result['formatted'] is Json
              ? Map<String, dynamic>.from(result['formatted'] as Map)
              : {};
          _previewStats = result['stats'] is Json
              ? Map<String, dynamic>.from(result['stats'] as Map)
              : {};
          _qualityNotes = result['quality_notes'] as List? ?? [];
          _execution = result['execution'] is Json
              ? Map<String, dynamic>.from(result['execution'] as Map)
              : {};
          _previewEffectiveSeed = rawSeed is int
              ? rawSeed
              : (rawSeed is num ? rawSeed.toInt() : null);
          _previewOutdated = false;
          _previewError = null;
          _fieldErrors = {};
        });
      }
    } catch (error) {
      if (error is CancelledException) return;
      if (!mounted) return;
      final msg = '$error';
      if (error is ApiException) _parseFieldErrors(error.message);
      setState(() => _previewError = msg);
    } finally {
      if (mounted) {
        setState(() {
          _previewBusy = false;
          if (identical(_previewCancel, token)) _previewCancel = null;
        });
        _notifyPreview();
      }
    }
  }

  void _togglePreview(bool canSplitPane) {
    if (canSplitPane) {
      if (_previewOpen && !_previewOutdated && _preview.isNotEmpty) {
        setState(() => _previewOpen = false);
      } else {
        setState(() => _previewOpen = true);
        if (_preview.isEmpty || _previewOutdated || _previewError != null) {
          unawaited(_refreshPreview());
        }
      }
    } else {
      unawaited(_refreshPreview());
      unawaited(_showPreviewBottomSheet());
    }
  }

  Future<void> _showPreviewBottomSheet() async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: panel,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(18)),
      ),
      builder: (sheetCtx) => SizedBox(
        height: MediaQuery.sizeOf(sheetCtx).height * 0.82,
        child: ValueListenableBuilder<int>(
          valueListenable: _previewNotifier,
          builder: (_, _, _) =>
              _buildPreviewPanel(onClose: () => Navigator.pop(sheetCtx)),
        ),
      ),
    );
  }

  Widget _buildPreviewPanel({VoidCallback? onClose}) {
    return PreviewPanel(
      tables: _preview,
      procedural: _proceduralPreview,
      formatted: _previewFormatted,
      stats: _previewStats,
      qualityNotes: _qualityNotes,
      schema: _schema,
      rows: _previewRows,
      busy: _previewBusy,
      outdated: _previewOutdated,
      effectiveSeed: _previewEffectiveSeed,
      isAutoSeed: _schema['seed'] == null,
      error: _previewError,
      onRowsChanged: (n) {
        setState(() => _previewRows = n);
        unawaited(_refreshPreview());
      },
      onRefresh: () => unawaited(_refreshPreview()),
      onNewSample: _schema['seed'] == null
          ? () => unawaited(_refreshPreview())
          : null,
      onPinSeed: (seed) {
        _replaceSchema(cloneJson(_schema)..['seed'] = seed);
        _message(tr('Pinned seed $seed', 'Закріплено seed $seed'));
      },
      onCancel: _previewBusy ? () => _previewCancel?.cancel() : null,
      onClose: onClose ?? () => setState(() => _previewOpen = false),
    );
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
                'config': _schemaForBackend(),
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
    final config = await _api.validate(_schemaForBackend());
    if (!mounted) return;
    final rows = (config['tables'] as List).fold<num>(
      0,
      (sum, t) => sum + (t['rows_count'] is num ? t['rows_count'] as num : 0),
    );
    if (rows >= 10000000 &&
        !await confirm(
          context,
          tr(
            'Generate ${groupedNumber(rows)} rows? This can use substantial disk space. Continue?',
            'Згенерувати ${groupedNumber(rows)} рядків? Це може зайняти значне місце на диску. Продовжити?',
          ),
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
      tr(
        'Delete reference document “${source['name']}”?',
        'Видалити довідковий документ «${source['name']}»?',
      ),
    )) {
      return;
    }
    await _api.call('DELETE', 'sources/${source['id']}/');
    final sources = await _api.sources();
    if (mounted) {
      setState(() {
        _sources = sources;
        (_schema['llm']['source_ids'] as List).remove(source['id']);
      });
    }
  }

  Future<void> _searchSources() async {
    final query = await editText(
      context,
      tr('Test document retrieval', 'Тест пошуку по документах'),
      '',
      label: tr('Search query', 'Пошуковий запит'),
    );
    if (query == null || query.trim().isEmpty) return;
    final matches = await _api.call(
      'GET',
      'sources/search/?query=${Uri.encodeQueryComponent(query)}',
    );
    if (mounted) {
      await editJson(
        context,
        tr('Retrieved fragments', 'Знайдені фрагменти'),
        matches,
        readOnly: true,
      );
    }
  }

  Future<void> _addColumnWithGenerator(String generatorId) async {
    final tables = List<Json>.from(
      (_schema['tables'] as List).where((t) => t['scenario'] == null),
    );
    if (tables.isEmpty) {
      _message(
        tr(
          'Switch to Tables mode to add columns.',
          'Перейдіть у режим таблиць, щоб додавати колонки.',
        ),
      );
      return;
    }
    final tableIdx = _activeTableIndex.clamp(0, tables.length - 1);
    final fields = List<Json>.from(tables[tableIdx]['fields'] as List);
    final created = await editField(
      context,
      existingNames: {for (final f in fields) f['name'] as String},
      earlierFields: fields,
      tables: tables,
      initialGenerator: generatorId,
      rulePacks: _schema['rule_packs'] as Json? ?? {},
    );
    if (created == null || !mounted) return;
    final next = cloneJson(_schema);
    final ordinary = (next['tables'] as List)
        .where((t) => t['scenario'] == null)
        .toList();
    (ordinary[tableIdx]['fields'] as List).add(created);
    _replaceSchema(next, rebuild: true);
    setState(() => _builderMode = _BuilderMode.tables);
  }

  void _toggleLanguage() {
    final next = appLang.value == AppLang.en ? 'uk' : 'en';
    setAppLang(next);
    platform.saveLang(next);
  }

  Future<void> _openCommandPalette() async {
    final canSplit = MediaQuery.sizeOf(context).width >= 1200;
    final items = <_PaletteCommand>[
      _PaletteCommand(
        tr('Toggle Preview', 'Відкрити / закрити прев’ю'),
        tr('Action', 'Дія'),
        Icons.visibility_outlined,
        () => _togglePreview(canSplit),
      ),
      if (_connected && !_busy)
        _PaletteCommand(
          tr('Generate dataset', 'Згенерувати датасет'),
          tr('Action', 'Дія'),
          Icons.play_arrow,
          () => unawaited(_run(_generate)),
        ),
      if (_connected && !_busy)
        _PaletteCommand(
          tr('Run benchmark sample', 'Тест швидкості (Benchmark)'),
          tr('Action', 'Дія'),
          Icons.speed,
          () => unawaited(_run(_runBenchmark)),
        ),
      if (_connected && !_busy)
        _PaletteCommand(
          tr('Infer schema from file…', 'Вивести схему з файлу…'),
          tr('Action', 'Дія'),
          Icons.auto_fix_high,
          () => unawaited(_run(_inferFromFile)),
        ),
      if (_connected && !_busy)
        _PaletteCommand(
          tr('Import JSON schema…', 'Імпорт JSON-схеми…'),
          tr('Action', 'Дія'),
          Icons.file_open_outlined,
          () => unawaited(_run(_importSchema)),
        ),
      if (_connected && !_busy)
        _PaletteCommand(
          tr('Save schema JSON', 'Зберегти JSON-схему'),
          tr('Action', 'Дія'),
          Icons.save_outlined,
          () => unawaited(
            _run(() async {
              final config = await _api.validate(_schemaForBackend());
              if (await _api.saveSchema(config)) {
                _message(tr('Schema saved.', 'Схему збережено.'));
              }
            }),
          ),
        ),
      if (_connected && !_busy)
        _PaletteCommand(
          tr('Edit full JSON', 'Редагувати повний JSON'),
          tr('Action', 'Дія'),
          Icons.code,
          () => unawaited(_run(_editSchemaJson)),
        ),
      _PaletteCommand(
        tr('Copy CLI command', 'Копіювати CLI-команду'),
        tr('Action', 'Дія'),
        Icons.terminal,
        () => unawaited(_copyCliCommand()),
      ),
      _PaletteCommand(
        tr('Backend & Local AI settings', 'Бекенд та локальний AI'),
        tr('Action', 'Дія'),
        Icons.settings_ethernet,
        () => unawaited(_connectionSettings()),
      ),
      if (_health['llm_configured'] == true && _connected)
        _PaletteCommand(
          tr('AI Config Assistant', 'AI-помічник схеми'),
          tr('Action', 'Дія'),
          Icons.auto_awesome_outlined,
          () => unawaited(_openAiDialog()),
        ),
      _PaletteCommand(
        tr('Switch language (EN / UK)', 'Змінити мову (EN / UK)'),
        tr('Action', 'Дія'),
        Icons.translate,
        _toggleLanguage,
      ),
      for (final (idx, label) in [
        (0, tr('Settings: Execution & Seed', 'Налаштування: Виконання і Seed')),
        (1, tr('Settings: Splits', 'Налаштування: Спліти')),
        (2, tr('Settings: Anomalies', 'Налаштування: Аномалії')),
        (3, tr('Settings: Correlations', 'Налаштування: Кореляції')),
        (4, tr('Settings: AI controls', 'Налаштування: AI')),
      ])
        _PaletteCommand(
          label,
          tr('Settings', 'Налаштування'),
          Icons.tune,
          () => unawaited(_openSettings(initialTab: idx)),
        ),
      for (final arch in structuralArchetypes)
        _PaletteCommand(
          '${tr('Template', 'Шаблон')}: ${tr(arch.titleEn, arch.titleUk)}',
          tr('Template', 'Шаблон'),
          arch.icon,
          () => _applyArchetype(arch),
        ),
      for (final fmt in exportFormats)
        _PaletteCommand(
          '${tr('Format', 'Формат')}: ${fmt.label}',
          fmt.category,
          Icons.description_outlined,
          () {
            final next = cloneJson(_schema)..['format'] = fmt.id;
            if (fmt.id == 'sql' || fmt.id == 'sqlite') next.remove('splits');
            _replaceSchema(next);
          },
        ),
      for (final gen in generators)
        _PaletteCommand(
          '${tr('Add column', 'Додати колонку')}: ${gen.title} (${gen.id})',
          gen.category,
          gen.icon,
          () => unawaited(_addColumnWithGenerator(gen.id)),
        ),
    ];

    final selected = await showDialog<_PaletteCommand>(
      context: context,
      builder: (_) => _CommandPaletteDialog(commands: items),
    );
    selected?.onRun();
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final wide = constraints.maxWidth >= 1000;
      final canSplitPreview = constraints.maxWidth >= 1200;

      Widget builderScroll = SingleChildScrollView(
        key: ValueKey('page-$_pageIndex'),
        padding: EdgeInsets.all(wide ? 20 : 14),
        child: Align(
          alignment: Alignment.topCenter,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 1120),
            child: switch (_pageIndex) {
              0 => _dataset(),
              1 => _documents(),
              _ => _exports(),
            },
          ),
        ),
      );

      final Widget pageBody;
      if (_pageIndex == 0 && canSplitPreview && _previewOpen) {
        pageBody = Row(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Expanded(flex: 6, child: builderScroll),
            const VerticalDivider(width: 1),
            Expanded(flex: 4, child: _buildPreviewPanel()),
          ],
        );
      } else {
        pageBody = builderScroll;
      }

      final content = Column(
        children: [
          _header(wide, canSplitPreview),
          if (_busy)
            const LinearProgressIndicator(minHeight: 2)
          else
            const SizedBox(height: 2),
          Expanded(child: pageBody),
        ],
      );

      return CallbackShortcuts(
        bindings: <ShortcutActivator, VoidCallback>{
          const SingleActivator(LogicalKeyboardKey.keyK, control: true):
              _openCommandPalette,
          const SingleActivator(LogicalKeyboardKey.keyK, meta: true):
              _openCommandPalette,
          const SingleActivator(LogicalKeyboardKey.keyS, control: true): () {
            if (_connected && !_busy) {
              unawaited(
                _run(() async {
                  final config = await _api.validate(_schemaForBackend());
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
            _togglePreview(canSplitPreview);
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

  String get _engineStatusText {
    if (_connecting) {
      return tr('Starting local engine…', 'Запуск локального рушія…');
    }
    return _connected
        ? tr('Backend ready', 'Бекенд готовий')
        : tr('Not connected', 'Немає з’єднання');
  }

  Widget _sidebar() => Container(
    width: 220,
    decoration: const BoxDecoration(
      color: panel,
      border: Border(right: BorderSide(color: stroke)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 22, 20, 24),
          child: Row(
            children: [
              Container(
                width: 32,
                height: 32,
                decoration: BoxDecoration(
                  color: mint,
                  borderRadius: BorderRadius.circular(9),
                ),
                child: const Icon(Icons.grain, color: ink, size: 21),
              ),
              const SizedBox(width: 10),
              const Expanded(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  alignment: Alignment.centerLeft,
                  child: Text(
                    'Zero-Data',
                    style: TextStyle(
                      fontSize: 18,
                      fontWeight: FontWeight.w700,
                      letterSpacing: -0.6,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 20),
          child: Text(
            tr('WORKSPACE', 'РОБОЧИЙ ПРОСТІР'),
            style: const TextStyle(
              color: muted,
              fontSize: 10,
              letterSpacing: 1.6,
            ),
          ),
        ),
        const SizedBox(height: 10),
        for (final (i, icon, label, detail) in [
          (
            0,
            Icons.table_chart_outlined,
            tr('Dataset builder', 'Конструктор'),
            tr('Design & generate', 'Схема та генерація'),
          ),
          (
            1,
            Icons.description_outlined,
            tr('Documents', 'Документи'),
            tr('Optional AI context', 'Контекст для AI'),
          ),
          (
            2,
            Icons.download_outlined,
            tr('Exports', 'Експорт'),
            tr('Files & jobs', 'Файли та завдання'),
          ),
        ])
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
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
                  size: 19,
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
        const Divider(height: 1),
        Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              OutlinedButton.icon(
                key: const ValueKey('sidebar-ctrl-k'),
                style: OutlinedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 10,
                  ),
                ),
                onPressed: _openCommandPalette,
                icon: const Icon(Icons.search, size: 15, color: muted),
                label: Row(
                  children: [
                    Expanded(
                      child: Text(
                        tr('Commands', 'Команди'),
                        style: const TextStyle(fontSize: 12, color: muted),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 5,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: ink,
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(color: stroke),
                      ),
                      child: const Text(
                        'Ctrl+K',
                        style: TextStyle(
                          fontSize: 10,
                          fontFamily: 'monospace',
                          color: muted,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 10),
              InkWell(
                borderRadius: BorderRadius.circular(8),
                onTap: _busy ? null : _connectionSettings,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 6,
                    vertical: 6,
                  ),
                  child: Row(
                    children: [
                      Container(
                        width: 7,
                        height: 7,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: _connected
                              ? mint
                              : _connecting
                              ? Colors.lightBlueAccent
                              : Colors.amber,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _engineStatusText,
                          style: const TextStyle(fontSize: 11, color: muted),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      const Icon(
                        Icons.settings_ethernet,
                        size: 15,
                        color: muted,
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  TextButton(
                    key: const ValueKey('lang-toggle'),
                    style: TextButton.styleFrom(
                      minimumSize: const Size(44, 32),
                      padding: const EdgeInsets.symmetric(horizontal: 8),
                    ),
                    onPressed: _toggleLanguage,
                    child: Text(
                      appLang.value == AppLang.en ? 'EN' : 'UK',
                      style: const TextStyle(
                        fontSize: 11,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const Spacer(),
                  IconButton(
                    tooltip: tr('Refresh engine', 'Оновити підключення'),
                    visualDensity: VisualDensity.compact,
                    onPressed: _connecting
                        ? null
                        : () => unawaited(_connectQuiet()),
                    icon: const Icon(Icons.refresh, size: 17, color: muted),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    ),
  );

  /// Single unified ~56px sticky header.
  Widget _header(bool wide, bool canSplitPreview) {
    final projectName = _schema['project_name'] as String? ?? 'dataset';
    final nameValid = _projectNameRegex.hasMatch(projectName);

    Widget mobileUtilityMenu() => PopupMenuButton<String>(
      key: const ValueKey('mobile-utility-menu'),
      tooltip: tr('App menu', 'Меню застосунку'),
      icon: Icon(Icons.tune, size: 20, color: _connected ? mint : Colors.amber),
      onSelected: (action) {
        switch (action) {
          case 'palette':
            unawaited(_openCommandPalette());
          case 'connection':
            unawaited(_connectionSettings());
          case 'lang':
            _toggleLanguage();
          case 'refresh':
            unawaited(_connectQuiet());
        }
      },
      itemBuilder: (_) => [
        PopupMenuItem(
          value: 'palette',
          child: Text('${tr('Command palette', 'Палітра команд')} (Ctrl+K)'),
        ),
        PopupMenuItem(
          value: 'connection',
          child: Text('${tr('Engine', 'Рушій')}: $_engineStatusText'),
        ),
        PopupMenuItem(
          value: 'lang',
          child: Text(
            '${tr('Language', 'Мова')}: ${appLang.value == AppLang.en ? 'EN → UK' : 'UK → EN'}',
          ),
        ),
        PopupMenuItem(
          value: 'refresh',
          child: Text(tr('Reconnect engine', 'Перепідключити')),
        ),
      ],
    );

    if (_pageIndex != 0) {
      return Container(
        constraints: const BoxConstraints(minHeight: 56),
        padding: EdgeInsets.symmetric(horizontal: wide ? 20 : 12, vertical: 8),
        decoration: const BoxDecoration(
          color: panel,
          border: Border(bottom: BorderSide(color: stroke)),
        ),
        child: Row(
          children: [
            Expanded(
              child: Text(
                _pageIndex == 1
                    ? tr('Reference documents', 'Довідкові документи')
                    : tr('Exports & jobs', 'Експорт та завдання'),
                style: Theme.of(context).textTheme.titleMedium,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            if (_pageIndex == 2 && _connected)
              IconButton(
                tooltip: tr('Refresh jobs', 'Оновити завдання'),
                onPressed: _refreshing ? null : () => unawaited(_refreshJobs()),
                icon: const Icon(Icons.refresh, size: 19),
              ),
            if (!wide) mobileUtilityMenu(),
          ],
        ),
      );
    }

    final schemaMenu = PopupMenuButton<String>(
      key: const ValueKey('schema-overflow-menu'),
      tooltip: tr('Schema menu', 'Меню схеми'),
      icon: const Icon(Icons.more_horiz, size: 20),
      onSelected: (action) {
        switch (action) {
          case 'new':
            unawaited(
              _run(() async {
                if (await confirm(
                  context,
                  tr(
                    'Start a new blank schema? Unsaved changes will be lost.',
                    'Створити нову порожню схему? Незбережені зміни буде втрачено.',
                  ),
                )) {
                  _replaceSchema(
                    emptySchema(),
                    rebuild: true,
                    clearPreview: true,
                  );
                  _prompt.clear();
                }
              }),
            );
          case 'infer':
            unawaited(_run(_inferFromFile));
          case 'import':
            unawaited(_run(_importSchema));
          case 'save':
            unawaited(
              _run(() async {
                final config = await _api.validate(_schemaForBackend());
                if (await _api.saveSchema(config)) {
                  _message(tr('Schema saved.', 'Схему збережено.'));
                }
              }),
            );
          case 'json':
            unawaited(_run(_editSchemaJson));
          case 'cli':
            unawaited(_copyCliCommand());
          case 'options':
            unawaited(_openSettings());
        }
      },
      itemBuilder: (_) => [
        PopupMenuItem(
          value: 'new',
          enabled: !_busy,
          child: Text(tr('New blank', 'Нова схема')),
        ),
        PopupMenuItem(
          value: 'infer',
          enabled: !_busy && _connected,
          child: Text(tr('Infer from file…', 'Вивести з файлу…')),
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
          child: Text(tr('Edit JSON', 'Редагувати JSON')),
        ),
        PopupMenuItem(
          value: 'cli',
          child: Text(tr('Copy CLI command', 'Копіювати CLI-команду')),
        ),
        const PopupMenuDivider(),
        PopupMenuItem(
          value: 'options',
          enabled: !_busy,
          child: Text(tr('Dataset settings…', 'Налаштування датасету…')),
        ),
      ],
    );

    final datasetNameField = SizedBox(
      width: wide ? 176 : 136,
      height: 38,
      child: TextFormField(
        key: ValueKey('project-$_revision'),
        initialValue: projectName,
        style: const TextStyle(fontSize: 13),
        decoration: InputDecoration(
          contentPadding: const EdgeInsets.symmetric(
            horizontal: 10,
            vertical: 8,
          ),
          labelText: tr('Dataset name', 'Назва датасету'),
          suffixIcon: !nameValid
              ? IconButton(
                  tooltip: tr(
                    'Invalid identifier — click to auto-sanitize',
                    'Некоректний ідентифікатор — натисніть для автовиправлення',
                  ),
                  icon: const Icon(
                    Icons.warning_amber_rounded,
                    size: 16,
                    color: Colors.amber,
                  ),
                  onPressed: () {
                    final safe = _sanitizeProjectName(projectName);
                    _replaceSchema(
                      cloneJson(_schema)..['project_name'] = safe,
                      rebuild: true,
                    );
                  },
                )
              : null,
        ),
        onChanged: (v) {
          final wasValid = _projectNameRegex.hasMatch(
            _schema['project_name'] as String? ?? '',
          );
          _schema['project_name'] = v;
          _markDirty();
          if (wasValid != _projectNameRegex.hasMatch(v)) {
            setState(() {});
          }
        },
      ),
    );

    final compactBtnStyle = OutlinedButton.styleFrom(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      minimumSize: const Size(0, 38),
    );
    final compactFilledStyle = FilledButton.styleFrom(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      minimumSize: const Size(0, 38),
    );

    return Container(
      constraints: const BoxConstraints(minHeight: 56),
      width: double.infinity,
      padding: EdgeInsets.symmetric(horizontal: wide ? 16 : 10, vertical: 8),
      decoration: const BoxDecoration(
        color: panel,
        border: Border(bottom: BorderSide(color: stroke)),
      ),
      child: Wrap(
        spacing: 6,
        runSpacing: 8,
        alignment: WrapAlignment.spaceBetween,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Wrap(
            spacing: 4,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              datasetNameField,
              IconButton(
                tooltip: tr('Undo (Ctrl+Z)', 'Скасувати (Ctrl+Z)'),
                visualDensity: VisualDensity.compact,
                onPressed: _undoStack.isEmpty ? null : _undoSchema,
                icon: const Icon(Icons.undo, size: 18),
              ),
              IconButton(
                tooltip: tr('Redo (Ctrl+Shift+Z)', 'Повторити (Ctrl+Shift+Z)'),
                visualDensity: VisualDensity.compact,
                onPressed: _redoStack.isEmpty ? null : _redoSchema,
                icon: const Icon(Icons.redo, size: 18),
              ),
              OutlinedButton.icon(
                key: const ValueKey('header-templates'),
                style: compactBtnStyle,
                onPressed: _busy ? null : _pickArchetype,
                icon: const Icon(Icons.dashboard_customize_outlined, size: 16),
                label: Text(
                  tr('Templates', 'Шаблони'),
                  style: const TextStyle(fontSize: 12),
                ),
              ),
              schemaMenu,
            ],
          ),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              if (_health['llm_configured'] == true)
                OutlinedButton.icon(
                  key: const ValueKey('header-ai'),
                  style: compactBtnStyle,
                  onPressed: _busy || !_connected ? null : _openAiDialog,
                  icon: const Icon(
                    Icons.auto_awesome_outlined,
                    size: 16,
                    color: mint,
                  ),
                  label: const Text('AI', style: TextStyle(fontSize: 12)),
                ),
              OutlinedButton.icon(
                key: const ValueKey('header-preview'),
                style: OutlinedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 10,
                  ),
                  minimumSize: const Size(0, 38),
                  side: BorderSide(
                    color: _previewOpen && canSplitPreview ? mint : stroke,
                  ),
                  backgroundColor: _previewOpen && canSplitPreview
                      ? mint.withValues(alpha: 0.1)
                      : null,
                ),
                onPressed: () => _togglePreview(canSplitPreview),
                icon: _previewBusy
                    ? const SizedBox(
                        width: 14,
                        height: 14,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.visibility_outlined, size: 16),
                label: Text(
                  tr('Preview', 'Прев’ю'),
                  style: const TextStyle(fontSize: 12),
                ),
              ),
              FilledButton.icon(
                key: const ValueKey('header-generate'),
                style: compactFilledStyle,
                onPressed: _busy || !_connected ? null : () => _run(_generate),
                icon: const Icon(Icons.play_arrow, size: 17),
                label: Text(
                  tr('Generate', 'Згенерувати'),
                  style: const TextStyle(fontSize: 12),
                ),
              ),
              if (!wide) mobileUtilityMenu(),
            ],
          ),
        ],
      ),
    );
  }

  void _applyArchetype(ArchetypeInfo arch) {
    final next = arch.build();
    next['project_name'] = _schema['project_name'] ?? 'dataset';
    final tables = next['tables'] as List? ?? const [];
    final hasScenario = tables.any((t) => t is Map && t['scenario'] != null);
    _replaceSchema(next, rebuild: true);
    setState(() {
      _builderMode = hasScenario ? _BuilderMode.scenarios : _BuilderMode.tables;
    });
  }

  Future<void> _pickArchetype() async {
    final chosen = await showDialog<ArchetypeInfo>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(tr('Templates & starters', 'Шаблони та стартери')),
        content: SizedBox(
          width: 480,
          child: SingleChildScrollView(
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
    final starters = [
      tr(
        'E-commerce users & orders (1:N) with skewed amounts',
        'Користувачі та замовлення (1:N) зі скошеними сумами',
      ),
      tr(
        'IoT time-series sensor metrics with anomalies',
        'IoT часові ряди сенсорів з аномаліями',
      ),
      tr(
        'Build a LoRA SFT/DPO dataset for customer support',
        'Створити LoRA SFT/DPO датасет для підтримки клієнтів',
      ),
      tr(
        'Add 5% missing values and 80/10/10 splits',
        'Додати 5% пропусків і спліти 80/10/10',
      ),
    ];

    await showDialog<void>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          final screen = MediaQuery.sizeOf(ctx);
          return AlertDialog(
            title: Row(
              children: [
                const Icon(Icons.auto_awesome_outlined, color: mint, size: 20),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    tr('AI Config Assistant', 'AI-помічник схеми'),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                if (_aiHistory.isNotEmpty)
                  IconButton(
                    tooltip: tr('Clear conversation', 'Очистити історію'),
                    icon: const Icon(Icons.delete_sweep_outlined, size: 19),
                    onPressed: () => setDialogState(() => _aiHistory.clear()),
                  ),
              ],
            ),
            content: SizedBox(
              width: math.min(580, screen.width - 32),
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      '${_aiStatus['model'] ?? 'LLM'} · ${_aiStatus['status'] ?? 'ready'} · ${tr('data generation stays 100% offline', 'генерація даних залишається 100% офлайн')}',
                      style: const TextStyle(color: muted, fontSize: 12),
                    ),
                    const SizedBox(height: 12),
                    if (_aiHistory.isNotEmpty) ...[
                      Container(
                        constraints: const BoxConstraints(maxHeight: 180),
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(
                          color: ink,
                          borderRadius: BorderRadius.circular(10),
                          border: Border.all(color: stroke),
                        ),
                        child: ListView.separated(
                          shrinkWrap: true,
                          itemCount: _aiHistory.length,
                          separatorBuilder: (_, _) => const SizedBox(height: 8),
                          itemBuilder: (_, i) {
                            final msg = _aiHistory[i];
                            final isUser = msg['role'] == 'user';
                            return Align(
                              alignment: isUser
                                  ? Alignment.centerRight
                                  : Alignment.centerLeft,
                              child: Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 10,
                                  vertical: 7,
                                ),
                                decoration: BoxDecoration(
                                  color: isUser
                                      ? mint.withValues(alpha: 0.12)
                                      : panel,
                                  borderRadius: BorderRadius.circular(8),
                                  border: Border.all(
                                    color: isUser
                                        ? mint.withValues(alpha: 0.3)
                                        : stroke,
                                  ),
                                ),
                                child: Text(
                                  '${msg['content'] ?? ''}',
                                  style: const TextStyle(fontSize: 12),
                                ),
                              ),
                            );
                          },
                        ),
                      ),
                      const SizedBox(height: 12),
                    ],
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: [
                        for (final chip in starters)
                          ActionChip(
                            visualDensity: VisualDensity.compact,
                            label: Text(
                              chip,
                              style: const TextStyle(fontSize: 11),
                            ),
                            onPressed: () {
                              _prompt.text = chip;
                              setDialogState(() {});
                            },
                          ),
                      ],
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
                          'Include language, columns, row count, relationships or LoRA profile.',
                          'Вкажіть мову, колонки, кількість рядків, зв’язки або LoRA-профіль.',
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext),
                child: Text(tr('Close', 'Закрити')),
              ),
              FilledButton.tonalIcon(
                onPressed:
                    _busy || !_connected || _health['llm_configured'] != true
                    ? null
                    : () {
                        final text = _prompt.text;
                        Navigator.pop(dialogContext);
                        unawaited(
                          _run(() async {
                            final applied = await _submitAiPrompt(text);
                            if (applied) _prompt.clear();
                          }),
                        );
                      },
                icon: const Icon(Icons.auto_awesome_outlined, size: 18),
                label: Text(tr('Apply with model', 'Застосувати з моделлю')),
              ),
            ],
          );
        },
      ),
    );
  }

  Widget _dataset() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      if (_connectionError != null && !_connecting)
        Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: InfoNote(
            '${tr('Backend unavailable. You can still design your schema offline.', 'Бекенд недоступний. Ви можете редагувати схему офлайн.')} $_connectionError',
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
              tr('Quick starters:', 'Швидкий старт:'),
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
      const SizedBox(height: 14),
      if (_builderMode == _BuilderMode.tables)
        SchemaPanel(
          key: ValueKey('schema-$_revision'),
          config: _schema,
          fieldErrors: _fieldErrors,
          onInPlaceEdit: _markDirty,
          onTableSelected: (idx) => _activeTableIndex = idx,
          onChanged: _replaceSchema,
        )
      else
        ProceduralPanel(
          config: _schema,
          api: _api,
          connected: _connected,
          llmConfigured: _health['llm_configured'] == true,
          onChanged: _replaceSchema,
          preview: _proceduralPreview,
          qualityNotes: _qualityNotes,
        ),
      const SizedBox(height: 14),
      ExecutionPanel(
        key: ValueKey('execution-$_revision'),
        config: _schema,
        health: _health,
        onChanged: _replaceSchema,
        benchmark: _benchmark,
        busy: _benchmarkBusy,
        onBenchmark: _connected ? () => _run(_runBenchmark) : null,
        onOpenSettings: () => unawaited(_openSettings()),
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
      const SizedBox(height: 16),
    ],
  );

  Widget _documents() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      SectionCard(
        padding: 18,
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
                  icon: const Icon(Icons.upload_file, size: 18),
                  label: Text(tr('Add file', 'Додати файл')),
                ),
                OutlinedButton.icon(
                  onPressed: _busy || !_connected
                      ? null
                      : () => _run(_addSource),
                  icon: const Icon(Icons.note_add_outlined, size: 18),
                  label: Text(tr('Paste text', 'Вставити текст')),
                ),
                OutlinedButton.icon(
                  onPressed: _busy || !_connected || _sources.isEmpty
                      ? null
                      : () => _run(_searchSources),
                  icon: const Icon(Icons.search, size: 18),
                  label: Text(tr('Test retrieval', 'Тест пошуку')),
                ),
              ],
            ),
            const SizedBox(height: 12),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(
                tr(
                  'Use retrieved context (RAG)',
                  'Використовувати контекст (RAG)',
                ),
              ),
              subtitle: Text(
                tr(
                  'Search selected documents (or all if none checked) during AI assistant requests.',
                  'Шукати у вибраних документах (або в усіх) під час запитів до AI-помічника.',
                ),
                style: const TextStyle(fontSize: 12, color: muted),
              ),
              value: _schema['llm']['use_rag'] == true,
              onChanged: _busy
                  ? null
                  : (v) => setState(() {
                      _schema['llm']['use_rag'] = v;
                    }),
            ),
          ],
        ),
      ),
      const SizedBox(height: 16),
      if (_sources.isEmpty)
        SectionCard(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 36),
            child: Column(
              children: [
                const Icon(Icons.description_outlined, size: 36, color: muted),
                const SizedBox(height: 12),
                Text(
                  tr(
                    'No reference documents yet',
                    'Довідкових документів ще немає',
                  ),
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  tr(
                    'Add UTF-8 TXT, Markdown, CSV, JSON or JSONL files for optional AI grounding.',
                    'Додайте файли TXT, Markdown, CSV, JSON або JSONL для контексту AI.',
                  ),
                  style: const TextStyle(color: muted, fontSize: 12),
                  textAlign: TextAlign.center,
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
                '${groupedNumber(source['characters'] as num)} ${tr('characters', 'символів')}',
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
                    }),
              secondary: IconButton(
                tooltip: tr('Delete document', 'Видалити документ'),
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
      if (_jobs.isEmpty)
        SectionCard(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 40),
            child: Column(
              children: [
                const Icon(Icons.folder_open_outlined, size: 38, color: muted),
                const SizedBox(height: 12),
                Text(
                  tr('No exports yet', 'Експортів ще немає'),
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  tr(
                    'Design a schema, preview a sample, then click Generate.',
                    'Створіть схему, перегляньте прев’ю та натисніть «Згенерувати».',
                  ),
                  style: const TextStyle(color: muted, fontSize: 12),
                  textAlign: TextAlign.center,
                ),
                const SizedBox(height: 16),
                FilledButton.tonal(
                  onPressed: () => _setPage(0),
                  child: Text(
                    tr('Open dataset builder', 'Відкрити конструктор'),
                  ),
                ),
              ],
            ),
          ),
        ),
      for (final job in _jobs)
        Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: _jobCard(job),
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
        ? tr('Auditing files', 'Аудит файлів')
        : job['phase'] == 'packaging'
        ? tr('Packaging ZIP', 'Пакування ZIP')
        : switch (job['status']) {
            'PENDING' => tr('Queued', 'У черзі'),
            'PROGRESS' => tr('Generating', 'Генерація'),
            'SUCCESS' => tr('Ready', 'Готово'),
            'FAILURE' => tr('Failed', 'Помилка'),
            'CANCELLED' => tr('Cancelled', 'Скасовано'),
            _ => '${job['status']}',
          };
    return SectionCard(
      padding: 18,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  color: mint.withValues(alpha: 0.08),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(
                  ready ? Icons.folder_outlined : Icons.memory,
                  color: mint,
                  size: 20,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      job['project_name'] as String,
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    Text(
                      '${(job['format'] as String? ?? 'data').toUpperCase()} · ${job['package'] == 'zip' ? 'ZIP' : tr('separate files', 'окремі файли')}${workers == null ? '' : ' · $workers ${tr('workers', 'воркерів')}'}',
                      style: const TextStyle(color: muted, fontSize: 12),
                    ),
                  ],
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 5,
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
          const SizedBox(height: 14),
          LinearProgressIndicator(
            value: ((job['percent'] as num? ?? 0) / 100).clamp(0, 1).toDouble(),
            minHeight: 4,
            borderRadius: BorderRadius.circular(8),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 20,
            runSpacing: 6,
            children: [
              Text(
                '${groupedNumber(job['current'] as num? ?? 0)} / ${groupedNumber(job['total'] as num? ?? 0)} ${tr('rows', 'рядків')}',
                style: const TextStyle(fontSize: 12, color: muted),
              ),
              if (job['rows_per_second'] is num)
                Text(
                  '${groupedNumber(job['rows_per_second'] as num)} ${tr('rows/s', 'ряд/с')}',
                  style: const TextStyle(fontSize: 12, color: mint),
                ),
              if (job['elapsed_seconds'] is num)
                Text(
                  durationLabel(job['elapsed_seconds'] as num),
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (active && job['eta_seconds'] is num)
                Text(
                  '~${durationLabel(job['eta_seconds'] as num)}',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (ready && job['bytes'] is num)
                Text(
                  byteSize(job['bytes'] as num),
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (job['effective_seed'] != null)
                Text(
                  'Seed ${job['effective_seed']}',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              if (active && job['cpu_percent'] is num)
                Text(
                  'CPU ${(job['cpu_percent'] as num).toStringAsFixed(0)}%',
                  style: const TextStyle(fontSize: 12, color: mint),
                ),
              if (active && job['rss_mib'] is num)
                Text(
                  'RAM ${(job['rss_mib'] as num).toStringAsFixed(0)} MiB',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
            ],
          ),
          if (job['phase'] == 'auditing') ...[
            const SizedBox(height: 8),
            Text(
              '${tr('Audited', 'Перевірено')} ${groupedNumber(job['audit_current'] as num? ?? 0)} / ${groupedNumber(job['audit_total'] as num? ?? 0)}',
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
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (ready &&
                  (job['package'] == 'zip' || job['download_url'] != null))
                FilledButton.tonalIcon(
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          if (await _api.download(job)) {
                            _message(tr('Export saved.', 'Експорт збережено.'));
                          }
                        }),
                  icon: const Icon(Icons.download, size: 17),
                  label: Text(tr('Download ZIP', 'Завантажити ZIP')),
                ),
              if (ready && job['package'] != 'zip')
                FilledButton.tonalIcon(
                  onPressed: _busy ? null : () => _run(() => _showFiles(job)),
                  icon: const Icon(Icons.folder_open_outlined, size: 17),
                  label: Text(
                    '${tr('Browse', 'Файли')} (${job['file_count'] ?? ''})',
                  ),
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
                              title: Text(tr('Quality report', 'Звіт якості')),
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
                                  child: Text(tr('Close', 'Закрити')),
                                ),
                              ],
                            ),
                          );
                        }),
                  icon: const Icon(Icons.fact_check_outlined, size: 17),
                  label: Text(tr('Quality report', 'Звіт якості')),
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
                  icon: const Icon(Icons.stop, size: 17),
                  label: Text(
                    job['cancel_requested'] == true
                        ? tr('Stopping…', 'Зупинка…')
                        : tr('Cancel', 'Скасувати'),
                  ),
                ),
              if (!active)
                TextButton.icon(
                  onPressed: _busy
                      ? null
                      : () => _run(() async {
                          if (await confirm(
                            context,
                            tr(
                              'Delete this task and its generated files?',
                              'Видалити це завдання та згенеровані файли?',
                            ),
                          )) {
                            await _api.call(
                              'DELETE',
                              'tasks/${job['task_id']}/',
                            );
                            await _refreshJobs();
                          }
                        }),
                  icon: const Icon(Icons.delete_outline, size: 17),
                  label: Text(tr('Delete', 'Видалити')),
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

class _PaletteCommand {
  const _PaletteCommand(this.title, this.category, this.icon, this.onRun);
  final String title, category;
  final IconData icon;
  final VoidCallback onRun;
}

class _CommandPaletteDialog extends StatefulWidget {
  const _CommandPaletteDialog({required this.commands});
  final List<_PaletteCommand> commands;
  @override
  State<_CommandPaletteDialog> createState() => _CommandPaletteDialogState();
}

class _CommandPaletteDialogState extends State<_CommandPaletteDialog> {
  final _search = TextEditingController();

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  List<_PaletteCommand> get _filtered {
    final q = _search.text.trim().toLowerCase();
    if (q.isEmpty) return widget.commands;
    return widget.commands
        .where(
          (c) =>
              c.title.toLowerCase().contains(q) ||
              c.category.toLowerCase().contains(q),
        )
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    final list = _filtered;
    final screen = MediaQuery.sizeOf(context);
    return Dialog(
      insetPadding: const EdgeInsets.symmetric(horizontal: 20, vertical: 32),
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxWidth: math.min(560, screen.width - 32),
          maxHeight: math.min(480, screen.height * 0.72),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Padding(
              padding: const EdgeInsets.all(14),
              child: TextField(
                key: const ValueKey('palette-search'),
                controller: _search,
                autofocus: true,
                decoration: InputDecoration(
                  prefixIcon: const Icon(Icons.search, size: 19),
                  hintText: tr(
                    'Search actions, templates, formats, columns…',
                    'Пошук дій, шаблонів, форматів, колонок…',
                  ),
                ),
                onChanged: (_) => setState(() {}),
                onSubmitted: (_) {
                  if (list.isNotEmpty) Navigator.pop(context, list.first);
                },
              ),
            ),
            const Divider(height: 1),
            Expanded(
              child: list.isEmpty
                  ? Center(
                      child: Text(
                        tr('No matching commands', 'Команд не знайдено'),
                        style: const TextStyle(color: muted, fontSize: 13),
                      ),
                    )
                  : ListView.builder(
                      itemCount: list.length,
                      itemBuilder: (_, i) {
                        final cmd = list[i];
                        return ListTile(
                          dense: true,
                          leading: Icon(cmd.icon, size: 18, color: mint),
                          title: Text(
                            cmd.title,
                            style: const TextStyle(fontSize: 13),
                          ),
                          trailing: Text(
                            cmd.category,
                            style: const TextStyle(fontSize: 11, color: muted),
                          ),
                          onTap: () => Navigator.pop(context, cmd),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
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
      title: Text('${widget.job['project_name']} · ${tr('files', 'файли')}'),
      content: SizedBox(
        width: 760,
        height: MediaQuery.sizeOf(context).height * 0.65,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: _search,
              decoration: InputDecoration(
                labelText: tr(
                  'Find a table, split or part',
                  'Пошук таблиці, спліту або частини',
                ),
                prefixIcon: const Icon(Icons.search),
              ),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: 12),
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
                            tooltip: tr('Download file', 'Завантажити файл'),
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
