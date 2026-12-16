import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'api.dart';
import 'design.dart';
import 'editors.dart';
import 'l10n.dart';

/// Visual correlations editor with live Cholesky PSD check + expert JSON toggle.
Future<Object?> editCorrelations(
  BuildContext context,
  Object? initialValue,
  List<String> numericFields,
) => showDialog<Object>(
  context: context,
  builder: (_) => _CorrelationsDialog(
    initialValue: initialValue,
    numericFields: numericFields,
  ),
);

class _CorrelationsDialog extends StatefulWidget {
  const _CorrelationsDialog({
    required this.initialValue,
    required this.numericFields,
  });
  final Object? initialValue;
  final List<String> numericFields;
  @override
  State<_CorrelationsDialog> createState() => _CorrelationsDialogState();
}

class _CorrelationsDialogState extends State<_CorrelationsDialog> {
  late List<Json> _pairs = _parsePairs(widget.initialValue);
  late final _json = TextEditingController(
    text: prettyJson.convert(widget.initialValue ?? []),
  );
  bool _expert = false;
  String? _error;

  static List<Json> _parsePairs(Object? raw) {
    final list = raw is List
        ? raw
        : raw is Json && raw['pairs'] is List
        ? raw['pairs'] as List
        : <dynamic>[];
    return [
      for (final item in list.whereType<Json>())
        {
          'field1': '${item['field1'] ?? ''}',
          'field2': '${item['field2'] ?? ''}',
          'coefficient': (item['coefficient'] as num?)?.toDouble() ?? 0.5,
        },
    ];
  }

  @override
  void dispose() {
    _json.dispose();
    super.dispose();
  }

