import 'dart:convert';

import 'package:file_selector/file_selector.dart';
import 'package:flutter/material.dart';

import 'api.dart';
import 'design.dart';
import 'editors.dart';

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

class ProceduralPanel extends StatefulWidget {
  const ProceduralPanel({
    super.key,
    required this.config,
    required this.api,
    required this.onChanged,
    required this.connected,
    this.preview = const {},
    this.qualityNotes = const [],
  });
  final Json config, preview;
  final ZeroApi api;
  final ValueChanged<Json> onChanged;
  final bool connected;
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
      'Create your rule pack',
      'rules',
      label: 'Pack identifier',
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
      ),
    );
    if (result != null && mounted) {
      _change((config) => config['rule_packs'][name] = result);
    }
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
    final tables = (widget.config['tables'] as List).where(
      (t) => t['scenario'] is Json,
    );
    return SectionCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Eyebrow('02 / Text & training scenarios'),
          const SizedBox(height: 10),
          const Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              Chip(label: Text('Contract →')),
              Chip(label: Text('Entities & facts →')),
              Chip(label: Text('Grammar →')),
              Chip(label: Text('Paths →')),
              Chip(label: Text('Coverage → preview & audit')),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            'Meaning first. Text follows.',
            style: Theme.of(context).textTheme.titleLarge,
          ),
          const SizedBox(height: 8),
          const Text(
            'Author semantics, grammar and complete paths. One plan keeps requests, facts and targets coherent — offline, without a model or built-in dictionaries.',
            style: TextStyle(color: muted, height: 1.5),
          ),
          const SizedBox(height: 16),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              FilledButton.tonalIcon(
                onPressed: () => _action(_create),
                icon: const Icon(Icons.add),
                label: const Text('Create rule pack'),
              ),
              OutlinedButton.icon(
                onPressed: () => _action(_import),
                icon: const Icon(Icons.file_open_outlined),
                label: const Text('Import rule pack'),
              ),
              for (final key in _packs.keys)
                ChoiceChip(
                  label: Text(key),
                  selected: key == name,
                  onSelected: (_) => setState(() => _selected = key),
                ),
            ],
          ),
          if (pack != null && name != null) ...[
            const SizedBox(height: 18),
            Wrap(
              spacing: 16,
              runSpacing: 8,
              children: [
                Text(
                  '${(pack['slots'] as Map?)?.length ?? 0} typed slots',
                  style: const TextStyle(color: muted),
                ),
                Text(
                  '${(pack['rules'] as Map?)?.length ?? 0} grammar rules',
                  style: const TextStyle(color: muted),
                ),
                Text(
                  '${(pack['paths'] as List?)?.length ?? 0} complete paths',
                  style: const TextStyle(color: muted),
                ),
                Text(
                  '${(pack['tools'] as Map?)?.length ?? 0} local contracts',
                  style: const TextStyle(color: muted),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                OutlinedButton.icon(
                  onPressed: () => _action(() => _edit(name, pack)),
                  icon: const Icon(Icons.account_tree_outlined),
                  label: const Text('Edit grammar & scenarios'),
                ),
                OutlinedButton.icon(
                  onPressed: !widget.connected || _checking
                      ? null
                      : () => _action(() => _validate(name)),
                  icon: const Icon(Icons.fact_check_outlined),
                  label: Text(_checking ? 'Checking…' : 'Validate pack'),
                ),
                OutlinedButton.icon(
                  onPressed: () => _action(() async {
                    await widget.api.saveRulePack(pack);
                  }),
                  icon: const Icon(Icons.save_outlined),
                  label: const Text('Export rule pack'),
                ),
                FilledButton.tonalIcon(
                  onPressed: (pack['paths'] as List? ?? []).isEmpty
                      ? null
                      : () => _enable(name),
                  icon: const Icon(Icons.playlist_add),
                  label: const Text('Use for training records'),
                ),
              ],
            ),
          ],
          if (_validated.isNotEmpty) ...[
            const SizedBox(height: 14),
            InfoNote(
              'Pack structure checked · ${_validated['rules']} rules, ${_validated['paths']} paths. Generation and actual-file audit still required.',
            ),
          ],
          for (final raw in tables) ...[
            const SizedBox(height: 20),
            _coverage(raw as Json),
          ],
          if (_error != null) ...[
            const SizedBox(height: 14),
            InfoNote(_error!, warning: true),
          ],
          for (final note in widget.qualityNotes)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: InfoNote('$note'),
            ),
          const SizedBox(height: 14),
          const InfoNote(
            'No model means language and domain rules must be supplied explicitly. Exact token budgets need your local tokenizer. Quality is audited after writing JSONL, not assumed from the format.',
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
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          '${table['name']} · family-disjoint coverage',
          style: Theme.of(context).textTheme.titleMedium,
        ),
        const SizedBox(height: 10),
        OutlinedButton(
          onPressed: () => _action(() async {
            final value = await editJson(
              context,
              'Exact family counts by group',
              settings['family_counts'] ?? {},
              help:
                  'One count per group; their sum must equal semantic families. Weights are used only when this is absent.',
            );
            if (value is Json && mounted) update('family_counts', value);
          }),
          child: const Text('Exact family quotas'),
        ),
        TextButton(
          onPressed: () => _change((config) {
            final target =
                (config['tables'] as List).firstWhere(
                      (t) => t['name'] == table['name'],
                    )
                    as Json;
            (target['scenario'] as Json).remove('family_counts');
            target.remove('rows_count');
            target.remove('fields');
          }),
          child: const Text('Use family weights instead'),
        ),
        const SizedBox(height: 8),
        Wrap(
          spacing: 12,
          runSpacing: 12,
          children: [
            for (final entry in {
              'families': 'Semantic families',
              'variants': 'Surface variants',
              'train_multiple': 'Train row multiple',
            }.entries)
              SizedBox(
                width: 190,
                child: TextFormField(
                  key: ValueKey('${table['name']}-${entry.key}'),
                  initialValue:
                      '${settings[entry.key] ?? (entry.key == 'families' ? 100 : 1)}',
                  decoration: InputDecoration(labelText: entry.value),
                  keyboardType: TextInputType.number,
                  onChanged: (v) {
                    settings[entry.key] = int.tryParse(v) ?? v;
                    table.remove('rows_count');
                    table.remove('fields');
                  },
                ),
              ),
          ],
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            OutlinedButton(
              onPressed: () => _change(
                (config) => config['splits'] = {
                  'train': 0.8,
                  'validation': 0.1,
                  'test': 0.1,
                },
              ),
              child: const Text('Family split 80 / 10 / 10'),
            ),
            TextButton(
              onPressed: () => _change((config) => config.remove('splits')),
              child: const Text('No splits'),
            ),
            TextButton(
              onPressed: () => _change(
                (config) => (config['tables'] as List).removeWhere(
                  (t) => t['name'] == table['name'],
                ),
              ),
              child: const Text('Remove scenario table'),
            ),
          ],
        ),
        if (summary != null)
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: InfoNote(
              'Planned ${summary['rows']} records across ${summary['families']} families. Rows by split: ${summary['split_rows']}. Weights allocate whole families; path lengths affect row ratios.',
            ),
          ),
      ],
    );
  }
}

