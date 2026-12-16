import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';

import 'api.dart';
import 'design.dart';
import 'editors.dart';
import 'l10n.dart';
import 'template_syntax.dart';

/// Only an empty authoring scaffold: no domain text, dictionary or production preset.
Json blankRulePack(String name) => {
  'version': 1,
  'name': name,
  'slots': <String, dynamic>{},
  'rules': <String, dynamic>{},
  'paths': <dynamic>[],
  'tools': <String, dynamic>{},
  'profile': <String, dynamic>{'kind': 'messages', 'system': ''},
  'quality': <String, dynamic>{'strict': true},
  'provenance': <String, dynamic>{},
};

String _sanitizeId(String raw, String fallback) {
  final cleaned = raw
      .trim()
      .replaceAll(RegExp(r'[^A-Za-z0-9_]'), '_')
      .replaceAll(RegExp(r'_+'), '_');
  if (cleaned.isEmpty) return fallback;
  final prefixed = RegExp(r'^[0-9]').hasMatch(cleaned) ? '_$cleaned' : cleaned;
  return prefixed.length > 64 ? prefixed.substring(0, 64) : prefixed;
}

class ProceduralPanel extends StatefulWidget {
  const ProceduralPanel({
    super.key,
    required this.config,
    required this.api,
    required this.onChanged,
    required this.connected,
    this.llmConfigured = false,
    this.preview = const {},
    this.qualityNotes = const [],
  });
  final Json config, preview;
  final ZeroApi api;
  final ValueChanged<Json> onChanged;
  final bool connected;
  final bool llmConfigured;
  final List<dynamic> qualityNotes;

  @override
  State<ProceduralPanel> createState() => _ProceduralPanelState();
}

class _ProceduralPanelState extends State<ProceduralPanel> {
  String? _selected, _error;
  Json _validated = {};
  bool _checking = false;
  Json get _packs => (widget.config['rule_packs'] as Json?) ?? {};

  void _change(void Function(Json) edit) {
    final config = cloneJson(widget.config);
    config.putIfAbsent('rule_packs', () => <String, dynamic>{});
    edit(config);
    setState(() {
      _error = null;
      _validated = {};
    });
    widget.onChanged(config);
  }

  Future<void> _action(Future<void> Function() action) async {
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  Future<void> _create() async {
    final name = await editText(
      context,
      tr('Create rule pack', 'Створити пакет правил'),
      'rules',
      label: tr('Pack identifier', 'Ідентифікатор пакета'),
    );
    if (name == null || !mounted) return;
    if (!RegExp(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$').hasMatch(name) ||
        _packs.containsKey(name)) {
      throw const FormatException(
        'Use a new identifier: letters, digits and _.',
      );
    }
    _change((config) => config['rule_packs'][name] = blankRulePack(name));
    setState(() => _selected = name);
  }

  Future<void> _import() async {
    final file = await openFile(
      acceptedTypeGroups: [
        const XTypeGroup(label: 'Rule pack JSON', extensions: ['json']),
      ],
    );
    if (file == null) return;
    if (await file.length() > 1500000) {
      throw const FormatException('Rule packs are limited to 1.5 MB.');
    }
    final raw = jsonDecode(await file.readAsString());
    if (raw is! Json || raw['name'] is! String) {
      throw const FormatException('Expected a rule pack with a name.');
    }
    final name = raw['name'] as String;
    if (_packs.containsKey(name)) {
      throw const FormatException('This pack exists; import under a new name.');
    }
    if (!RegExp(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$').hasMatch(name)) {
      throw const FormatException('Rule pack names must be identifiers.');
    }
    final result = widget.connected
        ? await widget.api.call('POST', 'rule-packs/validate/', {'pack': raw})
              as Json
        : {'pack': raw};
    if (!mounted) return;
    _change((config) => config['rule_packs'][name] = result['pack']);
    setState(() => _selected = name);
  }

  Future<void> _validate(String name) async {
    setState(() => _checking = true);
    try {
      final result =
          await widget.api.call('POST', 'rule-packs/validate/', {
                'pack': _packs[name],
              })
              as Json;
      if (mounted) setState(() => _validated = result);
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Future<void> _edit(String name, Json pack) async {
    final result = await showDialog<Json>(
      context: context,
      builder: (_) => RulePackEditor(
        pack: pack,
        api: widget.api,
        connected: widget.connected,
        llmConfigured: widget.llmConfigured,
      ),
    );
    if (result != null && mounted) {
      _change((config) => config['rule_packs'][name] = result);
    }
  }

  Future<void> _removePack(String name) async {
    if (!await confirm(
      context,
      tr(
        'Remove rule pack “$name” and any scenario tables using it?',
        'Видалити пакет «$name» і пов’язані таблиці сценаріїв?',
      ),
    )) {
      return;
    }
    if (!mounted) return;
    _change((config) {
      (config['rule_packs'] as Json).remove(name);
      (config['tables'] as List).removeWhere(
        (t) => t['scenario'] is Json && t['scenario']['pack'] == name,
      );
      if ((config['tables'] as List).isEmpty) {
        (config['tables'] as List).add(newTable('data'));
      }
    });
    setState(() => _selected = null);
  }

  void _enable(String name) {
    _change((config) {
      final tables = config['tables'] as List;
      final existing = tables.indexWhere(
        (t) => t['scenario'] is Json && t['scenario']['pack'] == name,
      );
      final table = <String, dynamic>{
        'name': 'training',
        'scenario': <String, dynamic>{
          'pack': name,
          'families': 100,
          'variants': 1,
        },
      };
      if (existing < 0) {
        var tableName = 'training';
        var suffix = 1;
        while (tables.any((t) => t['name'] == tableName)) {
          tableName = 'training_${suffix++}';
        }
        table['name'] = tableName;
        final blank = tables.indexWhere(
          (t) =>
              t['scenario'] == null &&
              t['name'] == 'data' &&
              t['fields'] is List &&
              (t['fields'] as List).length == 1 &&
              t['fields'][0]['name'] == 'id' &&
              t['fields'][0]['generator'] == 'sequence',
        );
        if (blank >= 0) {
          tables[blank] = table;
        } else {
          tables.add(table);
        }
      }
      config['format'] = 'jsonl';
    });
  }

  @override
  Widget build(BuildContext context) {
    final name = _packs.containsKey(_selected)
        ? _selected
        : _packs.keys.firstOrNull;
    final pack = name == null ? null : _packs[name] as Json;
    final tables = (widget.config['tables'] as List)
        .where((t) => t['scenario'] is Json)
        .cast<Json>()
        .toList();
    final has801010 =
        widget.config['splits'] is Map &&
        (widget.config['splits'] as Map)['train'] != null;

    return SectionCard(
      padding: 18,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 10,
            runSpacing: 8,
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Text(
                    tr(
                      'LoRA & Training Scenarios',
                      'Сценарії навчання (LoRA DSL)',
                    ),
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  Text(
                    '${_packs.length} ${tr('packs', 'паків')} · ${tables.length} ${tr('scenarios', 'сценаріїв')}',
                    style: const TextStyle(color: muted, fontSize: 12),
                  ),
                ],
              ),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  FilledButton.tonalIcon(
                    onPressed: () => _action(_create),
                    icon: const Icon(Icons.add, size: 17),
                    label: Text(tr('Create', 'Створити')),
                  ),
                  OutlinedButton.icon(
                    onPressed: () => _action(_import),
                    icon: const Icon(Icons.file_open_outlined, size: 17),
                    label: Text(tr('Import', 'Імпорт')),
                  ),
                  if (pack != null && name != null) ...[
                    FilledButton.icon(
                      key: const ValueKey('edit-rule-pack'),
                      onPressed: () => _action(() => _edit(name, pack)),
                      icon: const Icon(Icons.edit_outlined, size: 17),
                      label: Text(tr('Edit', 'Редагувати')),
                    ),
                    PopupMenuButton<String>(
                      key: const ValueKey('pack-overflow-menu'),
                      tooltip: tr('Pack actions', 'Дії з пакетом'),
                      icon: const Icon(Icons.more_horiz, size: 20),
                      onSelected: (action) {
                        switch (action) {
                          case 'validate':
                            unawaited(_action(() => _validate(name)));
                          case 'export':
                            unawaited(
                              _action(() async {
                                await widget.api.saveRulePack(pack);
                              }),
                            );
                          case 'enable':
                            _enable(name);
                          case 'remove':
                            unawaited(_action(() => _removePack(name)));
                        }
                      },
                      itemBuilder: (_) => [
                        PopupMenuItem(
                          value: 'validate',
                          enabled: widget.connected && !_checking,
                          child: Text(
                            _checking
                                ? tr('Checking…', 'Перевірка…')
                                : tr('Validate', 'Перевірити'),
                          ),
                        ),
                        PopupMenuItem(
                          value: 'export',
                          child: Text(tr('Export', 'Експортувати')),
                        ),
                        PopupMenuItem(
                          value: 'enable',
                          enabled: (pack['paths'] as List? ?? []).isNotEmpty,
                          child: Text(
                            tr('Use for training', 'Використати для навчання'),
                          ),
                        ),
                        const PopupMenuDivider(),
                        PopupMenuItem(
                          value: 'remove',
                          child: Text(tr('Remove', 'Видалити')),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ],
          ),
          if (_packs.isNotEmpty) ...[
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                for (final key in _packs.keys)
                  ChoiceChip(
                    label: Text(key),
                    selected: key == name,
                    onSelected: (_) => setState(() => _selected = key),
                  ),
                if (pack != null)
                  Text(
                    '${(pack['profile'] as Json?)?['kind'] ?? 'messages'} · ${(pack['slots'] as Map?)?.length ?? 0} ${tr('vars', 'змінних')} · ${(pack['paths'] as List?)?.length ?? 0} ${tr('flows', 'сценаріїв')} · ${(pack['tools'] as Map?)?.length ?? 0} ${tr('tools', 'інструм.')}',
                    style: const TextStyle(color: muted, fontSize: 12),
                  ),
              ],
            ),
          ],
          if (_validated.isNotEmpty) ...[
            const SizedBox(height: 12),
            InfoNote(
              'Pack structure checked · ${_validated['rules']} rules, ${_validated['paths']} paths.',
            ),
          ],
          if (tables.isNotEmpty) ...[
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: Text(
                    tr(
                      '80 / 10 / 10 family-disjoint split',
                      'Спліт 80 / 10 / 10 (без витоку сімей)',
                    ),
                    style: const TextStyle(fontSize: 13),
                  ),
                ),
                Switch(
                  key: const ValueKey('procedural-split-switch'),
                  value: has801010,
                  onChanged: (v) => _change((config) {
                    if (v) {
                      config['splits'] = {
                        'train': 0.8,
                        'validation': 0.1,
                        'test': 0.1,
                      };
                    } else {
                      config.remove('splits');
                    }
                  }),
                ),
              ],
            ),
            for (final table in tables) ...[
              const SizedBox(height: 12),
              _coverage(table),
            ],
          ] else if (pack != null && (pack['paths'] as List? ?? []).isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Align(
                alignment: Alignment.centerLeft,
                child: OutlinedButton.icon(
                  onPressed: () => _enable(name!),
                  icon: const Icon(Icons.playlist_add, size: 17),
                  label: Text(
                    tr('Use for training', 'Використати для навчання'),
                  ),
                ),
              ),
            ),
          if (_error != null) ...[
            const SizedBox(height: 12),
            InfoNote(_error!, warning: true),
          ],
          for (final note in widget.qualityNotes)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: InfoNote('$note'),
            ),
        ],
      ),
    );
  }

  Widget _coverage(Json table) {
    final settings = table['scenario'] as Json;
    void update(String key, dynamic value) => _change((config) {
      final target =
          (config['tables'] as List).firstWhere(
                (t) => t['name'] == table['name'],
              )
              as Json;
      target.remove('rows_count');
      target.remove('fields');
      target['scenario'][key] = value;
    });
    final summary = widget.preview[table['name']] as Json?;
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: ink,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: stroke),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  '${table['name']} · ${settings['pack']}',
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    fontSize: 13,
                  ),
                ),
              ),
              PopupMenuButton<String>(
                tooltip: tr('Scenario table actions', 'Дії таблиці сценарію'),
                icon: const Icon(Icons.more_horiz, size: 19, color: muted),
                onSelected: (action) {
                  if (action == 'quotas') {
                    unawaited(
                      _action(() async {
                        final value = await editJson(
                          context,
                          tr(
                            'Exact family counts by group',
                            'Точні квоти сімей по групах',
                          ),
                          settings['family_counts'] ?? {},
                          help:
                              'One count per group; their sum must equal semantic families.',
                        );
                        if (value is Json && mounted) {
                          update('family_counts', value);
                        }
                      }),
                    );
                  } else if (action == 'weights') {
                    _change((config) {
                      final target =
                          (config['tables'] as List).firstWhere(
                                (t) => t['name'] == table['name'],
                              )
                              as Json;
                      (target['scenario'] as Json).remove('family_counts');
                      target.remove('rows_count');
                      target.remove('fields');
                    });
                  } else if (action == 'remove') {
                    _change(
                      (config) => (config['tables'] as List).removeWhere(
                        (t) => t['name'] == table['name'],
                      ),
                    );
                  }
                },
                itemBuilder: (_) => [
                  PopupMenuItem(
                    value: 'quotas',
                    child: Text(tr('Exact family quotas', 'Точні квоти сімей')),
                  ),
                  PopupMenuItem(
                    value: 'weights',
                    child: Text(
                      tr(
                        'Use family weights instead',
                        'Використовувати ваги сімей',
                      ),
                    ),
                  ),
                  const PopupMenuDivider(),
                  PopupMenuItem(
                    value: 'remove',
                    child: Text(
                      tr('Remove scenario table', 'Видалити таблицю сценарію'),
                    ),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 12,
            runSpacing: 12,
            children: [
              for (final entry in {
                'families': tr('Semantic families', 'Семантичних сімей'),
                'variants': tr('Surface variants', 'Варіантів формулювань'),
                'train_multiple': tr('Train multiple', 'Множник train'),
              }.entries)
                SizedBox(
                  width: 170,
                  child: TextFormField(
                    key: ValueKey('${table['name']}-${entry.key}'),
                    initialValue:
                        '${settings[entry.key] ?? (entry.key == 'families' ? 100 : 1)}',
                    decoration: InputDecoration(labelText: entry.value),
                    keyboardType: TextInputType.number,
                    onChanged: (v) {
                      final parsed = int.tryParse(v.trim());
                      if (parsed == null || parsed < 1) return;
                      settings[entry.key] = parsed;
                      table.remove('rows_count');
                      table.remove('fields');
                    },
                  ),
                ),
            ],
          ),
          if (summary != null)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: InfoNote(
                'Planned ${summary['rows']} records across ${summary['families']} families · splits: ${summary['split_rows']}.',
              ),
            ),
        ],
      ),
    );
  }
}

