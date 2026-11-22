import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'api.dart';
import 'catalog.dart';
import 'design.dart';
import 'editors.dart';
import 'visual_editors.dart';

Future<Json?> editField(
  BuildContext context, {
  Json? field,
  required Set<String> existingNames,
  required List<Json> earlierFields,
  required List<Json> tables,
  String? initialGenerator,
  Json rulePacks = const {},
}) => showDialog<Json>(
  context: context,
  builder: (_) => FieldEditor(
    field: field,
    existingNames: existingNames,
    earlierFields: earlierFields,
    tables: tables,
    initialGenerator: initialGenerator,
    rulePacks: rulePacks,
  ),
);

class FieldEditor extends StatefulWidget {
  const FieldEditor({
    super.key,
    this.field,
    required this.existingNames,
    required this.earlierFields,
    required this.tables,
    this.initialGenerator,
    this.rulePacks = const {},
  });
  final Json? field;
  final Set<String> existingNames;
  final List<Json> earlierFields, tables;
  final String? initialGenerator;
  final Json rulePacks;
  @override
  State<FieldEditor> createState() => _FieldEditorState();
}

class _FieldEditorState extends State<FieldEditor> {
  final _form = GlobalKey<FormState>();
  late String _generator =
      widget.field?['generator'] ?? widget.initialGenerator ?? 'normal';
  late String _kind = widget.field?['type'] ?? generatorInfo(_generator).kind;
  late Json _params =
      jsonDecode(
            jsonEncode(
              widget.field?['params'] ?? generatorInfo(_generator).defaults,
            ),
          )
          as Json;
  late final _name = TextEditingController(text: widget.field?['name'] ?? '');
  late final _description = TextEditingController(
    text: widget.field?['description'] ?? '',
  );
  late final _json = TextEditingController(text: prettyJson.convert(_params));
  late Json _anomalies = cloneJson(
    (widget.field?['edge_cases'] as Json?) ?? {},
  );
  late bool _primary = widget.field?['primary_key'] == true;
  late String _category = generatorInfo(_generator).category;
  bool _expert = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_name, _description, _json]) {
      c.dispose();
    }
    super.dispose();
  }

  void _choose(String id) {
    if (id == _generator) return;
    setState(() {
      _generator = id;
      _category = generatorInfo(id).category;
      _params = jsonDecode(jsonEncode(generatorInfo(id).defaults)) as Json;
      _json.text = prettyJson.convert(_params);
      _kind = generatorInfo(id).kind;
      _primary = false;
      _error = null;
    });
  }

  Widget _parameter(
    String key,
    String label, {
    bool number = false,
    bool structured = false,
    bool list = false,
    int lines = 1,
    String? help,
    String? hint,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: TextFormField(
      key: ValueKey('$_generator-$_kind-${_params['semantic_type']}-$key'),
      initialValue: _params.containsKey(key)
          ? (list
                ? (_params[key] is List
                      ? (_params[key] as List).join('\n')
                      : '${_params[key]}')
                : structured
                ? prettyJson.convert(_params[key])
                : '${_params[key]}')
          : '',
      minLines: lines,
      maxLines: lines + 3,
      keyboardType: number
          ? const TextInputType.numberWithOptions(decimal: true, signed: true)
          : TextInputType.multiline,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        helperText: help,
        helperMaxLines: 3,
      ),
      onChanged: (text) {
        if (text.isEmpty &&
            !['template', 'prefix', 'suffix', 'value'].contains(key)) {
          _params.remove(key);
          return;
        }
        if (list) {
          _params[key] = text
              .split('\n')
              .map((v) => v.trim())
              .where((v) => v.isNotEmpty)
              .toList();
        } else if (structured) {
          try {
            _params[key] = jsonDecode(text);
          } on FormatException {
            _params[key] = text;
          }
        } else if (key == 'value' && _kind == 'string') {
          _params[key] = text;
        } else {
          _params[key] = number ? num.tryParse(text) ?? text : text;
        }
        if (_category == 'Numbers' && number) {
          setState(() {});
        }
      },
      validator: (v) {
        if (number &&
            v != null &&
            v.isNotEmpty &&
            (num.tryParse(v) == null || !num.parse(v).isFinite)) {
          return 'Enter a finite number';
        }
        if (structured && v != null && v.isNotEmpty) {
          try {
            jsonDecode(v);
          } on FormatException {
            return 'Invalid JSON';
          }
        }
        return null;
      },
    ),
  );

  Widget _select(
    String key,
    String label,
    Map<String, String> values, {
    String? fallback,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: DropdownButtonFormField<String>(
      key: ValueKey('$_generator-$key-${_params[key]}'),
      isExpanded: true,
      initialValue: values.containsKey(_params[key])
          ? _params[key] as String
          : fallback,
      decoration: InputDecoration(labelText: label),
      items: values.entries
          .map(
            (e) => DropdownMenuItem(
              value: e.key,
              child: Text(e.value, overflow: TextOverflow.ellipsis),
            ),
          )
          .toList(),
      onChanged: (v) => setState(() {
        if (key == 'semantic_type') {
          for (final old in [
            'min_words',
            'max_words',
            'min_length',
            'max_length',
            'mask',
            'alphabet',
            'domain',
          ]) {
            _params.remove(old);
          }
          final bounds = switch (v) {
            'text' => (3, 6),
            'sentence' => (8, 14),
            'paragraph' => (40, 70),
            _ => null,
          };
          if (bounds != null) {
            _params['min_words'] = bounds.$1;
            _params['max_words'] = bounds.$2;
          }
          if (v == 'mask') _params['mask'] = 'SKU-###-??';
          if (v == 'alphanumeric') {
            _params['min_length'] = 12;
            _params['max_length'] = 12;
          }
        }
        _params[key] = v;
      }),
    ),
  );

  List<Widget> _numericParameters() {
    final controls = switch (_generator) {
      'normal' => [
        ('mean', 'Average / centre'),
        ('std_dev', 'Spread (standard deviation)'),
      ],
      'uniform' => [('min', 'Lowest value'), ('max', 'Highest value')],
      'lognormal' => [
        ('mean', 'Centre of the logarithm'),
        ('std_dev', 'Spread of the logarithm'),
      ],
      'exponential' =>
        _params.containsKey('rate')
            ? [('rate', 'Event rate (1 / average wait)')]
            : [('scale', 'Average waiting time')],
      'poisson' => [('lam', 'Average number of events')],
      'beta' => [
        ('alpha', 'First shape (alpha)'),
        ('beta', 'Second shape (beta)'),
      ],
      'triangular' => [
        ('min', 'Lowest value'),
        ('mode', 'Most likely value'),
        ('max', 'Highest value'),
      ],
      'gamma' ||
      'weibull' ||
      'pareto' => [('shape', 'Shape'), ('scale', 'Scale')],
      'binomial' => [
        ('n', 'Number of attempts'),
        ('p', 'Chance of success (0–1)'),
      ],
      'geometric' => [('p', 'Chance of success (0–1)')],
      'zipf' => [('a', 'Concentration (a > 1)')],
      'timeseries' => [
        ('baseline', 'Baseline'),
        ('trend', 'Linear trend per row'),
        ('amplitude', 'Seasonal amplitude'),
        ('period', 'Seasonal period (rows)'),
        ('ar', 'AR(1) autocorrelation (-0.99..0.99)'),
        ('noise_std', 'Innovation noise std dev'),
      ],
      _ => <(String, String)>[],
    };
    return [
      if (_generator == 'mixture')
        _parameter(
          'components',
          'Mixture components (JSON array)',
          structured: true,
          lines: 5,
        ),
      if (_generator == 'custom_cdf')
        _parameter(
          'points',
          'Quantile points [[x, cdf], ...] (JSON)',
          structured: true,
          lines: 4,
        ),
      for (final (key, label) in controls) _parameter(key, label, number: true),
      if (_kind != 'integer')
        _parameter(
          'precision',
          'Decimal places (optional)',
          number: true,
          hint: 'Leave blank for full precision',
        ),
      ExpansionTile(
        tilePadding: EdgeInsets.zero,
        title: const Text('Bounds & expert controls'),
        children: [
          if (!['uniform', 'triangular'].contains(_generator)) ...[
            _parameter('min', 'Clip / truncate below (optional)', number: true),
            _parameter('max', 'Clip / truncate above (optional)', number: true),
            _select('bounds_mode', 'Bounds handling mode', const {
              'clip': 'Clip extreme values to boundary',
              'truncate': 'Truncated distribution (inverse-CDF)',
            }, fallback: 'clip'),
          ],
          if (_generator == 'beta') ...[
            _parameter('loc', 'Shift / lower origin', number: true),
            _parameter('scale', 'Range width', number: true),
          ],
          if (_generator == 'exponential')
            TextButton(
              onPressed: () => setState(() {
                _params.remove('scale');
                _params['rate'] = 0.1;
              }),
              child: const Text('Use event rate instead'),
            ),
        ],
      ),
    ];
  }

  List<Widget> _textParameters() {
    final pattern = _params['semantic_type'] as String? ?? 'alphanumeric';
    return [
      _select(
        'semantic_type',
        'What kind of text?',
        textPatterns,
        fallback: 'alphanumeric',
      ),
      _select('locale', 'Vocabulary language', const {
        'en': 'English',
        'uk': 'Ukrainian',
      }, fallback: 'en'),
      if (['text', 'word', 'sentence', 'paragraph'].contains(pattern)) ...[
        if (pattern != 'word') ...[
          _parameter('min_words', 'At least this many words', number: true),
          _parameter('max_words', 'At most this many words', number: true),
        ],
        _parameter(
          'words',
          'Your stress-test tokens (required)',
          list: true,
          lines: 3,
          help: 'Explicit tokens only. No built-in vocabulary is provided.',
        ),
        const InfoNote(
          'This is random stress-test text, not prose. Use compositional grammar or complete scenarios when meaning matters.',
        ),
      ],
      if (pattern == 'alphanumeric') ...[
        _parameter(
          'min_length',
          'Minimum characters',
          number: true,
          hint: '12',
        ),
        _parameter(
          'max_length',
          'Maximum characters',
          number: true,
          hint: '12',
        ),
        _parameter(
          'alphabet',
          'Allowed characters (optional)',
          hint: 'abcdefghijklmnopqrstuvwxyz0123456789',
        ),
      ],
      if (pattern == 'mask')
        _parameter(
          'mask',
          'Your pattern',
          hint: 'SKU-###-??',
          help:
              '# = digit, ? = lowercase letter, A = uppercase letter, * = letter or digit.',
        ),
      if (pattern == 'regex')
        _parameter('pattern', 'Bounded regex pattern', hint: r'[A-Z]{2}-\d{4}'),
      if (pattern == 'markov')
        _parameter(
          'corpus',
          'Training text / lines for Markov n-grams',
          list: true,
          lines: 3,
        ),
      if (pattern == 'email' || pattern == 'username') ...[
        _select(
          'source_field',
          'Correlate from earlier name field (optional)',
          {
            '': 'None (independent)',
            for (final f in widget.earlierFields)
              f['name'] as String: f['name'] as String,
          },
          fallback: '',
        ),
        if (pattern == 'email')
          _parameter(
            'domain',
            'Reserved email domain',
            hint: 'example.test',
            help:
                'Only .test and .invalid domains are accepted. These are not reachable contacts.',
          ),
      ],
      if (pattern == 'phone')
        const InfoNote(
          'Uses reserved test ranges (+380 00 555 XX XX for uk, +1 202 555-01XX for en).',
        ),
      ExpansionTile(
        tilePadding: EdgeInsets.zero,
        title: const Text('Custom values & formatting'),
        children: [
          _parameter(
            'choices',
            'Use your own values instead',
            list: true,
            lines: 3,
            help: 'One value per line. Overrides the selected text pattern.',
          ),
          _parameter('prefix', 'Prefix (optional)'),
          _parameter('suffix', 'Suffix (optional)'),
          _select('casing', 'Letter case', const {
            'original': 'Keep original',
            'lower': 'lowercase',
            'upper': 'UPPERCASE',
            'title': 'Title Case',
          }, fallback: 'original'),
        ],
      ),
    ];
  }

  List<Widget> _guided() {
    if (_category == 'Numbers') return _numericParameters();
    if (_generator == 'text') return _textParameters();
    return switch (_generator) {
      'sequence' => [
        _parameter('start', 'First value', number: true),
        _parameter('step', 'Increase by', number: true),
      ],
      'hash' => [
        _parameter('length', 'Hexadecimal characters', number: true),
        _parameter('prefix', 'Prefix (optional)'),
      ],
      'name' => [
        _select('locale', 'Name language', const {
          'en': 'English',
          'uk': 'Ukrainian',
        }, fallback: 'en'),
        _parameter(
          'first_names',
          'First names (required unless full names supplied)',
          list: true,
          lines: 2,
        ),
        _parameter(
          'last_names',
          'Last names (required unless full names supplied)',
          list: true,
          lines: 2,
        ),
        _parameter(
          'choices',
          'Full names instead (optional)',
          list: true,
          lines: 2,
        ),
      ],
      'choice' => [
        _parameter(
          'choices',
          _kind == 'string'
              ? 'Your values · one per line'
              : 'Your values as a JSON array',
          list: _kind == 'string',
          structured: _kind != 'string',
          lines: 4,
        ),
        _parameter(
          'weights',
          'Relative weights (optional JSON array)',
          structured: true,
          hint: '[1, 3, 1]',
          help:
              'Same order as your values. Weights do not need to add up to 1.',
        ),
      ],
      'boolean' => [
        _parameter(
          'true_probability',
          'Probability of true (0–1)',
          number: true,
        ),
      ],
      'datetime' => [
        _select('mode', 'Sampling mode', const {
          'uniform': 'Uniform between start & end',
          'poisson_monotonic': 'Monotonic Poisson arrivals',
        }, fallback: 'uniform'),
        _parameter('start', 'Start date / timestamp'),
        _parameter('end', 'End date / timestamp'),
        if (_params['mode'] == 'poisson_monotonic')
          _parameter(
            'rate_per_second',
            'Arrival rate (events/sec)',
            number: true,
          ),
        _select('offset_from', 'Relative offset from earlier date (optional)', {
          '': 'None (absolute range)',
          for (final f in widget.earlierFields)
            if (f['type'] == 'datetime' || f['generator'] == 'datetime')
              f['name'] as String: f['name'] as String,
        }, fallback: ''),
      ],
      'constant' => [
        _parameter(
          'value',
          'Value used in every row',
          structured: _kind != 'string',
          lines: _kind == 'json' ? 5 : 1,
        ),
      ],
      'template' => [
        _parameter('template', 'Text template', lines: 4),
        InfoNote(
          'Available: {index}${widget.earlierFields.map((f) => ', {${f['name']}}').join()}',
        ),
      ],
      'grammar' => [
        const InfoNote(
          'Create or import a rule pack in Text & training scenarios first. This field realizes one rule; scenario tables generate complete grounded records.',
        ),
        const SizedBox(height: 12),
        _select('pack', 'Your rule pack', {
          for (final name in widget.rulePacks.keys) name: name,
        }),
        _select('rule', 'Compositional rule', {
          for (final name
              in ((widget.rulePacks[_params['pack']] as Json?)?['rules']
                          as Json? ??
                      {})
                  .keys)
            name: name,
        }),
        _parameter(
          'bindings',
          'Bind slots to earlier columns (JSON)',
          structured: true,
          lines: 3,
          help:
              'Map a semantic input slot to an earlier column name. Unbound slots use their authored producer.',
        ),
      ],
      'lookup' => [
        _select('source_field', 'Earlier source field', {
          for (final f in widget.earlierFields)
            f['name'] as String: f['name'] as String,
        }),
        _parameter(
          'mapping',
          'Value mapping (JSON object)',
          structured: true,
          lines: 4,
          hint: '{"Kyiv": "Ukraine", "Toronto": "Canada"}',
        ),
        _parameter(
          'default',
          'Default for missing matches (optional)',
          structured: _kind != 'string',
        ),
      ],
      'foreign_key' => [
        Padding(
          padding: const EdgeInsets.only(bottom: 14),
          child: DropdownButtonFormField<String>(
            key: ValueKey('fk-parent-${_params['parent_table']}'),
            isExpanded: true,
            initialValue:
                widget.tables.any(
                  (t) =>
                      t['name'] == _params['parent_table'] &&
                      (t['fields'] as List).any(
                        (f) => f['primary_key'] == true,
                      ),
                )
                ? _params['parent_table'] as String
                : null,
            decoration: const InputDecoration(labelText: 'Parent table'),
            items: [
              for (final t in widget.tables.where(
                (t) =>
                    (t['fields'] as List).any((f) => f['primary_key'] == true),
              ))
                DropdownMenuItem(
                  value: t['name'] as String,
                  child: Text(t['name'] as String),
                ),
            ],
            onChanged: (v) {
              if (v == null) return;
              final parent = widget.tables.firstWhere((t) => t['name'] == v);
              final pkFields = (parent['fields'] as List)
                  .whereType<Json>()
                  .where((f) => f['primary_key'] == true)
                  .toList();
              setState(() {
                _params['parent_table'] = v;
                if (pkFields.isNotEmpty) {
                  _params['parent_field'] = pkFields.first['name'];
                  final pkType = pkFields.first['type'] as String?;
                  if (pkType != null && typesFor(_generator).contains(pkType)) {
                    _kind = pkType;
                  }
                }
              });
            },
          ),
        ),
        _parameter('parent_field', 'Primary key field'),
        _select('distribution', 'Reference distribution', const {
          'uniform': 'Uniform (equal probability)',
          'zipf': 'Zipf (power-law popular parents)',
          'pareto': 'Pareto (heavy-tail)',
          'poisson': 'Poisson',
        }, fallback: 'uniform'),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Unique references (one-to-one)'),
          value: _params['unique'] == true,
          onChanged: (v) => setState(() => _params['unique'] = v),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Acyclic self-reference (DAG)'),
          value: _params['acyclic'] == true,
          onChanged: (v) => setState(() => _params['acyclic'] = v),
        ),
      ],
      'object' || 'array' || 'one_of' => [
        _parameter(
          _generator == 'object'
              ? 'fields'
              : _generator == 'one_of'
              ? 'variants'
              : 'element',
          _generator == 'object'
              ? 'Nested fields (JSON array)'
              : _generator == 'one_of'
              ? 'Polymorphic variants (JSON array)'
              : 'Element generator (JSON object)',
          structured: true,
          lines: 6,
        ),
        if (_generator == 'array') ...[
          _parameter('min_items', 'Min items', number: true),
          _parameter('max_items', 'Max items', number: true),
        ],
      ],
      _ => [
        const InfoNote(
          'No additional settings are needed for this identifier.',
        ),
      ],
    };
  }

  void _save() {
    if (!_form.currentState!.validate()) return;
    if (widget.existingNames.contains(_name.text.trim())) {
      setState(() => _error = 'A column with this name already exists.');
      return;
    }
    try {
      final params = _expert ? jsonDecode(_json.text) : _params;
      if (params is! Json) {
        throw const FormatException('Parameters must be a JSON object.');
      }
      final field = <String, dynamic>{
        'name': _name.text.trim(),
        'type': _kind,
        'generator': _generator,
        'params': params,
        'primary_key': _primary,
        'edge_cases': _anomalies,
      };
      if (_description.text.trim().isNotEmpty) {
        field['description'] = _description.text.trim();
      }
      Navigator.pop(context, field);
    } on FormatException catch (e) {
      setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final info = generatorInfo(_generator);
    final small = MediaQuery.sizeOf(context).width < 760;
    final chooser = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Eyebrow('Choose a behaviour'),
        const SizedBox(height: 14),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            for (final category in [
              'Numbers',
              'Text',
              'Categories',
              'Identifiers',
              'Structured',
              'Other',
            ])
              ChoiceChip(
                label: Text(category),
                selected: _category == category,
                onSelected: (_) => _choose(
                  generators.firstWhere((g) => g.category == category).id,
                ),
              ),
          ],
        ),
        const SizedBox(height: 16),
        for (final g in generators.where((g) => g.category == _category))
          Padding(
            padding: const EdgeInsets.only(bottom: 6),
            child: Material(
              color: g.id == _generator
                  ? mint.withValues(alpha: 0.10)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(10),
              child: ListTile(
                dense: true,
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 3,
                ),
                leading: Icon(
                  g.icon,
                  color: g.id == _generator ? mint : muted,
                  size: 20,
                ),
                title: Text(
                  g.title,
                  style: TextStyle(
                    fontSize: 13,
                    color: g.id == _generator ? mint : null,
                  ),
                ),
                subtitle: Text(
                  g.id,
                  style: const TextStyle(fontSize: 11, color: muted),
                ),
                trailing: g.id == _generator
                    ? const Icon(Icons.check_circle, size: 16, color: mint)
                    : null,
                onTap: () => _choose(g.id),
              ),
            ),
          ),
      ],
    );
    final parameters = Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextFormField(
            controller: _name,
            decoration: const InputDecoration(
              labelText: 'Column name',
              hintText: 'e.g. score, product, messages',
            ),
            validator: (v) =>
                RegExp(
                  r'^[A-Za-z_][A-Za-z0-9_]{0,63}$',
                ).hasMatch(v?.trim() ?? '')
                ? null
                : 'Use 1–64 letters, digits or underscores; start with a letter or _.',
          ),
          const SizedBox(height: 18),
          Text(info.title, style: Theme.of(context).textTheme.titleLarge),
          const SizedBox(height: 7),
          Text(
            info.description,
            style: const TextStyle(color: muted, height: 1.6),
          ),
          if (_category == 'Numbers') ...[
            const SizedBox(height: 14),
            DistributionSketch(generator: _generator, params: _params),
          ],
          const SizedBox(height: 18),
          DropdownButtonFormField<String>(
            key: ValueKey('kind-$_generator-$_kind'),
            initialValue: _kind,
            isExpanded: true,
            decoration: const InputDecoration(labelText: 'Stored value type'),
            items: typesFor(_generator)
                .map(
                  (t) =>
                      DropdownMenuItem(value: t, child: Text(typeLabels[t]!)),
                )
                .toList(),
            onChanged: (v) => setState(() {
              _kind = v!;
              if (_generator == 'choice') _params.remove('choices');
              if (_generator == 'constant') {
                _params['value'] = v == 'string'
                    ? ''
                    : v == 'json'
                    ? <String, dynamic>{}
                    : v == 'boolean'
                    ? false
                    : 0;
              }
            }),
          ),
          const SizedBox(height: 18),
          if (_expert)
            TextField(
              controller: _json,
              minLines: 8,
              maxLines: 16,
              style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
              decoration: const InputDecoration(
                labelText: 'Generator parameters · JSON',
              ),
            )
          else
            ..._guided(),
          const SizedBox(height: 10),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            dense: true,
            title: const Text('Expert JSON parameters'),
            value: _expert,
            onChanged: (v) {
              try {
                if (v) {
                  _json.text = prettyJson.convert(_params);
                } else {
                  final data = jsonDecode(_json.text);
                  if (data is! Json) {
                    throw const FormatException('Expected a JSON object');
                  }
                  _params = data;
                }
                setState(() {
                  _expert = v;
                  _error = null;
                });
              } on FormatException catch (e) {
                setState(() => _error = e.message);
              }
            },
          ),
          if (['sequence', 'uuid', 'objectid', 'hash'].contains(_generator))
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Use as the primary key'),
              subtitle: const Text(
                'Only one per table; keys cannot contain nulls or outliers.',
              ),
              value: _primary,
              onChanged: (v) => setState(() => _primary = v!),
            ),
          ExpansionTile(
            tilePadding: EdgeInsets.zero,
            title: const Text('Nulls, outliers & description'),
            children: [
              AnomaliesEditor(
                value: _anomalies,
                availableFields: [
                  for (final f in widget.earlierFields)
                    if (f['name'] is String) f['name'] as String,
                ],
                onChanged: (v) => _anomalies = v,
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _description,
                maxLines: 3,
                decoration: const InputDecoration(
                  labelText: 'Description (optional)',
                ),
              ),
            ],
          ),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ),
        ],
      ),
    );
    return Dialog(
      child: ConstrainedBox(
        constraints: BoxConstraints(
          maxWidth: 1000,
          maxHeight: MediaQuery.sizeOf(context).height * 0.9,
        ),
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 16, 12, 14),
              child: Row(
                children: [
                  Icon(info.icon, color: mint),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      widget.field == null
                          ? 'Add a column'
                          : 'Edit ${widget.field!['name']}',
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                  ),
                  IconButton(
                    tooltip: 'Close',
                    onPressed: () => Navigator.pop(context),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
            ),
            const Divider(height: 1),
            Expanded(
              child: small
                  ? SingleChildScrollView(
                      padding: const EdgeInsets.all(20),
                      child: Column(
                        children: [
                          chooser,
                          const Divider(height: 32),
                          parameters,
                        ],
                      ),
                    )
                  : Row(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        SizedBox(
                          width: 310,
                          child: SingleChildScrollView(
                            padding: const EdgeInsets.all(20),
                            child: chooser,
                          ),
                        ),
                        const VerticalDivider(width: 1),
                        Expanded(
                          child: SingleChildScrollView(
                            padding: const EdgeInsets.all(24),
                            child: parameters,
                          ),
                        ),
                      ],
                    ),
            ),
            const Divider(height: 1),
            Padding(
              padding: const EdgeInsets.all(16),
              child: Row(
                children: [
                  const Expanded(
                    child: Text(
                      'Offline rules need no input dataset.',
                      style: TextStyle(color: muted, fontSize: 12),
                    ),
                  ),
                  TextButton(
                    onPressed: () => Navigator.pop(context),
                    child: const Text('Cancel'),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: _save,
                    child: Text(
                      widget.field == null ? 'Add column' : 'Save column',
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
}

/// Live parameterized distribution density / shape preview.
class DistributionSketch extends StatelessWidget {
  const DistributionSketch({
    super.key,
    required this.generator,
    this.params = const {},
  });
  final String generator;
  final Json params;
  @override
  Widget build(BuildContext context) => Container(
    height: 92,
    padding: const EdgeInsets.all(10),
    decoration: BoxDecoration(
      color: ink,
      borderRadius: BorderRadius.circular(10),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Expanded(child: CustomPaint(painter: _ShapePainter(generator, params))),
        const SizedBox(height: 4),
        Text(
          'Live $generator shape · parameterized preview',
          style: const TextStyle(color: muted, fontSize: 10),
        ),
      ],
    ),
  );
}

class _ShapePainter extends CustomPainter {
  _ShapePainter(this.generator, this.params);
  final String generator;
  final Json params;

  double _num(String key, double fallback) =>
      (params[key] is num) ? (params[key] as num).toDouble() : fallback;

  @override
  void paint(Canvas canvas, Size size) {
    final values = List.generate(32, (i) {
      final t = i / 31;
      return switch (generator) {
        'uniform' => 0.75,
        'normal' => math.exp(
          -0.5 *
              math.pow(
                (t - 0.5) * 6 / math.max(0.2, _num('std_dev', 10) / 10),
                2,
              ),
        ),
        'binomial' => () {
          final p = _num('p', 0.5).clamp(0.05, 0.95);
          return math.exp(-math.pow((t - p) * 5, 2));
        }(),
        'poisson' => () {
          final lam = _num('lam', 5).clamp(1.0, 20.0);
          final centre = (lam / 20.0).clamp(0.1, 0.85);
          return math.exp(-math.pow((t - centre) * 5, 2));
        }(),
        'triangular' => () {
          final mn = _num('min', 0);
          final mx = math.max(mn + 1e-6, _num('max', 100));
          final md = ((_num('mode', 40) - mn) / (mx - mn)).clamp(0.05, 0.95);
          return t < md ? t / md : (1 - t) / (1 - md);
        }(),
        'beta' => () {
          final a = math.max(0.2, _num('alpha', 2));
          final b = math.max(0.2, _num('beta', 5));
          final x = t.clamp(0.02, 0.98);
          return (math.pow(x, a - 1) * math.pow(1 - x, b - 1)).toDouble();
        }(),
        'gamma' || 'lognormal' || 'weibull' => () {
          final shape = math.max(0.3, _num('shape', _num('std_dev', 1.5)));
          final x = t.clamp(0.02, 1.0);
          return (math.pow(x, shape - 0.5) * math.exp(-x * 5)).toDouble();
        }(),
        'timeseries' => () {
          final trend = _num('trend', 0.1).clamp(-1.0, 1.0);
          final amp = _num('amplitude', 10.0).abs();
          final wave =
              0.5 +
              0.3 * math.sin(t * math.pi * 4) * (amp / (amp + 5)) +
              trend * (t - 0.5) * 0.4;
          return wave.clamp(0.08, 1.0);
        }(),
        'mixture' =>
          0.7 * math.exp(-math.pow((t - 0.28) * 7, 2)) +
              0.5 * math.exp(-math.pow((t - 0.72) * 6, 2)),
        _ => math.exp(-t * math.max(1.5, _num('a', _num('shape', 3)))),
      };
    });
    final peak = values.fold<double>(1e-9, (a, b) => math.max(a, b));
    final paint = Paint()..color = mint.withValues(alpha: 0.75);
    final width = size.width / values.length;
    for (int i = 0; i < values.length; i++) {
      final h = (values[i] / peak).clamp(0.04, 1.0) * (size.height - 3);
      canvas.drawRRect(
        RRect.fromRectAndRadius(
          Rect.fromLTWH(i * width, size.height - h, width - 3, h),
          const Radius.circular(2),
        ),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(_ShapePainter old) =>
      old.generator != generator ||
      jsonEncode(old.params) != jsonEncode(params);
}