  /// Checks whether the implied correlation matrix of the active pairs is PSD.
  (bool ok, String message) _psdStatus(List<Json> pairs) {
    if (pairs.isEmpty) {
      return (true, tr('No correlations configured.', 'Кореляції не задані.'));
    }
    final fields = <String>{};
    for (final p in pairs) {
      final f1 = p['field1'] as String? ?? '';
      final f2 = p['field2'] as String? ?? '';
      if (f1.isEmpty || f2.isEmpty) {
        return (
          false,
          tr(
            'Select both columns for each pair.',
            'Оберіть обидві колонки для кожної пари.',
          ),
        );
      }
      if (f1 == f2) {
        return (
          false,
          tr(
            'A column cannot correlate with itself ($f1).',
            'Колонка не може корелювати сама з собою ($f1).',
          ),
        );
      }
      fields.add(f1);
      fields.add(f2);
    }
    final ordered = fields.toList();
    final n = ordered.length;
    final idx = {for (int i = 0; i < n; i++) ordered[i]: i};
    final mat = List.generate(
      n,
      (i) => List<double>.generate(n, (j) => i == j ? 1.0 : 0.0),
    );
    for (final p in pairs) {
      final i = idx[p['field1']]!;
      final j = idx[p['field2']]!;
      final c = (p['coefficient'] as num).toDouble();
      mat[i][j] = c;
      mat[j][i] = c;
    }
    // Cholesky factorization check.
    final l = List.generate(n, (_) => List<double>.filled(n, 0.0));
    for (int i = 0; i < n; i++) {
      for (int j = 0; j <= i; j++) {
        var sum = mat[i][j];
        for (int k = 0; k < j; k++) {
          sum -= l[i][k] * l[j][k];
        }
        if (i == j) {
          if (sum <= 1e-9) {
            return (
              false,
              tr(
                'Matrix is not positive semi-definite (Cholesky failed). Reduce extreme coefficients.',
                'Матриця не є додатно напіввизначеною (Cholesky не пройшов). Зменште екстремальні коефіцієнти.',
              ),
            );
          }
          l[i][j] = math.sqrt(sum);
        } else {
          l[i][j] = sum / l[j][j];
        }
      }
    }
    return (
      true,
      tr(
        'Positive semi-definite (${ordered.length} columns · Cholesky OK).',
        'Додатно напіввизначена (${ordered.length} колонок · Cholesky OK).',
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final fields = widget.numericFields;
    final (psdOk, psdMsg) = _psdStatus(_pairs);
    return AlertDialog(
      title: Text(tr('Numeric correlations', 'Числові кореляції')),
      content: SizedBox(
        width: 680,
        height: MediaQuery.sizeOf(context).height * 0.62,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(tr('Expert JSON', 'Експертний JSON')),
              value: _expert,
              onChanged: (v) {
                try {
                  if (v) {
                    _json.text = prettyJson.convert(_pairs);
                  } else {
                    _pairs = _parsePairs(jsonDecode(_json.text));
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
            if (!_expert) InfoNote(psdMsg, warning: !psdOk),
            const SizedBox(height: 12),
            Expanded(
              child: _expert
                  ? TextField(
                      controller: _json,
                      expands: true,
                      minLines: null,
                      maxLines: null,
                      style: const TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 13,
                      ),
                    )
                  : fields.length < 2
                  ? InfoNote(
                      tr(
                        'Add at least 2 numeric columns to configure correlations.',
                        'Додайте щонайменше 2 числові колонки для налаштування кореляцій.',
                      ),
                      warning: true,
                    )
                  : ListView.builder(
                      itemCount: _pairs.length + 1,
                      itemBuilder: (context, i) {
                        if (i == _pairs.length) {
                          return Padding(
                            padding: const EdgeInsets.only(top: 8),
                            child: Align(
                              alignment: Alignment.centerLeft,
                              child: OutlinedButton.icon(
                                onPressed: () => setState(() {
                                  _pairs.add({
                                    'field1': fields[0],
                                    'field2': fields[1],
                                    'coefficient': 0.5,
                                  });
                                }),
                                icon: const Icon(Icons.add, size: 18),
                                label: Text(tr('Add pair', 'Додати пару')),
                              ),
                            ),
                          );
                        }
                        final pair = _pairs[i];
                        final coeff =
                            (pair['coefficient'] as num?)?.toDouble() ?? 0.5;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          child: Padding(
                            padding: const EdgeInsets.all(12),
                            child: Column(
                              children: [
                                Row(
                                  children: [
                                    Expanded(
                                      child: DropdownButtonFormField<String>(
                                        initialValue:
                                            fields.contains(pair['field1'])
                                            ? pair['field1'] as String
                                            : null,
                                        isExpanded: true,
                                        decoration: InputDecoration(
                                          labelText: tr(
                                            'Column 1',
                                            'Колонка 1',
                                          ),
                                        ),
                                        items: fields
                                            .map(
                                              (f) => DropdownMenuItem(
                                                value: f,
                                                child: Text(f),
                                              ),
                                            )
                                            .toList(),
                                        onChanged: (v) =>
                                            setState(() => pair['field1'] = v),
                                      ),
                                    ),
                                    const SizedBox(width: 10),
                                    Expanded(
                                      child: DropdownButtonFormField<String>(
                                        initialValue:
                                            fields.contains(pair['field2'])
                                            ? pair['field2'] as String
                                            : null,
                                        isExpanded: true,
                                        decoration: InputDecoration(
                                          labelText: tr(
                                            'Column 2',
                                            'Колонка 2',
                                          ),
                                        ),
                                        items: fields
                                            .map(
                                              (f) => DropdownMenuItem(
                                                value: f,
                                                child: Text(f),
                                              ),
                                            )
                                            .toList(),
                                        onChanged: (v) =>
                                            setState(() => pair['field2'] = v),
                                      ),
                                    ),
                                    IconButton(
                                      tooltip: tr(
                                        'Remove pair',
                                        'Видалити пару',
                                      ),
                                      onPressed: () =>
                                          setState(() => _pairs.removeAt(i)),
                                      icon: const Icon(Icons.delete_outline),
                                    ),
                                  ],
                                ),
                                Row(
                                  children: [
                                    Text(
                                      'r = ${coeff.toStringAsFixed(2)}',
                                      style: const TextStyle(
                                        fontFamily: 'monospace',
                                        fontSize: 12,
                                        color: mint,
                                      ),
                                    ),
                                    Expanded(
                                      child: Slider(
                                        value: coeff.clamp(-0.99, 0.99),
                                        min: -0.99,
                                        max: 0.99,
                                        divisions: 198,
                                        onChanged: (v) => setState(
                                          () => pair['coefficient'] =
                                              double.parse(
                                                v.toStringAsFixed(2),
                                              ),
                                        ),
                                      ),
                                    ),
                                  ],
                                ),
                              ],
                            ),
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
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(tr('Cancel', 'Скасувати')),
        ),
        FilledButton(
          onPressed: () {
            if (_expert) {
              try {
                final decoded = jsonDecode(_json.text);
                if (decoded == null) {
                  throw const FormatException(
                    'Expected a JSON array or object.',
                  );
                }
                Navigator.pop(context, decoded);
              } on FormatException catch (e) {
                setState(() => _error = e.message);
              }
            } else {
              Navigator.pop(context, _pairs);
            }
          },
          child: Text(tr('Apply', 'Застосувати')),
        ),
      ],
    );
  }
}

/// Visual anomalies editor (nulls, outliers, null_condition) with Expert JSON toggle.
class AnomaliesEditor extends StatefulWidget {
  const AnomaliesEditor({
    super.key,
    required this.value,
    required this.onChanged,
    this.title,
    this.availableFields = const [],
  });
  final Json value;
  final ValueChanged<Json> onChanged;
  final String? title;
  final List<String> availableFields;
  @override
  State<AnomaliesEditor> createState() => _AnomaliesEditorState();
}

class _AnomaliesEditorState extends State<AnomaliesEditor> {
  late Json _data = cloneJson(widget.value);
  late final _json = TextEditingController(text: prettyJson.convert(_data));
  bool _expert = false;
  String? _error;

  @override
  void dispose() {
    _json.dispose();
    super.dispose();
  }

  static const _nullOps = {
    'eq': 'eq (=)',
    'ne': 'ne (≠)',
    'lt': 'lt (<)',
    'le': 'le (≤)',
    'gt': 'gt (>)',
    'ge': 'ge (≥)',
    'in': 'in (list)',
  };

  static dynamic _parseScalar(String raw) {
    final trimmed = raw.trim();
    if (trimmed == 'true') return true;
    if (trimmed == 'false') return false;
    final n = num.tryParse(trimmed);
    if (n != null && n.isFinite) return n;
    return trimmed;
  }

  static List<dynamic> _parseList(String raw) {
    final trimmed = raw.trim();
    if (trimmed.isEmpty) return <dynamic>[];
    if (trimmed.startsWith('[')) {
      try {
        final decoded = jsonDecode(trimmed);
        if (decoded is List) return decoded;
      } on FormatException {
        // Fall back to comma-separated tokens.
      }
    }
    return trimmed
        .split(',')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .map(_parseScalar)
        .toList();
  }

  static String _formatCondValue(dynamic value) {
    if (value == null) return '';
    if (value is List) return value.map((e) => '$e').join(', ');
    return '$value';
  }

  void _sync() {
    _json.text = prettyJson.convert(_data);
    widget.onChanged(cloneJson(_data));
  }

  void _update(String key, dynamic val) {
    if (val == null || val == '' || (val is num && val == 0)) {
      _data.remove(key);
    } else {
      _data[key] = val;
    }
    _sync();
  }

  void _updateNullCond(void Function(Json cond) edit) {
    final existing = _data['null_condition'];
    final cond = existing is Json
        ? cloneJson(existing)
        : <String, dynamic>{
            'field': r'$self',
            'op': 'eq',
            'value': '',
            'probability': 0.5,
          };
    edit(cond);
    // Keep exact contract keys: field, op, value, probability.
    _data['null_condition'] = <String, dynamic>{
      'field': cond['field'] ?? r'$self',
      'op': _nullOps.containsKey(cond['op']) ? cond['op'] : 'eq',
      'value': cond['op'] == 'in'
          ? (cond['value'] is List
                ? cond['value']
                : _parseList('${cond['value'] ?? ''}'))
          : (cond['value'] is List
                ? ((cond['value'] as List).isEmpty
                      ? ''
                      : (cond['value'] as List).first)
                : (cond['value'] ?? '')),
      'probability': ((cond['probability'] as num?)?.toDouble() ?? 0.5).clamp(
        0.0,
        1.0,
      ),
    };
    _sync();
  }

  @override
  Widget build(BuildContext context) {
    final nullProb = (_data['null_probability'] as num?)?.toDouble() ?? 0.0;
    final outProb = (_data['outlier_probability'] as num?)?.toDouble() ?? 0.0;
    final outFactor = (_data['outlier_factor'] as num?)?.toDouble() ?? 3.0;
    final nullCond = _data['null_condition'] is Json
        ? _data['null_condition'] as Json
        : null;
    final condFieldOptions = [r'$self', ...widget.availableFields];
    final selectedCondField =
        nullCond != null && condFieldOptions.contains(nullCond['field'])
        ? nullCond['field'] as String
        : '';
    final selectedCondOp =
        nullCond != null && _nullOps.containsKey(nullCond['op'])
        ? nullCond['op'] as String
        : 'eq';
    final condProb = (nullCond?['probability'] as num?)?.toDouble() ?? 0.5;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          dense: true,
          title: Text(
            widget.title ??
                tr('Expert anomalies JSON', 'Експертний JSON аномалій'),
          ),
          value: _expert,
          onChanged: (v) {
            try {
              if (v) {
                _json.text = prettyJson.convert(_data);
              } else {
                final decoded = jsonDecode(_json.text);
                if (decoded is! Json) {
                  throw const FormatException('Expected a JSON object.');
                }
                _data = decoded;
                widget.onChanged(cloneJson(_data));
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
        if (_expert)
          TextField(
            controller: _json,
            minLines: 3,
            maxLines: 8,
            style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
            decoration: InputDecoration(
              labelText: tr('Anomalies · JSON', 'Аномалії · JSON'),
              hintText: '{"null_probability": 0.02}',
              errorText: _error,
            ),
            onChanged: (text) {
              try {
                final decoded = jsonDecode(text);
                if (decoded is Json) {
                  _data = decoded;
                  _error = null;
                  widget.onChanged(cloneJson(_data));
                }
              } catch (_) {}
            },
          )
        else ...[
          Row(
            children: [
              Expanded(
                child: Text(
                  '${tr('Null probability', 'Ймовірність null')}: ${(nullProb * 100).toStringAsFixed(1)}%',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              ),
              Expanded(
                flex: 2,
                child: Slider(
                  value: nullProb.clamp(0.0, 1.0),
                  min: 0.0,
                  max: 1.0,
                  divisions: 100,
                  onChanged: (v) => setState(
                    () => _update(
                      'null_probability',
                      double.parse(v.toStringAsFixed(2)),
                    ),
                  ),
                ),
              ),
            ],
          ),
          Row(
            children: [
              Expanded(
                child: Text(
                  '${tr('Outlier probability', 'Ймовірність викидів')}: ${(outProb * 100).toStringAsFixed(1)}%',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              ),
              Expanded(
                flex: 2,
                child: Slider(
                  value: outProb.clamp(0.0, 0.5),
                  min: 0.0,
                  max: 0.5,
                  divisions: 50,
                  onChanged: (v) => setState(
                    () => _update(
                      'outlier_probability',
                      double.parse(v.toStringAsFixed(2)),
                    ),
                  ),
                ),
              ),
            ],
          ),
          if (outProb > 0)
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: TextFormField(
                key: ValueKey('outlier-factor-$outFactor'),
                initialValue: '$outFactor',
                decoration: InputDecoration(
                  labelText: tr('Outlier factor', 'Коефіцієнт викидів'),
                ),
                keyboardType: const TextInputType.numberWithOptions(
                  decimal: true,
                ),
                onChanged: (v) {
                  final parsed = num.tryParse(v);
                  if (parsed != null && parsed > 0) {
                    _update('outlier_factor', parsed);
                  }
                },
              ),
            ),
          if (widget.availableFields.isNotEmpty) ...[
            DropdownButtonFormField<String>(
              key: ValueKey('null-cond-field-$selectedCondField'),
              initialValue: selectedCondField,
              isExpanded: true,
              decoration: InputDecoration(
                labelText: tr(
                  'MAR/MNAR null condition field (optional)',
                  'Поле умови MAR/MNAR для null (опційно)',
                ),
              ),
              items: [
                DropdownMenuItem<String>(
                  value: '',
                  child: Text(tr('None (MCAR)', 'Немає (MCAR)')),
                ),
                DropdownMenuItem<String>(
                  value: r'$self',
                  child: Text(
                    tr(
                      r'Current column ($self · MNAR)',
                      r'Поточна колонка ($self · MNAR)',
                    ),
                  ),
                ),
                for (final f in widget.availableFields)
                  DropdownMenuItem(value: f, child: Text(f)),
              ],
              onChanged: (v) {
                setState(() {
                  if (v == null || v.isEmpty) {
                    _data.remove('null_condition');
                    _sync();
                  } else {
                    _updateNullCond((cond) => cond['field'] = v);
                  }
                });
              },
            ),
            if (nullCond != null && selectedCondField.isNotEmpty) ...[
              const SizedBox(height: 10),
              Row(
                children: [
                  SizedBox(
                    width: 130,
                    child: DropdownButtonFormField<String>(
                      key: ValueKey('null-cond-op-$selectedCondOp'),
                      initialValue: selectedCondOp,
                      isExpanded: true,
                      decoration: InputDecoration(
                        labelText: tr('Operator', 'Оператор'),
                      ),
                      items: _nullOps.entries
                          .map(
                            (e) => DropdownMenuItem(
                              value: e.key,
                              child: Text(e.value),
                            ),
                          )
                          .toList(),
                      onChanged: (v) {
                        if (v == null) return;
                        setState(() => _updateNullCond((c) => c['op'] = v));
                      },
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: TextFormField(
                      key: ValueKey(
                        'null-cond-val-$selectedCondField-$selectedCondOp',
                      ),
                      initialValue: _formatCondValue(nullCond['value']),
                      decoration: InputDecoration(
                        labelText: selectedCondOp == 'in'
                            ? tr(
                                'Values (comma-separated)',
                                'Значення (через кому)',
                              )
                            : tr('Comparison value', 'Значення порівняння'),
                        hintText: selectedCondOp == 'in'
                            ? 'a, b, c'
                            : '0 or label',
                      ),
                      onChanged: (text) {
                        _updateNullCond(
                          (c) => c['value'] = selectedCondOp == 'in'
                              ? _parseList(text)
                              : _parseScalar(text),
                        );
                      },
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Row(
                children: [
                  Expanded(
                    child: Text(
                      '${tr('Conditional null probability', 'Умовна ймовірність null')}: ${(condProb * 100).toStringAsFixed(0)}%',
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                  Expanded(
                    flex: 2,
                    child: Slider(
                      value: condProb.clamp(0.0, 1.0),
                      min: 0.0,
                      max: 1.0,
                      divisions: 100,
                      onChanged: (v) => setState(
                        () => _updateNullCond(
                          (c) => c['probability'] = double.parse(
                            v.toStringAsFixed(2),
                          ),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ],
        ],
      ],
    );
  }
}

/// Visual splits editor (train/validation/test + group_by) with Expert JSON toggle.
class SplitsEditor extends StatefulWidget {
  const SplitsEditor({
    super.key,
    required this.splits,
    required this.onChanged,
    this.availableFields = const [],
  });
  final Json? splits;
  final ValueChanged<Json?> onChanged;
  final List<String> availableFields;
  @override
  State<SplitsEditor> createState() => _SplitsEditorState();
}

class _SplitsEditorState extends State<SplitsEditor> {
  late Json? _splits = widget.splits == null ? null : cloneJson(widget.splits!);
  late final _json = TextEditingController(text: prettyJson.convert(_splits));
  bool _expert = false;
  String? _error;

  @override
  void dispose() {
    _json.dispose();
    super.dispose();
  }

  void _syncJson() {
    _json.text = prettyJson.convert(_splits);
    widget.onChanged(_splits == null ? null : cloneJson(_splits!));
  }

  @override
  Widget build(BuildContext context) {
    final enabled = _splits != null;
    final train = (_splits?['train'] as num?)?.toDouble() ?? 0.8;
    final val = (_splits?['validation'] as num?)?.toDouble() ?? 0.1;
    final test = (_splits?['test'] as num?)?.toDouble() ?? 0.1;
    final sum = train + val + test;
    final sumOk = (sum - 1.0).abs() <= 0.005;
    final groupBy = _splits?['group_by'] as String?;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(
            tr(
              'Enable train / validation / test splits',
              'Увімкнути спліти train / validation / test',
            ),
          ),
          value: enabled,
          onChanged: (v) => setState(() {
            _splits = v ? {'train': 0.8, 'validation': 0.1, 'test': 0.1} : null;
            _syncJson();
          }),
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          dense: true,
          title: Text(tr('Expert splits JSON', 'Експертний JSON сплітів')),
          value: _expert,
          onChanged: (v) {
            try {
              if (v) {
                _json.text = prettyJson.convert(_splits);
              } else {
                final decoded = jsonDecode(_json.text);
                if (decoded != null && decoded is! Json) {
                  throw const FormatException('Expected an object or null.');
                }
                _splits = decoded as Json?;
                widget.onChanged(_splits == null ? null : cloneJson(_splits!));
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
        if (_expert)
          TextField(
            controller: _json,
            minLines: 3,
            maxLines: 8,
            style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
            decoration: InputDecoration(
              labelText: 'Dataset splits · JSON or null',
              hintText: '{"train": 0.8, "validation": 0.1, "test": 0.1}',
              errorText: _error,
            ),
            onChanged: (text) {
              try {
                final decoded = jsonDecode(text);
                if (decoded == null || decoded is Json) {
                  _splits = decoded as Json?;
                  _error = null;
                  widget.onChanged(
                    _splits == null ? null : cloneJson(_splits!),
                  );
                }
              } catch (_) {}
            },
          )
        else if (enabled) ...[
          for (final (key, label, value) in [
            ('train', 'Train', train),
            ('validation', 'Validation', val),
            ('test', 'Test', test),
          ])
            Row(
              children: [
                SizedBox(
                  width: 90,
                  child: Text(
                    '$label: ${(value * 100).toStringAsFixed(0)}%',
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
                Expanded(
                  child: Slider(
                    value: value.clamp(0.0, 1.0),
                    min: 0.0,
                    max: 1.0,
                    divisions: 100,
                    onChanged: (v) => setState(() {
                      _splits![key] = double.parse(v.toStringAsFixed(2));
                      _syncJson();
                    }),
                  ),
                ),
              ],
            ),
          InfoNote(
            '${tr('Sum', 'Сума')}: ${sum.toStringAsFixed(2)} ${sumOk ? '✓' : tr('(must equal 1.00)', '(має дорівнювати 1.00)')}',
            warning: !sumOk,
          ),
          if (widget.availableFields.isNotEmpty) ...[
            const SizedBox(height: 10),
            DropdownButtonFormField<String>(
              initialValue: widget.availableFields.contains(groupBy)
                  ? groupBy
                  : '',
              isExpanded: true,
              decoration: InputDecoration(
                labelText: tr(
                  'Group by column (optional)',
                  'Групувати за колонкою (group_by, опційно)',
                ),
              ),
              items: [
                DropdownMenuItem(
                  value: '',
                  child: Text(tr('No grouping', 'Без групування')),
                ),
                for (final f in widget.availableFields)
                  DropdownMenuItem(value: f, child: Text(f)),
              ],
              onChanged: (v) => setState(() {
                if (v == null || v.isEmpty) {
                  _splits!.remove('group_by');
                } else {
                  _splits!['group_by'] = v;
                }
                _syncJson();
              }),
            ),
          ],
        ],
      ],
    );
  }
}

/// Compact ER diagram showing tables, primary keys and foreign-key links.
class ErDiagram extends StatelessWidget {
  const ErDiagram({super.key, required this.tables});
  final List<Json> tables;

  @override
  Widget build(BuildContext context) {
    final links =
        <(String child, String fk, String parent, String pk, bool unique)>[];
    for (final t in tables) {
      final tName = t['name'] as String? ?? '';
      for (final f in t['fields'] as List? ?? const []) {
        if (f['generator'] == 'foreign_key') {
          final p = (f['params'] as Json?) ?? {};
          links.add((
            tName,
            f['name'] as String? ?? 'fk',
            p['parent_table'] as String? ?? '?',
            p['parent_field'] as String? ?? 'id',
            p['unique'] == true,
          ));
        }
      }
    }
    if (tables.length <= 1 && links.isEmpty) return const SizedBox.shrink();
    return Container(
      margin: const EdgeInsets.only(top: 14),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: ink,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: stroke),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            tr('SCHEMA RELATIONS (ER)', 'ЗВ’ЯЗКИ СХЕМИ (ER)'),
            style: const TextStyle(
              color: mint,
              fontSize: 10,
              fontWeight: FontWeight.w700,
              letterSpacing: 1.4,
            ),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              for (final t in tables)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 8,
                  ),
                  decoration: BoxDecoration(
                    color: panel,
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: stroke),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '${t['name']} (${compactNumber((t['rows_count'] as num?) ?? 0)})',
                        style: const TextStyle(
                          fontWeight: FontWeight.w600,
                          fontSize: 12,
                        ),
                      ),
                      const SizedBox(height: 4),
                      for (final f in (t['fields'] as List? ?? const []).take(
                        5,
                      ))
                        Text(
                          '${f['primary_key'] == true
                              ? '🔑 '
                              : f['generator'] == 'foreign_key'
                              ? '🔗 '
                              : '· '}${f['name']}',
                          style: TextStyle(
                            fontSize: 11,
                            color: f['primary_key'] == true ? mint : muted,
                          ),
                        ),
                    ],
                  ),
                ),
            ],
          ),
          if (links.isNotEmpty) ...[
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                for (final (child, fk, parent, pk, unique) in links)
                  Chip(
                    visualDensity: VisualDensity.compact,
                    label: Text(
                      '$child.$fk → $parent.$pk (${unique ? '1:1' : '1:N'})',
                      style: const TextStyle(
                        fontFamily: 'monospace',
                        fontSize: 11,
                      ),
                    ),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

/// Diff review dialog for ConfigAssistant schema proposals.
Future<bool> showSchemaDiffDialog(
  BuildContext context, {
  required Json currentSchema,
  required Json proposedSchema,
  int referencesUsed = 0,
}) async {
  final oldLines = prettyJson.convert(currentSchema).split('\n');
  final newLines = prettyJson.convert(proposedSchema).split('\n');
  final oldSet = oldLines.toSet();
  final newSet = newLines.toSet();
  final diffLines = <(String sign, String text)>[];
  for (final line in oldLines) {
    if (!newSet.contains(line)) diffLines.add(('-', line));
  }
  for (final line in newLines) {
    if (!oldSet.contains(line)) {
      diffLines.add(('+', line));
    } else {
      diffLines.add((' ', line));
    }
  }
  return await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text(
            tr(
              'Review assistant schema proposal',
              'Перегляд пропозиції схеми від асистента',
            ),
          ),
          content: SizedBox(
            width: 760,
            height: MediaQuery.sizeOf(context).height * 0.65,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                InfoNote(
                  tr(
                    'Validated by backend ($referencesUsed reference fragments used). Accept to apply or Reject to keep your current schema.',
                    'Перевірено бекендом (використано фрагментів: $referencesUsed). Прийміть або відхиліть зміни.',
                  ),
                ),
                const SizedBox(height: 10),
                Expanded(
                  child: Container(
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: ink,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: stroke),
                    ),
                    child: ListView.builder(
                      itemCount: diffLines.length,
                      itemBuilder: (_, i) {
                        final (sign, text) = diffLines[i];
                        final color = sign == '+'
                            ? mint
                            : sign == '-'
                            ? Colors.redAccent
                            : muted;
                        return Text(
                          '$sign $text',
                          style: TextStyle(
                            fontFamily: 'monospace',
                            fontSize: 12,
                            color: color,
                          ),
                        );
                      },
                    ),
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: Text(tr('Reject', 'Відхилити')),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(tr('Accept changes', 'Прийняти зміни')),
            ),
          ],
        ),
      ) ??
      false;
}