enum _RulePackView { guided, expertTabs, expertJson }

class RulePackEditor extends StatefulWidget {
  const RulePackEditor({
    super.key,
    required this.pack,
    required this.api,
    required this.connected,
    this.llmConfigured = false,
  });
  final Json pack;
  final ZeroApi api;
  final bool connected;
  final bool llmConfigured;

  @override
  State<RulePackEditor> createState() => _RulePackEditorState();
}

class _RulePackEditorState extends State<RulePackEditor> {
  late Json _pack = cloneJson(widget.pack);
  _RulePackView _view = _RulePackView.guided;
  int _guidedStep = 0; // 0: Format & Tools, 1: Variables, 2: Flows & Test
  int _tab = 0, _revision = 0;
  final List<String> _undo = [], _redo = [];
  late String _checkpoint = jsonEncode(_pack);
  bool _checking = false;
  bool _testingSample = false;
  bool _expanding = false;
  String? _error;
  Json? _sampleRow;
  String? _sampleError;
  late final _json = TextEditingController(text: prettyJson.convert(_pack));

  // Guided Flow text controllers for smooth editing & {var} chip insertion.
  final Map<String, TextEditingController> _flowControllers = {};
  String? _activeFlowFieldKey;
  void Function(String)? _activeFlowSync;

  static const tabs = ['Contract', 'Slots', 'Grammar', 'Paths', 'Quality'];

  static const _profiles = [
    ('messages', 'Messages / Chat', 'OpenAI / TRL chat messages'),
    ('qwen-react', 'Qwen ReAct', 'Tool calling + ChatML'),
    ('alpaca', 'Alpaca', 'instruction / input / output'),
    ('sharegpt', 'ShareGPT', 'conversations (human / gpt)'),
    ('dpo', 'DPO', 'prompt / chosen / rejected'),
    ('pretraining', 'Pretraining', 'Plain document text stream'),
  ];

  @override
  void dispose() {
    _json.dispose();
    for (final c in _flowControllers.values) {
      c.dispose();
    }
    super.dispose();
  }

  void _clearFlowControllers() {
    for (final c in _flowControllers.values) {
      c.dispose();
    }
    _flowControllers.clear();
    _activeFlowFieldKey = null;
    _activeFlowSync = null;
  }

  TextEditingController _flowCtrl(String key, String initialText) {
    return _flowControllers.putIfAbsent(
      key,
      () => TextEditingController(text: initialText),
    );
  }

  Future<void> _run(Future<void> Function() action) async {
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  void _set(void Function() update, {bool resetFlowCtrls = false}) =>
      setState(() {
        if (_undo.isEmpty || _undo.last != _checkpoint) {
          _undo.add(_checkpoint);
          if (_undo.length > 30) _undo.removeAt(0);
        }
        _redo.clear();
        update();
        if (resetFlowCtrls) _clearFlowControllers();
        _checkpoint = jsonEncode(_pack);
        _error = null;
        _revision++;
      });

  void _history(bool redo) => setState(() {
    final source = redo ? _redo : _undo;
    if (source.isEmpty) return;
    (redo ? _undo : _redo).add(jsonEncode(_pack));
    _pack = jsonDecode(source.removeLast()) as Json;
    _checkpoint = jsonEncode(_pack);
    _json.text = prettyJson.convert(_pack);
    _clearFlowControllers();
    _revision++;
    _error = null;
  });

  Widget _issues(String path) {
    final pattern = RegExp(
      '(^|[\\s\\.,\\[])${RegExp.escape(path)}(\$|[:\\.\\[\\s])',
    );
    final errors = (_error ?? '')
        .split('\n')
        .where((line) => pattern.hasMatch(line))
        .toList();
    return errors.isEmpty
        ? const SizedBox.shrink()
        : Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: InfoNote(errors.join('\n'), warning: true),
          );
  }