class RulePackEditor extends StatefulWidget {
  const RulePackEditor({
    super.key,
    required this.pack,
    required this.api,
    required this.connected,
  });
  final Json pack;
  final ZeroApi api;
  final bool connected;

  @override
  State<RulePackEditor> createState() => _RulePackEditorState();
}

class _RulePackEditorState extends State<RulePackEditor> {
  late Json _pack = cloneJson(widget.pack);
  int _tab = 0, _revision = 0;
  final List<String> _undo = [], _redo = [];
  late String _checkpoint = jsonEncode(_pack);
  bool _expert = false, _checking = false;
  String? _error;
  late final _json = TextEditingController(text: prettyJson.convert(_pack));
  static const tabs = ['Contract', 'Slots', 'Grammar', 'Paths', 'Quality'];

  @override
  void dispose() {
    _json.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    try {
      await action();
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    }
  }

  void _set(void Function() update) => setState(() {
    if (_undo.isEmpty || _undo.last != _checkpoint) {
      _undo.add(_checkpoint);
      if (_undo.length > 30) _undo.removeAt(0);
    }
    _redo.clear();
    update();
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
      if (_expert) {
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
        const InfoNote(
          'Tool schemas are local snapshots supplied by you. This app does not discover a live MCP contract or execute these tools.',
        ),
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
        const InfoNote(
          'Typed semantic inputs drive every related field. Derived slots use safe expressions. Names and grammatical forms must be authored; no vocabulary is built in.',
        ),
        const SizedBox(height: 14),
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
        const InfoNote(
          'Compose literals, typed slots and references. Alternatives and optional parts vary wording without inventing a target. Full conditional/transform expressions remain available in expert JSON.',
        ),
        const SizedBox(height: 14),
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
        const InfoNote(
          'A bounded path runs from request to a final answer or clarification. Related paths share a family and semantic keys. Hidden state is not visible evidence.',
        ),
        const SizedBox(height: 14),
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
        const SizedBox(height: 12),
        const InfoNote(
          'Exact tokenizer checks, manual linguistic review and LoRA evaluation are separate. No local tokenizer means token budgets are not_checked, never a fabricated pass.',
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => Dialog(
    child: ConstrainedBox(
      constraints: BoxConstraints(
        maxWidth: 1000,
        maxHeight: MediaQuery.sizeOf(context).height * 0.92,
      ),
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(20),
            child: Row(
              children: [
                const Icon(Icons.account_tree_outlined, color: mint),
                const SizedBox(width: 12),
                Expanded(
                  child: Text(
                    'Author your rule pack',
                    style: Theme.of(context).textTheme.titleLarge,
                  ),
                ),
                IconButton(
                  tooltip: 'Close',
                  onPressed: _checking ? null : () => Navigator.pop(context),
                  icon: const Icon(Icons.close),
                ),
                IconButton(
                  tooltip: 'Undo pack edit',
                  onPressed: _undo.isEmpty || _expert
                      ? null
                      : () => _history(false),
                  icon: const Icon(Icons.undo),
                ),
                IconButton(
                  tooltip: 'Redo pack edit',
                  onPressed: _redo.isEmpty || _expert
                      ? null
                      : () => _history(true),
                  icon: const Icon(Icons.redo),
                ),
              ],
            ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 10),
            child: Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (int index = 0; index < tabs.length; index++)
                  ChoiceChip(
                    label: Text(tabs[index]),
                    selected: !_expert && _tab == index,
                    onSelected: _expert
                        ? null
                        : (_) => setState(() => _tab = index),
                  ),
                FilterChip(
                  label: const Text('Expert JSON'),
                  selected: _expert,
                  onSelected: (v) {
                    try {
                      if (v) {
                        _json.text = prettyJson.convert(_pack);
                      } else {
                        final value = jsonDecode(_json.text);
                        if (value is! Json) {
                          throw const FormatException(
                            'Expected a pack object.',
                          );
                        }
                        _pack = _shape(value);
                      }
                      _set(() => _expert = v);
                    } catch (e) {
                      setState(() => _error = '$e');
                    }
                  },
                ),
              ],
            ),
          ),
          Expanded(
            child: _expert
                ? Padding(
                    padding: const EdgeInsets.all(20),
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
                    padding: const EdgeInsets.all(24),
                    child: switch (_tab) {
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
              padding: const EdgeInsets.symmetric(horizontal: 20),
              child: InfoNote(_error!, warning: true),
            ),
          Padding(
            padding: const EdgeInsets.all(16),
            child: Wrap(
              spacing: 12,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                const Text(
                  'Authored rules, no model calls.',
                  style: TextStyle(color: muted, fontSize: 12),
                ),
                TextButton(
                  onPressed: _checking ? null : () => Navigator.pop(context),
                  child: const Text('Cancel'),
                ),
                FilledButton(
                  onPressed: _checking ? null : () => _run(_save),
                  child: Text(
                    _checking
                        ? 'Validating…'
                        : widget.connected
                        ? 'Validate & apply'
                        : 'Apply draft',
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );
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
            '${row['bucket']} · ${row['outcome']} · step ${(row['provenance']['step'] as int) + 1}/${row['provenance']['steps']}',
            style: const TextStyle(fontSize: 13),
          ),
          subtitle: Text(
            '${row['family_id']} · ${row['split']}',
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
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              title: const Text(
                'Provenance & rendered payload',
                style: TextStyle(fontSize: 12, color: muted),
              ),
              children: [
                for (final entry in {
                  'Visible facts': row['facts'],
                  'Fact origins': row['provenance']['fact_origins'],
                  'Argument grounding': row['provenance']['grounding'],
                  'State transition': {
                    'before': row['provenance']['state_before'],
                    'after': row['provenance']['state_after'],
                  },
                  'Full prompt': row[fieldNames['prompt'] ?? 'prompt'],
                  'Completion': row[fieldNames['completion'] ?? 'completion'],
                }.entries)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          entry.key,
                          style: const TextStyle(color: mint, fontSize: 12),
                        ),
                        const SizedBox(height: 4),
                        SelectableText(
                          entry.value is String
                              ? entry.value as String
                              : prettyJson.convert(entry.value),
                          style: const TextStyle(
                            fontFamily: 'monospace',
                            fontSize: 12,
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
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