  Future<void> _save() async {
    setState(() => _checking = true);
    try {
      if (_view == _RulePackView.expertJson) {
        final value = jsonDecode(_json.text);
        if (value is! Json) {
          throw const FormatException('Expected a rule-pack object.');
        }
        _pack = _shape(value);
      }
      if (widget.connected) {
        final result =
            await widget.api.call('POST', 'rule-packs/validate/', {
                  'pack': _pack,
                })
                as Json;
        _pack = result['pack'] as Json;
      }
      if (mounted) Navigator.pop(context, _pack);
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Json _shape(Json value) {
    for (final key in [
      'slots',
      'rules',
      'tools',
      'profile',
      'quality',
      'provenance',
    ]) {
      if (value[key] != null && value[key] is! Json) {
        throw FormatException('$key: expected an object.');
      }
      value.putIfAbsent(key, () => <String, dynamic>{});
    }
    if (value['paths'] != null && value['paths'] is! List) {
      throw const FormatException('paths: expected an array.');
    }
    value.putIfAbsent('paths', () => <dynamic>[]);
    for (final path in value['paths'] as List) {
      if (path is! Json || path['steps'] is! List) {
        throw const FormatException(
          'Each path needs an object and a steps array.',
        );
      }
      for (final step in path['steps'] as List) {
        if (step is! Json || step['target'] is! Json) {
          throw const FormatException('Each step needs a target object.');
        }
      }
    }
    return value;
  }

  void _switchView(_RulePackView next) {
    if (next == _view) return;
    try {
      if (_view == _RulePackView.expertJson) {
        final value = jsonDecode(_json.text);
        if (value is! Json) {
          throw const FormatException('Expected a pack object.');
        }
        _pack = _shape(value);
        _clearFlowControllers();
      }
      if (next == _RulePackView.expertJson) {
        _json.text = prettyJson.convert(_pack);
      }
      if (next == _RulePackView.guided) {
        _clearFlowControllers();
      }
      setState(() {
        _view = next;
        _error = null;
        _revision++;
      });
    } catch (e) {
      setState(() => _error = '$e');
    }
  }

  // ---------------------------------------------------------------------------
  // Guided 3-Step LoRA Builder Helpers
  // ---------------------------------------------------------------------------

  Set<String> get _slotNames => (_pack['slots'] as Json).keys.toSet();
  Set<String> get _ruleNames => (_pack['rules'] as Json).keys.toSet();

  List<String> get _nonConstantSlots {
    final slots = _pack['slots'] as Json;
    return [
      for (final entry in slots.entries)
        if (entry.value is Json &&
            !(entry.value as Json).containsKey('derive') &&
            !(entry.value as Json).containsKey('value') &&
            !(entry.value as Json).containsKey('weights'))
          entry.key,
    ];
  }

  void _syncPathGrounding(Json path, String reqText) {
    final slots = _slotNames;
    final usedInReq = extractTemplateVars(reqText);
    final reqFacts =
        (path['request_facts'] as Json?) ??
        (path['request_facts'] = <String, dynamic>{});
    // Auto-populate request_facts for any {slot} used in request.
    for (final v in usedInReq) {
      if (slots.contains(v)) {
        reqFacts[v] = {'slot': v};
      }
    }
    // Keep family_key valid (distinct non-constant input slots without weights).
    final nonConst = _nonConstantSlots;
    final fromReq = [
      for (final v in usedInReq)
        if (nonConst.contains(v)) v,
    ];
    final currentKey = [
      for (final k in (path['family_key'] as List? ?? const []))
        if (k is String && nonConst.contains(k)) k,
    ];
    if (fromReq.isNotEmpty) {
      path['family_key'] = fromReq.toSet().toList();
    } else if (currentKey.isNotEmpty) {
      path['family_key'] = currentKey.toSet().toList();
    } else if (nonConst.isNotEmpty) {
      path['family_key'] = [nonConst.first];
    }
    if ((path['bucket'] as String? ?? '').isEmpty) {
      path['bucket'] = 'general';
    }
    if ((path['family'] as String? ?? '').isEmpty) {
      path['family'] = _sanitizeId(path['id'] as String? ?? 'flow', 'flow');
    }
  }

  void _insertVariableChip(String varName) {
    final key = _activeFlowFieldKey;
    final ctrl = key != null ? _flowControllers[key] : null;
    if (ctrl == null) return;
    final token = '{$varName}';
    final sel = ctrl.selection;
    final text = ctrl.text;
    final start = sel.isValid ? sel.start : text.length;
    final end = sel.isValid ? sel.end : text.length;
    final nextText = text.replaceRange(start, end, token);
    ctrl.value = TextEditingValue(
      text: nextText,
      selection: TextSelection.collapsed(offset: start + token.length),
    );
    _activeFlowSync?.call(nextText);
  }

  Future<void> _expandFieldPhrasings(
    TextEditingController ctrl,
    void Function(String) onUpdated,
  ) async {
    final seed = ctrl.text.trim();
    if (seed.isEmpty) {
      setState(
        () => _error = tr(
          'Type a starting sentence first before expanding phrasings.',
          'Спочатку введіть базове речення для розширення варіантів.',
        ),
      );
      return;
    }
    setState(() {
      _expanding = true;
      _error = null;
    });
    try {
      final variants = await widget.api.expandPhrasings(
        intent: seed,
        examples: [seed],
        language: appLang.value == AppLang.uk ? 'uk' : 'en',
        count: 6,
      );
      if (!mounted) return;
      final cleaned = variants
          .map(
            (s) => s
                .trim()
                .replaceAll('[', '')
                .replaceAll(']', '')
                .replaceAll('|', '/'),
          )
          .where((s) => s.isNotEmpty)
          .toSet()
          .toList();
      if (cleaned.isNotEmpty) {
        final combined = cleaned.length == 1
            ? cleaned.first
            : '[${cleaned.join(' | ')}]';
        ctrl.text = combined;
        onUpdated(combined);
      }
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _expanding = false);
    }
  }

  Future<void> _testOneSample() async {
    setState(() {
      _testingSample = true;
      _sampleError = null;
      _sampleRow = null;
    });
    try {
      final packCopy = cloneJson(_pack);
      final packName = _sanitizeId(
        packCopy['name'] as String? ?? 'pack',
        'pack',
      );
      packCopy['name'] = packName;
      final previewConfig = <String, dynamic>{
        'version': 2,
        'project_name': 'sample_preview',
        'format': 'jsonl',
        'seed': null,
        'rule_packs': {packName: packCopy},
        'tables': [
          {
            'name': 'sample',
            'scenario': {'pack': packName, 'families': 2, 'variants': 1},
          },
        ],
      };
      final result = await widget.api.preview(previewConfig, 1);
      if (!mounted) return;
      final tables = result['tables'] as Json? ?? {};
      final rows = tables['sample'] as List? ?? const [];
      setState(() {
        _sampleRow = rows.isNotEmpty && rows.first is Json
            ? rows.first as Json
            : null;
        if (_sampleRow == null) {
          _sampleError = tr(
            'Preview returned 0 records. Check that you have at least 1 variable and 1 flow.',
            'Прев’ю повернуло 0 записів. Перевірте наявність хоча б 1 змінної та 1 сценарію.',
          );
        }
      });
    } catch (e) {
      if (mounted) setState(() => _sampleError = '$e');
    } finally {
      if (mounted) setState(() => _testingSample = false);
    }
  }

  // --- Step 1: Format & Tools ---
  Widget _guidedStep1() {
    final profile =
        _pack.putIfAbsent('profile', () => <String, dynamic>{}) as Json;
    final tools = _pack.putIfAbsent('tools', () => <String, dynamic>{}) as Json;
    final kind = profile['kind'] as String? ?? 'messages';
    final systemText = profile['system'] is String
        ? profile['system'] as String
        : (formatTemplateSyntax(profile['system']) ?? '');

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          tr(
            '1. Output format & system prompt',
            '1. Формат навчання та системний промпт',
          ),
          style: Theme.of(context).textTheme.titleMedium,
        ),
        const SizedBox(height: 12),
        TextFormField(
          key: ValueKey('g-pack-name-$_revision'),
          initialValue: _pack['name'] as String? ?? 'rules',
          decoration: InputDecoration(
            labelText: tr('Pack identifier', 'Ідентифікатор пакета'),
          ),
          onChanged: (v) => _pack['name'] = _sanitizeId(v, 'rules'),
        ),
        const SizedBox(height: 14),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final (id, title, subtitle) in _profiles)
              ChoiceChip(
                key: ValueKey('profile-$id'),
                label: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    Text(
                      subtitle,
                      style: const TextStyle(fontSize: 10, color: muted),
                    ),
                  ],
                ),
                selected: kind == id,
                onSelected: (_) => _set(() => profile['kind'] = id),
              ),
          ],
        ),
        const SizedBox(height: 14),
        TextFormField(
          key: ValueKey('g-system-$_revision'),
          initialValue: systemText,
          minLines: 2,
          maxLines: 5,
          decoration: InputDecoration(
            labelText: tr('System prompt', 'Системний промпт'),
            hintText: tr(
              'You are a helpful assistant that answers concisely using verified facts.',
              'Ти корисний асистент, що відповідає стисло на основі перевірених фактів.',
            ),
          ),
          onChanged: (v) => profile['system'] = v,
        ),
        const SizedBox(height: 20),
        Row(
          children: [
            Expanded(
              child: Text(
                tr('Local tools (optional)', 'Локальні інструменти (опційно)'),
                style: Theme.of(context).textTheme.titleMedium,
              ),
            ),
            FilledButton.tonalIcon(
              key: const ValueKey('guided-add-tool'),
              onPressed: () async {
                final toolName = await editText(
                  context,
                  tr('Add tool', 'Додати інструмент'),
                  'lookup_item',
                  label: tr(
                    'Tool name (snake_case)',
                    'Назва інструменту (snake_case)',
                  ),
                );
                if (toolName == null || !mounted) return;
                final id = _sanitizeId(toolName, 'tool_${tools.length + 1}');
                if (tools.containsKey(id)) return;
                _set(() {
                  tools[id] = {
                    'input': {
                      'type': 'object',
                      'properties': <String, dynamic>{},
                      'required': <String>[],
                      'additionalProperties': false,
                    },
                    'grounded_args': <String>[],
                  };
                });
              },
              icon: const Icon(Icons.add, size: 17),
              label: Text(tr('Add tool', 'Додати інструмент')),
            ),
          ],
        ),
        const SizedBox(height: 8),
        if (tools.isEmpty)
          Text(
            tr(
              'No tools yet. Add one if your model calls functions (e.g. Qwen ReAct / tool-calling SFT).',
              'Інструментів ще немає. Додайте інструмент для навчання виклику функцій (ReAct).',
            ),
            style: const TextStyle(color: muted, fontSize: 12),
          )
        else
          for (final entry in tools.entries)
            _guidedToolCard(entry.key, entry.value as Json),
      ],
    );
  }

  Widget _guidedToolCard(String name, Json tool) {
    final props = (tool['input'] as Json?)?['properties'] as Json? ?? {};
    final argsList = props.keys.toList();
    return Container(
      key: ValueKey('g-tool-$name-$_revision'),
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: ink,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: stroke),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(Icons.build_outlined, size: 16, color: mint),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  name,
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    fontSize: 13,
                  ),
                ),
              ),
              IconButton(
                tooltip: tr('Remove tool', 'Видалити інструмент'),
                icon: const Icon(Icons.delete_outline, size: 18, color: muted),
                onPressed: () =>
                    _set(() => (_pack['tools'] as Json).remove(name)),
              ),
            ],
          ),
          const SizedBox(height: 8),
          TextFormField(
            initialValue: argsList.join(', '),
            decoration: InputDecoration(
              labelText: tr(
                'Argument names (comma-separated)',
                'Назви аргументів (через кому)',
              ),
              hintText: 'order_id, customer_id',
            ),
            onChanged: (v) {
              final args = v
                  .split(',')
                  .map((s) => s.trim())
                  .where((s) => s.isNotEmpty)
                  .map((s) => _sanitizeId(s, 'arg'))
                  .toSet()
                  .toList();
              tool['input'] = {
                'type': 'object',
                'properties': {
                  for (final arg in args) arg: {'type': 'string'},
                },
                'required': args,
                'additionalProperties': false,
              };
              tool['grounded_args'] = args;
            },
          ),
        ],
      ),
    );
  }

  // --- Step 2: Variables (Slots) ---
  Widget _guidedStep2() {
    final slots = _pack['slots'] as Json;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: Text(
                tr('2. Variables (Slots)', '2. Змінні (Слоти)'),
                style: Theme.of(context).textTheme.titleMedium,
              ),
            ),
            FilledButton.tonalIcon(
              key: const ValueKey('guided-add-var'),
              onPressed: () async {
                final raw = await editText(
                  context,
                  tr('Add variable', 'Додати змінну'),
                  'topic',
                  label: tr(
                    'Variable name (snake_case)',
                    'Назва змінної (snake_case)',
                  ),
                );
                if (raw == null || !mounted) return;
                final id = _sanitizeId(raw, 'var_${slots.length + 1}');
                if (slots.containsKey(id)) return;
                _set(() {
                  slots[id] = {
                    'type': 'string',
                    'choices': ['alpha', 'beta', 'gamma'],
                  };
                });
              },
              icon: const Icon(Icons.add, size: 17),
              label: Text(tr('Add variable', 'Додати змінну')),
            ),
          ],
        ),
        const SizedBox(height: 8),
        Text(
          tr(
            'Define variables you can drop into requests and answers as {variable_name}.',
            'Визначте змінні, які можна вставляти у запити й відповіді як {назва_змінної}.',
          ),
          style: const TextStyle(color: muted, fontSize: 12),
        ),
        const SizedBox(height: 12),
        if (slots.isEmpty)
          InfoNote(
            tr(
              'Add at least one variable (e.g. a list of topics, a number range, or an ID code).',
              'Додайте хоча б одну змінну (список значень, діапазон чисел або ID-код).',
            ),
          )
        else
          for (final entry in slots.entries)
            _guidedSlotCard(entry.key, entry.value as Json),
      ],
    );
  }

  Widget _guidedSlotCard(String name, Json slot) {
    final kind = slot.containsKey('choices')
        ? 'choices'
        : slot.containsKey('integer')
        ? 'integer'
        : slot.containsKey('identifier')
        ? 'identifier'
        : 'advanced';

    return Container(
      key: ValueKey('g-slot-$name-$kind-$_revision'),
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: ink,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: stroke),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                decoration: BoxDecoration(
                  color: mint.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  '{$name}',
                  style: const TextStyle(
                    fontFamily: 'monospace',
                    fontSize: 12,
                    color: mint,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: kind == 'advanced'
                    ? Text(
                        tr(
                          'Advanced slot · edit in Expert tabs',
                          'Розширений слот · редагуйте в Expert',
                        ),
                        style: const TextStyle(color: muted, fontSize: 12),
                      )
                    : DropdownButtonFormField<String>(
                        initialValue: kind,
                        isExpanded: true,
                        decoration: InputDecoration(
                          labelText: tr('Variable type', 'Тип змінної'),
                        ),
                        items: [
                          DropdownMenuItem(
                            value: 'choices',
                            child: Text(tr('List of values', 'Список значень')),
                          ),
                          DropdownMenuItem(
                            value: 'integer',
                            child: Text(
                              tr(
                                'Number range (min–max)',
                                'Діапазон чисел (min–max)',
                              ),
                            ),
                          ),
                          DropdownMenuItem(
                            value: 'identifier',
                            child: Text(
                              tr(
                                'ID code (prefix + length)',
                                'ID-код (префікс + довжина)',
                              ),
                            ),
                          ),
                        ],
                        onChanged: (v) {
                          if (v == null || v == kind) return;
                          _set(() {
                            for (final k in [
                              'choices',
                              'weights',
                              'integer',
                              'identifier',
                              'value',
                              'derive',
                            ]) {
                              slot.remove(k);
                            }
                            if (v == 'choices') {
                              slot['type'] = 'string';
                              slot['choices'] = ['option_a', 'option_b'];
                            } else if (v == 'integer') {
                              slot['type'] = 'integer';
                              slot['integer'] = {'min': 1, 'max': 100};
                            } else {
                              slot['type'] = 'string';
                              slot['identifier'] = {
                                'prefix': 'ID-',
                                'length': 6,
                              };
                            }
                          });
                        },
                      ),
              ),
              IconButton(
                tooltip: tr('Remove variable', 'Видалити змінну'),
                icon: const Icon(Icons.delete_outline, size: 18, color: muted),
                onPressed: () =>
                    _set(() => (_pack['slots'] as Json).remove(name)),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (kind == 'choices')
            TextFormField(
              initialValue: ((slot['choices'] as List?) ?? const [])
                  .map((e) => '$e')
                  .join('\n'),
              minLines: 2,
              maxLines: 6,
              decoration: InputDecoration(
                labelText: tr(
                  'Values (one per line)',
                  'Значення (по одному на рядок)',
                ),
                hintText: 'billing\nshipping\nreturns',
              ),
              onChanged: (v) {
                final items = v
                    .split('\n')
                    .map((s) => s.trim())
                    .where((s) => s.isNotEmpty)
                    .toSet()
                    .toList();
                if (items.isNotEmpty) {
                  slot['type'] = 'string';
                  slot['choices'] = items;
                }
              },
            )
          else if (kind == 'integer')
            Row(
              children: [
                Expanded(
                  child: TextFormField(
                    initialValue: '${(slot['integer'] as Json)['min'] ?? 1}',
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(labelText: tr('Min', 'Мін')),
                    onChanged: (v) {
                      final n = int.tryParse(v.trim());
                      if (n != null) (slot['integer'] as Json)['min'] = n;
                    },
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: TextFormField(
                    initialValue: '${(slot['integer'] as Json)['max'] ?? 100}',
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(labelText: tr('Max', 'Макс')),
                    onChanged: (v) {
                      final n = int.tryParse(v.trim());
                      if (n != null) (slot['integer'] as Json)['max'] = n;
                    },
                  ),
                ),
              ],
            )
          else if (kind == 'identifier')
            Row(
              children: [
                Expanded(
                  flex: 2,
                  child: TextFormField(
                    initialValue:
                        '${(slot['identifier'] as Json)['prefix'] ?? ''}',
                    decoration: InputDecoration(
                      labelText: tr('Prefix', 'Префікс'),
                      hintText: 'ORD-',
                    ),
                    onChanged: (v) =>
                        (slot['identifier'] as Json)['prefix'] = v,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: TextFormField(
                    initialValue:
                        '${(slot['identifier'] as Json)['length'] ?? 6}',
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(
                      labelText: tr('Length', 'Довжина'),
                    ),
                    onChanged: (v) {
                      final n = int.tryParse(v.trim());
                      if (n != null && n >= 1 && n <= 32) {
                        (slot['identifier'] as Json)['length'] = n;
                      }
                    },
                  ),
                ),
              ],
            ),
        ],
      ),
    );
  }

  // --- Step 3: Conversation Flows + Inline Live Sample Preview ---
  void _addGuidedFlow() {
    final paths = _pack['paths'] as List;
    final idx = paths.length + 1;
    final nonConst = _nonConstantSlots;
    final firstVar = nonConst.isNotEmpty ? nonConst.first : null;
    final reqText = firstVar != null
        ? '[Help me with | Check] {$firstVar}'
        : 'Hello, can you help?';
    final ansText = firstVar != null
        ? 'Here are the details for {$firstVar}.'
        : 'Certainly, I can help with that.';
    final reqFacts = <String, dynamic>{
      ?firstVar: {'slot': firstVar},
    };
    final visibleFacts = reqFacts.keys.toSet();
    final isDpo = (_pack['profile'] as Json?)?['kind'] == 'dpo';
    final terminalStep = <String, dynamic>{
      'id': 'finish',
      'target': {
        'final_answer': parseTemplateSyntax(
          ansText,
          knownSlots: _slotNames,
          knownFacts: visibleFacts,
          knownRules: _ruleNames,
          preferFacts: true,
        ),
      },
      if (isDpo) 'rejected': 'I cannot help with that request.',
      'terminal': true,
    };
    _set(() {
      paths.add({
        'id': 'flow_$idx',
        'family': 'flow_$idx',
        'bucket': 'general',
        'family_key': firstVar != null ? [firstVar] : <String>[],
        'request': parseTemplateSyntax(
          reqText,
          knownSlots: _slotNames,
          knownRules: _ruleNames,
        ),
        'request_facts': reqFacts,
        'memory': <String, dynamic>{},
        'initial': <String, dynamic>{},
        'steps': [terminalStep],
      });
    }, resetFlowCtrls: true);
  }

  Widget _guidedStep3() {
    final paths = _pack['paths'] as List;
    final slotNames = _slotNames.toList();
    final isDpo = (_pack['profile'] as Json?)?['kind'] == 'dpo';
    final tools = (_pack['tools'] as Json).keys.toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              tr(
                '3. Conversation Flows & Live Test',
                '3. Сценарії діалогу та тест',
              ),
              style: Theme.of(context).textTheme.titleMedium,
            ),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                FilledButton.tonalIcon(
                  key: const ValueKey('guided-add-flow'),
                  onPressed: _addGuidedFlow,
                  icon: const Icon(Icons.add, size: 17),
                  label: Text(tr('Add flow', 'Додати сценарій')),
                ),
                OutlinedButton.icon(
                  key: const ValueKey('guided-test-sample'),
                  onPressed:
                      !widget.connected || _testingSample || paths.isEmpty
                      ? null
                      : _testOneSample,
                  icon: _testingSample
                      ? const SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.play_arrow, size: 17),
                  label: Text(tr('Test 1 sample', 'Тест 1 запису')),
                ),
              ],
            ),
          ],
        ),
        const SizedBox(height: 8),
        Text(
          tr(
            'Write plain text with {variable} placeholders and [option 1 | option 2] phrasings. Click a variable chip to insert it.',
            'Пишіть звичайний текст із {змінними} та варіантами [варіант 1 | варіант 2]. Натисніть на чіп змінної, щоб вставити її.',
          ),
          style: const TextStyle(color: muted, fontSize: 12),
        ),
        if (slotNames.isNotEmpty) ...[
          const SizedBox(height: 10),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                tr('Insert:', 'Вставити:'),
                style: const TextStyle(color: muted, fontSize: 11),
              ),
              for (final s in slotNames)
                ActionChip(
                  visualDensity: VisualDensity.compact,
                  label: Text(
                    '{$s}',
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 11,
                      color: mint,
                    ),
                  ),
                  onPressed: () => _insertVariableChip(s),
                ),
            ],
          ),
        ],
        const SizedBox(height: 12),
        if (paths.isEmpty)
          InfoNote(
            tr(
              'No conversation flows yet. Click “Add flow” to author a request and assistant answer.',
              'Сценаріїв ще немає. Натисніть «Додати сценарій», щоб створити запит і відповідь.',
            ),
          )
        else
          for (int i = 0; i < paths.length; i++)
            _guidedFlowCard(i, paths[i] as Json, isDpo: isDpo, tools: tools),
        if (_sampleError != null) ...[
          const SizedBox(height: 10),
          InfoNote(_sampleError!, warning: true),
        ],
        if (_sampleRow != null) ...[
          const SizedBox(height: 12),
          _inlineSampleCard(_sampleRow!),
        ],
      ],
    );
  }

  Widget _guidedFlowCard(
    int index,
    Json path, {
    required bool isDpo,
    required List<String> tools,
  }) {
    final steps = path['steps'] as List;
    if (steps.isEmpty) {
      steps.add({
        'id': 'finish',
        'target': {'final_answer': ''},
        'terminal': true,
      });
    }
    final hasToolStep =
        steps.length >= 2 &&
        steps.first is Json &&
        (steps.first['target'] as Json?)?.containsKey('tool') == true;
    final toolStep = hasToolStep ? steps.first as Json : null;
    final terminalStep = steps.last as Json;
    final terminalTarget =
        (terminalStep['target'] as Json?) ??
        (terminalStep['target'] = {'final_answer': ''});
    final answerKey = terminalTarget.containsKey('clarification')
        ? 'clarification'
        : 'final_answer';

    final reqFormatted = formatTemplateSyntax(path['request']);
    final ansFormatted = formatTemplateSyntax(terminalTarget[answerKey]);
    final rejFormatted = terminalStep.containsKey('rejected')
        ? formatTemplateSyntax(terminalStep['rejected'])
        : '';
    final obsFormatted = toolStep != null
        ? formatTemplateSyntax(toolStep['observation'])
        : '';

    final reqCtrl = _flowCtrl('p${index}_req', reqFormatted ?? '');
    final obsCtrl = _flowCtrl('p${index}_obs', obsFormatted ?? '');
    final ansCtrl = _flowCtrl('p${index}_ans', ansFormatted ?? '');
    final rejCtrl = _flowCtrl('p${index}_rej', rejFormatted ?? '');

    Set<String> currentVisibleFacts() {
      final facts = <String>{
        ...((path['request_facts'] as Json?)?.keys ?? const <String>[]),
        ...((path['memory'] as Json?)?.keys ?? const <String>[]),
        if (toolStep != null)
          ...((toolStep['reveal'] as Json?)?.keys ?? const <String>[]),
      };
      return facts;
    }

    void syncRequest(String text) {
      path['request'] = parseTemplateSyntax(
        text,
        knownSlots: _slotNames,
        knownRules: _ruleNames,
      );
      _syncPathGrounding(path, text);
      // Re-sync tool args and answer so newly revealed request_facts bind cleanly.
      final visible = currentVisibleFacts();
      if (ansFormatted != null) {
        terminalTarget[answerKey] = parseTemplateSyntax(
          ansCtrl.text,
          knownSlots: _slotNames,
          knownFacts: visible,
          knownRules: _ruleNames,
          preferFacts: true,
        );
      }
      if (isDpo && rejCtrl.text.isNotEmpty) {
        terminalStep['rejected'] = parseTemplateSyntax(
          rejCtrl.text,
          knownSlots: _slotNames,
          knownFacts: visible,
          knownRules: _ruleNames,
          preferFacts: true,
        );
      }
    }

    void syncObservation(String text) {
      if (toolStep == null) return;
      final reqFacts =
          ((path['request_facts'] as Json?)?.keys ?? const <String>[]).toSet();
      toolStep['observation'] = parseTemplateSyntax(
        text,
        knownSlots: _slotNames,
        knownFacts: reqFacts,
        knownRules: _ruleNames,
      );
      final reveal =
          (toolStep['reveal'] as Json?) ??
          (toolStep['reveal'] = <String, dynamic>{});
      for (final v in extractTemplateVars(text)) {
        if (_slotNames.contains(v) && !reqFacts.contains(v)) {
          reveal[v] = {'slot': v};
        }
      }
    }

    void syncAnswer(String text) {
      final visible = currentVisibleFacts();
      terminalTarget[answerKey] = parseTemplateSyntax(
        text,
        knownSlots: _slotNames,
        knownFacts: visible,
        knownRules: _ruleNames,
        preferFacts: true,
      );
    }

    void syncRejected(String text) {
      if (text.trim().isEmpty) {
        terminalStep.remove('rejected');
      } else {
        final visible = currentVisibleFacts();
        terminalStep['rejected'] = parseTemplateSyntax(
          text,
          knownSlots: _slotNames,
          knownFacts: visible,
          knownRules: _ruleNames,
          preferFacts: true,
        );
      }
    }

    return Container(
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: ink,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: stroke),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(Icons.forum_outlined, size: 16, color: mint),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  '${path['id']} · ${path['bucket'] ?? 'general'}',
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    fontSize: 13,
                  ),
                ),
              ),
              if (widget.connected && widget.llmConfigured)
                TextButton.icon(
                  onPressed: _expanding
                      ? null
                      : () => _expandFieldPhrasings(reqCtrl, syncRequest),
                  icon: const Icon(
                    Icons.auto_awesome_outlined,
                    size: 15,
                    color: mint,
                  ),
                  label: Text(
                    _expanding
                        ? tr('Expanding…', 'Розширення…')
                        : tr('Expand phrasings', 'Варіанти фраз'),
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
              IconButton(
                tooltip: tr('Remove flow', 'Видалити сценарій'),
                icon: const Icon(Icons.delete_outline, size: 18, color: muted),
                onPressed: () => _set(
                  () => (_pack['paths'] as List).removeAt(index),
                  resetFlowCtrls: true,
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (reqFormatted == null)
            InfoNote(
              tr(
                'This request uses advanced AST rules. Switch to Expert tabs to edit it.',
                'Цей запит використовує складні AST-правила. Редагуйте у вкладках Expert.',
              ),
            )
          else
            TextField(
              key: ValueKey('flow-$index-request'),
              controller: reqCtrl,
              minLines: 2,
              maxLines: 4,
              decoration: InputDecoration(
                labelText: tr('User request', 'Запит користувача'),
                hintText: tr(
                  'e.g. [Check | Look up] status for {order_id}',
                  'напр. [Перевір | Підкажи] статус для {order_id}',
                ),
              ),
              onTap: () {
                _activeFlowFieldKey = 'p${index}_req';
                _activeFlowSync = syncRequest;
              },
              onChanged: (v) {
                _activeFlowFieldKey = 'p${index}_req';
                _activeFlowSync = syncRequest;
                syncRequest(v);
              },
            ),
          if (tools.isNotEmpty) ...[
            const SizedBox(height: 8),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              dense: true,
              title: Text(
                tr(
                  'Include tool call + observation',
                  'Додати виклик інструменту + відповідь',
                ),
                style: const TextStyle(fontSize: 13),
              ),
              value: hasToolStep,
              onChanged: (enabled) => _set(() {
                if (enabled && !hasToolStep) {
                  final firstTool = tools.first;
                  final toolDef = (_pack['tools'] as Json)[firstTool] as Json?;
                  final toolArgs =
                      ((toolDef?['input'] as Json?)?['properties'] as Json?)
                          ?.keys
                          .toList() ??
                      const <String>[];
                  final visible = currentVisibleFacts();
                  steps.insert(0, {
                    'id': 'call_$firstTool',
                    'target': {
                      'tool': firstTool,
                      'args': {
                        'object': {
                          for (final arg in toolArgs)
                            arg: visible.contains(arg)
                                ? {'fact': arg}
                                : _slotNames.contains(arg)
                                ? {'slot': arg}
                                : '',
                        },
                      },
                    },
                    'observation': 'OK',
                    'reveal': <String, dynamic>{},
                    'effects': <String, dynamic>{},
                    'terminal': false,
                  });
                } else if (!enabled && hasToolStep) {
                  steps.removeAt(0);
                }
              }, resetFlowCtrls: true),
            ),
            if (toolStep != null) ...[
              const SizedBox(height: 6),
              DropdownButtonFormField<String>(
                initialValue: tools.contains(toolStep['target']['tool'])
                    ? toolStep['target']['tool'] as String
                    : tools.first,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: tr('Tool to call', 'Інструмент для виклику'),
                ),
                items: [
                  for (final t in tools)
                    DropdownMenuItem(value: t, child: Text(t)),
                ],
                onChanged: (v) {
                  if (v == null) return;
                  final toolDef = (_pack['tools'] as Json)[v] as Json?;
                  final toolArgs =
                      ((toolDef?['input'] as Json?)?['properties'] as Json?)
                          ?.keys
                          .toList() ??
                      const <String>[];
                  final visible = currentVisibleFacts();
                  _set(() {
                    toolStep['target']['tool'] = v;
                    toolStep['target']['args'] = {
                      'object': {
                        for (final arg in toolArgs)
                          arg: visible.contains(arg)
                              ? {'fact': arg}
                              : _slotNames.contains(arg)
                              ? {'slot': arg}
                              : '',
                      },
                    };
                  });
                },
              ),
              const SizedBox(height: 8),
              TextField(
                key: ValueKey('flow-$index-obs'),
                controller: obsCtrl,
                minLines: 1,
                maxLines: 3,
                decoration: InputDecoration(
                  labelText: tr('Tool observation', 'Відповідь інструменту'),
                  hintText: tr(
                    'Result returned by the tool (can include {variable})',
                    'Результат інструменту (можна додати {змінну})',
                  ),
                ),
                onTap: () {
                  _activeFlowFieldKey = 'p${index}_obs';
                  _activeFlowSync = syncObservation;
                },
                onChanged: (v) {
                  _activeFlowFieldKey = 'p${index}_obs';
                  _activeFlowSync = syncObservation;
                  syncObservation(v);
                },
              ),
            ],
          ],
          const SizedBox(height: 10),
          if (ansFormatted == null)
            InfoNote(
              tr(
                'This answer uses advanced AST rules. Switch to Expert tabs to edit it.',
                'Ця відповідь використовує складні AST-правила. Редагуйте у вкладках Expert.',
              ),
            )
          else
            TextField(
              key: ValueKey('flow-$index-answer'),
              controller: ansCtrl,
              minLines: 2,
              maxLines: 5,
              decoration: InputDecoration(
                labelText: isDpo
                    ? tr(
                        'Chosen assistant answer',
                        'Обрана (chosen) відповідь асистента',
                      )
                    : tr('Assistant answer', 'Відповідь асистента'),
              ),
              onTap: () {
                _activeFlowFieldKey = 'p${index}_ans';
                _activeFlowSync = syncAnswer;
              },
              onChanged: (v) {
                _activeFlowFieldKey = 'p${index}_ans';
                _activeFlowSync = syncAnswer;
                syncAnswer(v);
              },
            ),
          if (isDpo) ...[
            const SizedBox(height: 10),
            TextField(
              key: ValueKey('flow-$index-rejected'),
              controller: rejCtrl,
              minLines: 2,
              maxLines: 4,
              decoration: InputDecoration(
                labelText: tr(
                  'DPO Rejected answer',
                  'Відхилена (rejected) відповідь для DPO',
                ),
                hintText: tr(
                  'Less helpful or ungrounded answer for preference contrast',
                  'Менш якісна відповідь для контрасту DPO',
                ),
              ),
              onTap: () {
                _activeFlowFieldKey = 'p${index}_rej';
                _activeFlowSync = syncRejected;
              },
              onChanged: (v) {
                _activeFlowFieldKey = 'p${index}_rej';
                _activeFlowSync = syncRejected;
                syncRejected(v);
              },
            ),
          ],
        ],
      ),
    );
  }

  Widget _inlineSampleCard(Json row) {
    final target = row['target'] as Json?;
    final answer =
        target?['final_answer'] ??
        target?['clarification'] ??
        row['chosen'] ??
        row['completion'] ??
        '';
    final rejected = row['rejected'];
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: mint.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: mint.withValues(alpha: 0.35)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Icon(Icons.check_circle_outline, size: 16, color: mint),
              const SizedBox(width: 6),
              Text(
                tr('Live sample preview', 'Живий приклад запису'),
                style: const TextStyle(
                  color: mint,
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (row['request'] is String)
            SelectableText(
              'User: ${row['request']}',
              style: const TextStyle(fontSize: 12),
            ),
          const SizedBox(height: 4),
          SelectableText(
            'Assistant: $answer',
            style: const TextStyle(fontSize: 12, color: mint),
          ),
          if (rejected != null && '$rejected'.isNotEmpty) ...[
            const SizedBox(height: 4),
            SelectableText(
              'Rejected: $rejected',
              style: const TextStyle(fontSize: 12, color: Colors.amber),
            ),
          ],
        ],
      ),
    );
  }

  // ---------------------------------------------------------------------------
  // Expert 5-Tab Builders (preserved with full power)
  // ---------------------------------------------------------------------------

  Future<void> _named(String key, Object value) async {
    final name = await editText(
      context,
      'Add ${key == 'slots'
          ? 'typed slot'
          : key == 'rules'
          ? 'grammar rule'
          : 'local contract'}',
      '',
      label: 'Identifier',
    );
    if (name == null || !mounted) return;
    if (!RegExp(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$').hasMatch(name) ||
        (_pack[key] as Json).containsKey(name)) {
      throw const FormatException('Choose a new valid identifier.');
    }
    _set(() => _pack[key][name] = value);
  }

  Widget _text(Json object, String key, String label, {int lines = 1}) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 14),
        child: TextFormField(
          key: ValueKey('$_revision-$key-$label'),
          initialValue: object[key] is String ? object[key] as String : '',
          minLines: lines,
          maxLines: lines + 3,
          decoration: InputDecoration(labelText: label),
          onChanged: (v) => object[key] = v,
          onFieldSubmitted: (_) => _set(() {}),
        ),
      );

  Future<void> _expression(Json object, String key, String title) async {
    final result = await showDialog<Object>(
      context: context,
      builder: (_) => ExpressionEditor(
        value: object[key] ?? (key == 'when' ? true : ''),
        slots: (_pack['slots'] as Json).keys.toList(),
        rules: (_pack['rules'] as Json).keys.toList(),
        facts: {
          for (final path in _pack['paths'] as List)
            ...((path['request_facts'] as Json?) ?? {}).keys,
          for (final path in _pack['paths'] as List)
            ...((path['memory'] as Json?) ?? {}).keys,
          for (final path in _pack['paths'] as List)
            for (final step in path['steps'] as List)
              ...((step['reveal'] as Json?) ?? {}).keys,
        }.toList(),
        states: {
          for (final path in _pack['paths'] as List)
            ...((path['initial'] as Json?) ?? {}).keys,
        }.toList(),
        label: title,
      ),
    );
    if (result != null && mounted) _set(() => object[key] = result);
  }

  Widget _expr(Json object, String key, String label) => Padding(
    padding: const EdgeInsets.only(bottom: 8),
    child: ListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(label, style: const TextStyle(fontSize: 13)),
      subtitle: Text(
        jsonEncode(object[key] ?? (key == 'when' ? true : '')),
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
        style: const TextStyle(
          color: muted,
          fontFamily: 'monospace',
          fontSize: 11,
        ),
      ),
      trailing: IconButton(
        tooltip: 'Edit $label',
        onPressed: () => _run(() => _expression(object, key, label)),
        icon: const Icon(Icons.edit_outlined, size: 18),
      ),
    ),
  );

  Future<void> _mapEdit(Json object, String key, String title) async {
    final result = await editJson(
      context,
      title,
      object[key] ?? <String, dynamic>{},
      help:
          'Safe JSON expressions only. No Python, shell or real tool calls. docs/procedural.md describes the contract.',
    );
    if (result == null || !mounted) return;
    if (result is! Json) throw const FormatException('Expected a JSON object.');
    _set(() => object[key] = result);
  }

  Widget _mapButton(Json object, String key, String label) =>
      OutlinedButton.icon(
        onPressed: () => _run(() => _mapEdit(object, key, label)),
        icon: const Icon(Icons.data_object, size: 17),
        label: Text(label),
      );

  Widget _contract() {
    final profile =
        _pack.putIfAbsent('profile', () => <String, dynamic>{}) as Json;
    final tools = _pack['tools'] as Json;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _text(_pack, 'name', 'Pack name'),
        _text(_pack, 'description', 'Description (optional)', lines: 2),
        DropdownButtonFormField<String>(
          initialValue: profile['kind'] as String? ?? 'messages',
          isExpanded: true,
          decoration: const InputDecoration(labelText: 'Training renderer'),
          items: const [
            DropdownMenuItem(
              value: 'messages',
              child: Text('Structured messages'),
            ),
            DropdownMenuItem(
              value: 'prompt_completion',
              child: Text('Prompt + completion'),
            ),
            DropdownMenuItem(
              value: 'qwen-react',
              child: Text('Qwen ReAct · ChatML / thinking off'),
            ),
            DropdownMenuItem(
              value: 'pretraining',
              child: Text('Pre-training · plain document stream'),
            ),
            DropdownMenuItem(
              value: 'alpaca',
              child: Text('Alpaca · instruction / input / output'),
            ),
            DropdownMenuItem(
              value: 'sharegpt',
              child: Text('ShareGPT · conversations'),
            ),
            DropdownMenuItem(
              value: 'dpo',
              child: Text('DPO · prompt / chosen / rejected'),
            ),
          ],
          onChanged: (v) => _set(() => profile['kind'] = v),
        ),
        const SizedBox(height: 12),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          dense: true,
          title: const Text('Escape ChatML delimiters (<|)'),
          value: profile['escape_chatml'] != false,
          onChanged: (v) => _set(() => profile['escape_chatml'] = v),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          dense: true,
          title: const Text('Escape HTML characters (\\u002B / \\u0026)'),
          value: profile['escape_html'] == true,
          onChanged: (v) => _set(() => profile['escape_html'] = v),
        ),
        const SizedBox(height: 12),
        _expr(profile, 'system', 'System text / Available tools'),
        _text(profile, 'assistant_prefix', 'Custom assistant prefix'),
        _text(profile, 'completion_suffix', 'Custom completion suffix'),
        _mapButton(profile, 'field_names', 'Output field names'),
        const SizedBox(height: 8),
        _mapButton(profile, 'split_names', 'Split filename / record names'),
        if (profile['kind'] != 'qwen-react') ...[
          const SizedBox(height: 8),
          _expr(profile, 'completion', 'Custom output expression (optional)'),
          TextButton(
            onPressed: () => _set(() => profile.remove('completion')),
            child: const Text('Use natural answer / tool-call output'),
          ),
        ],
        _issues('profile'),
        const SizedBox(height: 14),
        for (final entry in tools.entries)
          ListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(entry.key),
            subtitle: Text(
              '${(entry.value as Json)['grounded_args'] ?? []} grounded arguments',
            ),
            trailing: IconButton(
              tooltip: 'Edit contract',
              icon: const Icon(Icons.edit_outlined),
              onPressed: () => _run(() async {
                final result = await editJson(
                  context,
                  '${entry.key} · input / observation / grounded_args',
                  entry.value,
                );
                if (result is Json && mounted) {
                  _set(() => tools[entry.key] = result);
                }
              }),
            ),
          ),
        for (final entry in tools.entries) _issues('tools.${entry.key}'),
        OutlinedButton.icon(
          onPressed: () => _run(
            () => _named('tools', {
              'input': {
                'type': 'object',
                'properties': <String, dynamic>{},
                'additionalProperties': false,
              },
              'grounded_args': <String>[],
            }),
          ),
          icon: const Icon(Icons.add),
          label: const Text('Add local tool contract'),
        ),
        const SizedBox(height: 12),
        _mapButton(
          _pack,
          'provenance',
          'Contract source / revision / provenance',
        ),
      ],
    );
  }

  Widget _slots() {
    final slots = _pack['slots'] as Json;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        OutlinedButton(
          onPressed: () => _run(() async {
            final value = await editJson(
              context,
              'Semantic compatibility predicates',
              _pack['constraints'] ?? [],
            );
            if (value is List && mounted) {
              _set(() => _pack['constraints'] = value);
            }
          }),
          child: const Text('Semantic compatibility constraints'),
        ),
        for (final entry in slots.entries)
          ExpansionTile(
            key: ValueKey('slot-${entry.key}'),
            tilePadding: EdgeInsets.zero,
            title: Text(entry.key),
            subtitle: Text(
              '${(entry.value as Json)['type']} · ${((entry.value as Json).keys.toSet()..remove('type')).join(', ')}',
            ),
            children: [_slot(entry.key, entry.value as Json)],
          ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: () => _run(
            () => _named('slots', {
              'type': 'string',
              'identifier': {'length': 8},
            }),
          ),
          icon: const Icon(Icons.add),
          label: const Text('Add typed slot'),
        ),
      ],
    );
  }

  Widget _slot(String name, Json slot) {
    final producer = [
      'value',
      'integer',
      'identifier',
      'derive',
      'choices',
    ].firstWhere((key) => slot.containsKey(key), orElse: () => 'value');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _issues('slots.$name'),
        DropdownButtonFormField<String>(
          initialValue: slot['type'] as String? ?? 'string',
          isExpanded: true,
          decoration: const InputDecoration(labelText: 'Slot type'),
          items: [
            'string',
            'integer',
            'number',
            'boolean',
            'object',
            'array',
            'null',
          ].map((t) => DropdownMenuItem(value: t, child: Text(t))).toList(),
          onChanged: (v) => _set(() => slot['type'] = v),
        ),
        const SizedBox(height: 12),
        DropdownButtonFormField<String>(
          initialValue: producer,
          isExpanded: true,
          decoration: const InputDecoration(labelText: 'Semantic producer'),
          items: const [
            DropdownMenuItem(value: 'value', child: Text('Fixed value')),
            DropdownMenuItem(
              value: 'integer',
              child: Text('Finite integer range'),
            ),
            DropdownMenuItem(
              value: 'identifier',
              child: Text('Procedural identifier'),
            ),
            DropdownMenuItem(
              value: 'derive',
              child: Text('Derived from other slots'),
            ),
            DropdownMenuItem(
              value: 'choices',
              child: Text('Explicit user values'),
            ),
          ],
          onChanged: (v) => _set(() {
            for (final key in [
              'value',
              'integer',
              'identifier',
              'derive',
              'choices',
              'weights',
            ]) {
              slot.remove(key);
            }
            slot[v!] = switch (v) {
              'integer' => {'min': 1, 'max': 100},
              'identifier' => {'length': 8},
              'derive' => '',
              'choices' => <String>[],
              _ => '',
            };
            if (v == 'integer') slot['type'] = 'integer';
            if (v == 'identifier') slot['type'] = 'string';
          }),
        ),
        const SizedBox(height: 12),
        if (producer == 'identifier') ...[
          for (final key in ['prefix', 'suffix', 'alphabet'])
            _text(slot['identifier'] as Json, key, 'Identifier $key'),
          TextFormField(
            initialValue: '${slot['identifier']['length'] ?? 8}',
            decoration: const InputDecoration(
              labelText: 'Identifier characters',
            ),
            keyboardType: TextInputType.number,
            onChanged: (v) =>
                slot['identifier']['length'] = int.tryParse(v) ?? v,
          ),
        ] else if (producer == 'integer') ...[
          for (final key in ['min', 'max'])
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: TextFormField(
                initialValue: '${slot['integer'][key]}',
                decoration: InputDecoration(labelText: 'Range $key'),
                keyboardType: TextInputType.number,
                onChanged: (v) => slot['integer'][key] = int.tryParse(v) ?? v,
              ),
            ),
        ] else if (producer == 'derive')
          _expr(slot, 'derive', 'Derived semantic expression')
        else
          OutlinedButton.icon(
            onPressed: () => _run(() async {
              final result = await editJson(
                context,
                '$name · $producer',
                slot[producer],
              );
              if (result != null && mounted) {
                _set(() => slot[producer] = result);
              }
            }),
            icon: const Icon(Icons.edit_outlined),
            label: Text('Edit $producer'),
          ),
        const SizedBox(height: 12),
        if (producer == 'choices')
          OutlinedButton(
            onPressed: () => _run(() async {
              final value = await editJson(
                context,
                '$name · relative weights',
                slot['weights'] ?? [],
              );
              if (value is List && mounted) _set(() => slot['weights'] = value);
            }),
            child: const Text('Edit relative choice weights'),
          ),
      ],
    );
  }

  Widget _grammar() {
    final rules = _pack['rules'] as Json;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final name in rules.keys) ...[
          _expr(rules, name, 'Rule: $name'),
          _issues('rules.$name'),
        ],
        OutlinedButton.icon(
          onPressed: () => _run(() => _named('rules', {'concat': <dynamic>[]})),
          icon: const Icon(Icons.add),
          label: const Text('Add compositional rule'),
        ),
      ],
    );
  }

  Widget _paths() {
    final paths = _pack['paths'] as List;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (int i = 0; i < paths.length; i++)
          ExpansionTile(
            key: ValueKey('path-$i'),
            tilePadding: EdgeInsets.zero,
            title: Text('${paths[i]['id']}'),
            subtitle: Text(
              '${paths[i]['family']} · ${(paths[i]['steps'] as List?)?.length ?? 0} steps',
            ),
            children: [_path(paths[i] as Json)],
          ),
        OutlinedButton.icon(
          onPressed: () => _set(
            () => paths.add({
              'id': 'path_${paths.length + 1}',
              'family': 'task_family',
              'family_key': <String>[],
              'bucket': 'task',
              'request': '',
              'request_facts': <String, dynamic>{},
              'memory': <String, dynamic>{},
              'initial': <String, dynamic>{},
              'steps': [
                {
                  'id': 'finish',
                  'target': {'final_answer': ''},
                  'terminal': true,
                },
              ],
            }),
          ),
          icon: const Icon(Icons.add),
          label: const Text('Add bounded scenario path'),
        ),
      ],
    );
  }

  Widget _path(Json path) {
    final keys = List<String>.from(path['family_key'] as List? ?? []);
    final steps = path['steps'] as List;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final key in ['id', 'family', 'bucket'])
          _text(path, key, 'Path $key'),
        TextFormField(
          initialValue: '${path['weight'] ?? 1}',
          decoration: const InputDecoration(
            labelText: 'Family allocation weight',
          ),
          keyboardType: TextInputType.number,
          onChanged: (v) => path['weight'] = num.tryParse(v) ?? v,
        ),
        const SizedBox(height: 12),
        const Text(
          'Meaningful family keys (nonconstant input slots)',
          style: TextStyle(color: muted, fontSize: 12),
        ),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            for (final name in (_pack['slots'] as Json).keys)
              FilterChip(
                label: Text(name),
                selected: keys.contains(name),
                onSelected: (v) => _set(() {
                  if (v) {
                    keys.add(name);
                  } else {
                    keys.remove(name);
                  }
                  path['family_key'] = keys;
                }),
              ),
          ],
        ),
        const SizedBox(height: 10),
        _expr(path, 'request', 'User request realization'),
        _issues('paths[${(_pack['paths'] as List).indexOf(path)}]'),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            _mapButton(path, 'request_facts', 'Facts actually in request'),
            _mapButton(path, 'memory', 'Visible memory'),
            _mapButton(path, 'initial', 'Initial hidden state'),
          ],
        ),
        const SizedBox(height: 12),
        for (int index = 0; index < steps.length; index++) ...[
          _step(steps[index] as Json, index),
          if (index < steps.length - 1)
            TextButton.icon(
              onPressed: () => _set(() => steps.removeAt(index)),
              icon: const Icon(Icons.remove_circle_outline),
              label: const Text('Remove action + observation'),
            ),
        ],
        OutlinedButton.icon(
          onPressed: () => _set(() {
            steps.insert(steps.length - 1, {
              'id': 'action_${steps.length}',
              'target': {
                'tool': '',
                'args': {'object': <String, dynamic>{}},
              },
              'observation': {'object': <String, dynamic>{}},
              'reveal': <String, dynamic>{},
              'effects': <String, dynamic>{},
              'terminal': false,
            });
          }),
          icon: const Icon(Icons.add),
          label: const Text('Insert action + observation'),
        ),
        const SizedBox(height: 14),
        TextButton.icon(
          onPressed: () => _set(() => (_pack['paths'] as List).remove(path)),
          icon: const Icon(Icons.delete_outline),
          label: const Text('Remove path'),
        ),
      ],
    );
  }

  Widget _step(Json step, int index) {
    final target = step['target'] as Json;
    final outcome = target.containsKey('tool')
        ? 'tool'
        : target.containsKey('clarification')
        ? 'clarification'
        : 'final_answer';
    return Container(
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: ink,
        border: Border.all(color: stroke),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'Step ${index + 1} · ${step['terminal'] == true ? 'terminal' : 'action'}',
            style: const TextStyle(color: mint),
          ),
          const SizedBox(height: 10),
          _text(step, 'id', 'Step identifier'),
          _expr(step, 'when', 'Transition precondition (default true)'),
          if (step['terminal'] == true)
            DropdownButtonFormField<String>(
              initialValue: outcome,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Terminal outcome'),
              items: const [
                DropdownMenuItem(
                  value: 'final_answer',
                  child: Text('Final answer'),
                ),
                DropdownMenuItem(
                  value: 'clarification',
                  child: Text('Clarification'),
                ),
              ],
              onChanged: (v) => _set(() => step['target'] = {v!: ''}),
            ),
          if (outcome == 'tool') ...[
            DropdownButtonFormField<String>(
              initialValue: (_pack['tools'] as Json).containsKey(target['tool'])
                  ? target['tool'] as String
                  : null,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Local tool'),
              items: (_pack['tools'] as Json).keys
                  .map(
                    (name) => DropdownMenuItem(value: name, child: Text(name)),
                  )
                  .toList(),
              onChanged: (v) => _set(() => target['tool'] = v),
            ),
            _expr(target, 'args', 'Arguments from visible facts'),
            _expr(step, 'observation', 'Actual simulated observation'),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _mapButton(step, 'reveal', 'Facts revealed by observation'),
                _mapButton(step, 'effects', 'State effects'),
                _mapButton(step, 'selection', 'List selection criteria'),
              ],
            ),
          ] else
            _expr(target, outcome, 'Grounded $outcome'),
          if (step['terminal'] == true &&
              (_pack['profile'] as Json?)?['kind'] == 'dpo')
            _expr(step, 'rejected', 'DPO rejected answer'),
          _expr(
            step,
            'thought',
            'Short output thought (optional, ≤512 characters)',
          ),
          OutlinedButton(
            onPressed: () => _run(() async {
              final value = await editJson(
                context,
                'Result / state invariants',
                step['assertions'] ?? [],
              );
              if (value is List && mounted) {
                _set(() => step['assertions'] = value);
              }
            }),
            child: const Text('Result / state invariants'),
          ),
        ],
      ),
    );
  }

  Widget _quality() {
    final quality = _pack['quality'] as Json;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final entry in {
          'strict': 'Block successful publication on audit failures',
          'unique_payloads': 'Require unique payloads',
          'require_tokenizer': 'Require exact local-tokenizer verification',
        }.entries)
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(entry.value),
            value:
                quality[entry.key] == true ||
                entry.key == 'strict' && !quality.containsKey('strict'),
            onChanged: (v) => _set(() => quality[entry.key] = v),
          ),
        const SizedBox(height: 12),
        for (final entry in {
          'max_chars': ('Maximum text characters', 32000),
          'memory_max_chars': ('Memory character limit', 2000),
          'context_tokens': ('Context token budget', 4096),
          'memory_tokens': ('Memory token budget', 64),
        }.entries)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: TextFormField(
              initialValue: '${quality[entry.key] ?? entry.value.$2}',
              decoration: InputDecoration(labelText: entry.value.$1),
              keyboardType: TextInputType.number,
              onChanged: (v) => quality[entry.key] = int.tryParse(v) ?? v,
            ),
          ),
        TextFormField(
          initialValue: (quality['payload_args'] as List? ?? []).join(', '),
          decoration: const InputDecoration(
            labelText: 'Payload argument names (comma separated)',
          ),
          onChanged: (v) => quality['payload_args'] = v
              .split(',')
              .map((v) => v.trim())
              .where((v) => v.isNotEmpty)
              .toList(),
        ),
        const SizedBox(height: 12),
        _mapButton(quality, 'ranges', 'Required coverage ranges'),
        const SizedBox(height: 12),
        TextFormField(
          initialValue: (quality['identity_args'] as List? ?? []).join(', '),
          decoration: const InputDecoration(
            labelText: 'Identity argument names (nonliteral audit)',
          ),
          onChanged: (v) => quality['identity_args'] = v
              .split(',')
              .map((s) => s.trim())
              .where((s) => s.isNotEmpty)
              .toList(),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Require every observed list position'),
          value: quality['list_positions'] == 'all',
          onChanged: (v) =>
              _set(() => quality['list_positions'] = v ? 'all' : 'report'),
        ),
        _issues('quality'),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final screen = MediaQuery.sizeOf(context);
    return Dialog(
      insetPadding: EdgeInsets.symmetric(
        horizontal: screen.width < 600 ? 12 : 28,
        vertical: 16,
      ),
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxWidth: math.min(980, screen.width - 24),
          maxHeight: screen.height * 0.92,
        ),
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(18, 14, 12, 10),
              child: Row(
                children: [
                  const Icon(Icons.account_tree_outlined, color: mint),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      tr(
                        'LoRA Rule Pack Builder',
                        'Конструктор LoRA-сценаріїв',
                      ),
                      style: Theme.of(context).textTheme.titleLarge,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  IconButton(
                    tooltip: tr('Undo pack edit', 'Скасувати'),
                    onPressed:
                        _undo.isEmpty || _view == _RulePackView.expertJson
                        ? null
                        : () => _history(false),
                    icon: const Icon(Icons.undo, size: 19),
                  ),
                  IconButton(
                    tooltip: tr('Redo pack edit', 'Повторити'),
                    onPressed:
                        _redo.isEmpty || _view == _RulePackView.expertJson
                        ? null
                        : () => _history(true),
                    icon: const Icon(Icons.redo, size: 19),
                  ),
                  IconButton(
                    tooltip: tr('Close', 'Закрити'),
                    onPressed: _checking ? null : () => Navigator.pop(context),
                    icon: const Icon(Icons.close, size: 20),
                  ),
                ],
              ),
            ),
            const Divider(height: 1),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 10),
              child: Wrap(
                spacing: 8,
                runSpacing: 8,
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  if (_view == _RulePackView.guided)
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: [
                        for (final (i, label) in [
                          (0, tr('1. Format & Tools', '1. Формат')),
                          (1, tr('2. Variables', '2. Змінні')),
                          (2, tr('3. Flows & Test', '3. Сценарії')),
                        ])
                          ChoiceChip(
                            label: Text(label),
                            selected: _guidedStep == i,
                            onSelected: (_) => setState(() => _guidedStep = i),
                          ),
                      ],
                    )
                  else if (_view == _RulePackView.expertTabs)
                    Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      children: [
                        for (int index = 0; index < tabs.length; index++)
                          ChoiceChip(
                            label: Text(tabs[index]),
                            selected: _tab == index,
                            onSelected: (_) => setState(() => _tab = index),
                          ),
                      ],
                    )
                  else
                    const SizedBox.shrink(),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      ChoiceChip(
                        label: Text(tr('Guided', 'Майстер')),
                        selected: _view == _RulePackView.guided,
                        onSelected: (_) => _switchView(_RulePackView.guided),
                      ),
                      ChoiceChip(
                        label: Text(tr('Expert 5-tab', 'Експерт')),
                        selected: _view == _RulePackView.expertTabs,
                        onSelected: (_) =>
                            _switchView(_RulePackView.expertTabs),
                      ),
                      ChoiceChip(
                        label: const Text('Expert JSON'),
                        selected: _view == _RulePackView.expertJson,
                        onSelected: (_) =>
                            _switchView(_RulePackView.expertJson),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const Divider(height: 1),
            Expanded(
              child: _view == _RulePackView.expertJson
                  ? Padding(
                      padding: const EdgeInsets.all(18),
                      child: TextField(
                        controller: _json,
                        expands: true,
                        minLines: null,
                        maxLines: null,
                        style: const TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 12,
                        ),
                        decoration: const InputDecoration(
                          labelText: 'Versioned rule pack · JSON',
                        ),
                      ),
                    )
                  : SingleChildScrollView(
                      padding: const EdgeInsets.all(20),
                      child: _view == _RulePackView.guided
                          ? switch (_guidedStep) {
                              0 => _guidedStep1(),
                              1 => _guidedStep2(),
                              _ => _guidedStep3(),
                            }
                          : switch (_tab) {
                              0 => _contract(),
                              1 => _slots(),
                              2 => _grammar(),
                              3 => _paths(),
                              _ => _quality(),
                            },
                    ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 18,
                  vertical: 6,
                ),
                child: InfoNote(_error!, warning: true),
              ),
            const Divider(height: 1),
            Padding(
              padding: const EdgeInsets.all(14),
              child: Wrap(
                spacing: 10,
                runSpacing: 8,
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  if (_view == _RulePackView.guided)
                    Wrap(
                      spacing: 8,
                      children: [
                        if (_guidedStep > 0)
                          OutlinedButton(
                            onPressed: () => setState(() => _guidedStep--),
                            child: Text(tr('Back', 'Назад')),
                          ),
                        if (_guidedStep < 2)
                          FilledButton.tonal(
                            onPressed: () => setState(() => _guidedStep++),
                            child: Text(tr('Next step', 'Далі')),
                          ),
                      ],
                    )
                  else
                    const SizedBox.shrink(),
                  Wrap(
                    spacing: 10,
                    runSpacing: 8,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      TextButton(
                        onPressed: _checking
                            ? null
                            : () => Navigator.pop(context),
                        child: Text(tr('Cancel', 'Скасувати')),
                      ),
                      FilledButton(
                        onPressed: _checking ? null : () => _run(_save),
                        child: Text(
                          _checking
                              ? tr('Validating…', 'Перевірка…')
                              : widget.connected
                              ? tr(
                                  'Validate & apply',
                                  'Перевірити і застосувати',
                                )
                              : tr('Apply draft', 'Застосувати чернетку'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Guided building blocks plus lossless expert editing for advanced expression nodes.
class ExpressionEditor extends StatefulWidget {
  const ExpressionEditor({
    super.key,
    required this.value,
    required this.slots,
    required this.rules,
    this.facts = const [],
    this.states = const [],
    this.label = 'Compose text / semantic expression',
  });
  final Object? value;
  final List<String> slots, rules, facts, states;
  final String label;
  @override
  State<ExpressionEditor> createState() => _ExpressionEditorState();
}

class _ExpressionEditorState extends State<ExpressionEditor> {
  late Object? _value = jsonDecode(jsonEncode(widget.value));
  late final _json = TextEditingController(text: prettyJson.convert(_value));
  bool _expert = false;
  int _choiceRev = 0;
  String? _error;

  @override
  void dispose() {
    _json.dispose();
    super.dispose();
  }

  List<dynamic>? get _parts =>
      _value is Json ? (_value as Json)['concat'] as List? : null;

  void _add(Object value) => setState(() {
    if (_parts == null) {
      _value = {
        'concat': [_value ?? ''],
      };
    }
    _parts!.add(value);
  });

  Widget _part(Object? value, ValueChanged<Object?> onChanged) {
    if (value is String) {
      return TextFormField(
        initialValue: value,
        decoration: const InputDecoration(
          labelText: 'Literal text (spaces are significant)',
        ),
        minLines: 1,
        maxLines: 4,
        onChanged: onChanged,
      );
    }
    if (value is Json &&
        ['slot', 'ref', 'fact', 'state'].any(value.containsKey)) {
      final key = [
        'slot',
        'ref',
        'fact',
        'state',
      ].firstWhere(value.containsKey);
      final options = switch (key) {
        'slot' => widget.slots,
        'ref' => widget.rules,
        'fact' => widget.facts,
        _ => widget.states,
      };
      return DropdownButtonFormField<String>(
        initialValue: options.contains(value[key])
            ? value[key] as String
            : null,
        isExpanded: true,
        decoration: InputDecoration(
          labelText: switch (key) {
            'slot' => 'Semantic slot',
            'ref' => 'Grammar rule reference',
            'fact' => 'Visible fact',
            _ => 'Simulation state',
          },
        ),
        items: options
            .map((v) => DropdownMenuItem(value: v, child: Text(v)))
            .toList(),
        onChanged: (v) => onChanged({key: v}),
      );
    }
    if (value is Json && value['choose'] is List) {
      final choices = value['choose'] as List;
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'Weighted alternatives',
            style: TextStyle(color: mint, fontSize: 12),
          ),
          const SizedBox(height: 8),
          for (int i = 0; i < choices.length; i++)
            Padding(
              key: ValueKey('choice-$_choiceRev-$i'),
              padding: const EdgeInsets.only(bottom: 8),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: _part(choices[i], (v) {
                      choices[i] = v;
                      onChanged(value);
                    }),
                  ),
                  IconButton(
                    tooltip: 'Remove alternative',
                    onPressed: () => setState(() {
                      choices.removeAt(i);
                      value.remove('weights');
                      _choiceRev++;
                      onChanged(value);
                    }),
                    icon: const Icon(Icons.remove_circle_outline),
                  ),
                ],
              ),
            ),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              TextButton(
                onPressed: () => setState(() {
                  choices.add('');
                  value.remove('weights');
                  _choiceRev++;
                  onChanged(value);
                }),
                child: const Text('Add alternative'),
              ),
              TextButton(
                onPressed: () async {
                  final weights = await editJson(
                    context,
                    'Relative alternative weights',
                    value['weights'] ?? List.filled(choices.length, 1),
                  );
                  if (weights is List && mounted) {
                    setState(() {
                      value['weights'] = weights;
                      onChanged(value);
                    });
                  }
                },
                child: const Text('Edit weights'),
              ),
            ],
          ),
          TextFormField(
            initialValue: value['bind'] as String? ?? '',
            decoration: const InputDecoration(
              labelText: 'Shared decision name (optional)',
            ),
            onChanged: (v) {
              if (v.isEmpty) {
                value.remove('bind');
              } else {
                value['bind'] = v;
              }
              onChanged(value);
            },
          ),
        ],
      );
    }
    if (value is Json && value.containsKey('optional')) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextFormField(
            initialValue: '${value['probability'] ?? 0.5}',
            decoration: const InputDecoration(
              labelText: 'Optional probability (0–1)',
            ),
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            onChanged: (v) {
              value['probability'] = num.tryParse(v) ?? v;
              onChanged(value);
            },
          ),
          const SizedBox(height: 8),
          _part(value['optional'], (v) {
            value['optional'] = v;
            onChanged(value);
          }),
        ],
      );
    }
    return ListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(
        jsonEncode(value),
        maxLines: 3,
        overflow: TextOverflow.ellipsis,
        style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
      ),
      trailing: IconButton(
        tooltip: 'Edit expression node',
        icon: const Icon(Icons.code),
        onPressed: () async {
          final result = await editJson(context, 'Expression node', value);
          if (result != null) onChanged(result);
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.label),
    content: SizedBox(
      width: 680,
      height: MediaQuery.sizeOf(context).height * 0.6,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Expert expression JSON'),
            value: _expert,
            onChanged: (v) {
              try {
                if (v) {
                  _json.text = prettyJson.convert(_value);
                } else {
                  _value = jsonDecode(_json.text);
                }
                setState(() => _expert = v);
              } catch (e) {
                setState(() => _error = '$e');
              }
            },
          ),
          Expanded(
            child: _expert
                ? TextField(
                    controller: _json,
                    expands: true,
                    minLines: null,
                    maxLines: null,
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 12,
                    ),
                  )
                : SingleChildScrollView(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (_parts == null)
                          _part(_value, (v) => _value = v)
                        else
                          for (int i = 0; i < _parts!.length; i++)
                            Padding(
                              padding: const EdgeInsets.only(bottom: 16),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Expanded(
                                    child: _part(
                                      _parts![i],
                                      (v) => _parts![i] = v,
                                    ),
                                  ),
                                  IconButton(
                                    tooltip: 'Remove part',
                                    onPressed: () =>
                                        setState(() => _parts!.removeAt(i)),
                                    icon: const Icon(
                                      Icons.remove_circle_outline,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            OutlinedButton(
                              onPressed: () => _add(''),
                              child: const Text('+ literal'),
                            ),
                            OutlinedButton(
                              onPressed: widget.slots.isEmpty
                                  ? null
                                  : () => _add({'slot': widget.slots.first}),
                              child: const Text('+ slot'),
                            ),
                            OutlinedButton(
                              onPressed: widget.rules.isEmpty
                                  ? null
                                  : () => _add({'ref': widget.rules.first}),
                              child: const Text('+ rule'),
                            ),
                            OutlinedButton(
                              onPressed: widget.facts.isEmpty
                                  ? null
                                  : () => _add({'fact': widget.facts.first}),
                              child: const Text('+ visible fact'),
                            ),
                            OutlinedButton(
                              onPressed: widget.states.isEmpty
                                  ? null
                                  : () => _add({'state': widget.states.first}),
                              child: const Text('+ state'),
                            ),
                            OutlinedButton(
                              onPressed: () => _add({
                                'choose': ['', ''],
                              }),
                              child: const Text('+ alternatives'),
                            ),
                            OutlinedButton(
                              onPressed: () =>
                                  _add({'optional': '', 'probability': 0.5}),
                              child: const Text('+ optional'),
                            ),
                          ],
                        ),
                      ],
                    ),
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
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: () {
          try {
            final value = _expert ? jsonDecode(_json.text) : _value;
            if (value == null) {
              throw const FormatException(
                'Use explicit {"literal": null} for null nodes.',
              );
            }
            Navigator.pop(context, value);
          } catch (e) {
            setState(() => _error = '$e');
          }
        },
        child: const Text('Apply expression'),
      ),
    ],
  );
}

class ScenarioPreview extends StatelessWidget {
  const ScenarioPreview({
    super.key,
    required this.name,
    required this.rows,
    this.fieldNames = const {},
  });
  final String name;
  final List<Json> rows;
  final Json fieldNames;

  Widget _bubble(
    String role,
    String text, {
    Color accent = mint,
    IconData icon = Icons.chat_bubble_outline,
  }) => Container(
    margin: const EdgeInsets.only(bottom: 8),
    padding: const EdgeInsets.all(10),
    decoration: BoxDecoration(
      color: ink,
      borderRadius: BorderRadius.circular(10),
      border: Border.all(color: accent.withValues(alpha: 0.35)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Icon(icon, size: 14, color: accent),
            const SizedBox(width: 6),
            Text(
              role.toUpperCase(),
              style: TextStyle(
                color: accent,
                fontSize: 10,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.1,
              ),
            ),
          ],
        ),
        const SizedBox(height: 5),
        SelectableText(
          text,
          style: const TextStyle(fontSize: 12, height: 1.45),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(
        '$name · complete scenario preview',
        style: Theme.of(context).textTheme.titleMedium,
      ),
      const SizedBox(height: 10),
      for (final row in rows)
        ExpansionTile(
          tilePadding: EdgeInsets.zero,
          title: Text(
            '${row['bucket'] ?? 'sample'} · ${row['outcome'] ?? ''}${row['provenance'] is Map && (row['provenance'] as Map)['step'] is int ? ' · step ${(row['provenance']['step'] as int) + 1}/${row['provenance']['steps']}' : ''}',
            style: const TextStyle(fontSize: 13),
          ),
          subtitle: Text(
            '${row['family_id'] ?? ''} · ${row['split'] ?? ''}',
            style: const TextStyle(color: muted, fontSize: 11),
          ),
          children: [
            if (row['request'] is String &&
                (row['request'] as String).isNotEmpty)
              _bubble(
                'User request',
                row['request'] as String,
                accent: Colors.lightBlueAccent,
                icon: Icons.person_outline,
              ),
            for (final h in row['history'] as List? ?? const [])
              if (h is Json) ...[
                if (h['thought'] is String &&
                    (h['thought'] as String).isNotEmpty)
                  _bubble(
                    'Thought',
                    h['thought'] as String,
                    accent: Colors.amberAccent,
                    icon: Icons.psychology_outlined,
                  ),
                if (h['tool'] != null)
                  _bubble(
                    'Tool call · ${h['tool']}',
                    prettyJson.convert(h['arguments'] ?? {}),
                    accent: mint,
                    icon: Icons.build_outlined,
                  ),
                if (h['observation'] != null)
                  _bubble(
                    'Observation',
                    h['observation'] is String
                        ? h['observation'] as String
                        : prettyJson.convert(h['observation']),
                    accent: muted,
                    icon: Icons.terminal,
                  ),
              ],
            if (row['target'] is Json) ...[
              if ((row['target'] as Json)['thought'] is String &&
                  ((row['target'] as Json)['thought'] as String).isNotEmpty)
                _bubble(
                  'Target thought',
                  (row['target'] as Json)['thought'] as String,
                  accent: Colors.amberAccent,
                  icon: Icons.psychology_outlined,
                ),
              if ((row['target'] as Json)['tool'] != null)
                _bubble(
                  'Target tool · ${(row['target'] as Json)['tool']}',
                  prettyJson.convert(
                    (row['target'] as Json)['arguments'] ?? {},
                  ),
                  accent: mint,
                  icon: Icons.build_outlined,
                ),
              if ((row['target'] as Json)['final_answer'] is String)
                _bubble(
                  'Final answer',
                  (row['target'] as Json)['final_answer'] as String,
                  accent: mint,
                  icon: Icons.check_circle_outline,
                ),
            ],
            if (row['rejected'] is String &&
                (row['rejected'] as String).isNotEmpty)
              _bubble(
                'Rejected (DPO)',
                row['rejected'] as String,
                accent: Colors.amber,
                icon: Icons.thumb_down_outlined,
              ),
          ],
        ),
    ],
  );
}

class QualityView extends StatelessWidget {
  const QualityView({super.key, required this.report});
  final Json report;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(
        'Quality · ${report['status'] ?? 'not_checked'}',
        style: Theme.of(context).textTheme.titleMedium,
      ),
      const SizedBox(height: 10),
      for (final entry in (report['checks'] as Json? ?? {}).entries)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: Icon(
            entry.value['status'] == 'passed'
                ? Icons.check_circle_outline
                : entry.value['status'] == 'failed'
                ? Icons.error_outline
                : Icons.info_outline,
            color: entry.value['status'] == 'passed' ? mint : muted,
          ),
          title: Text(
            '${entry.key} · ${entry.value['status']}',
            style: const TextStyle(fontSize: 13),
          ),
          subtitle: Text(
            '${entry.value['reason'] ?? entry.value['method'] ?? ''}',
            style: const TextStyle(color: muted, fontSize: 12),
          ),
        ),
      if (report['metrics'] is Json)
        SelectableText(
          prettyJson.convert(report['metrics']),
          style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
        ),
      for (final error in report['errors'] as List? ?? [])
        InfoNote(
          '${error['file']}:${error['line']} · ${error['reason']}',
          warning: true,
        ),
    ],
  );
}
