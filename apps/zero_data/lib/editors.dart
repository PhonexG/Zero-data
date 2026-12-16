import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'catalog.dart';
import 'design.dart';
import 'l10n.dart';
import 'visual_editors.dart';

Json cloneJson(Json value) => jsonDecode(jsonEncode(value)) as Json;

/// A blank structural scaffold, not a domain preset or generated dataset.
Json emptySchema() => {
  'version': 2,
  'project_name': 'dataset',
  'format': 'csv',
  'seed': null,
  'chunk_size': 100000,
  'workers': 0,
  'rows_per_file': 1000000,
  'package': 'files',
  'archive_compression': 'stored',
  'sql_mode': 'copy',
  'gzip': false,
  'global_anomalies': <String, dynamic>{},
  'tables': <Json>[newTable('data')],
  'llm': {
    'temperature': 0.3,
    'max_tokens': 4096,
    'retries': 1,
    'top_k': 4,
    'use_rag': true,
    'source_ids': <String>[],
  },
};

Json newTable(String name) => {
  'name': name,
  'rows_count': 1000,
  'fields': <Json>[
    {
      'name': 'id',
      'type': 'integer',
      'generator': 'sequence',
      'params': <String, dynamic>{},
      'primary_key': true,
      'edge_cases': <String, dynamic>{},
    },
  ],
};

/// Update graph references when a visual name changes, without rewriting arbitrary JSON.
void renameTable(Json config, int index, String name) {
  final table = config['tables'][index] as Json,
      previous = config['tables'][index]['name'];
  table['name'] = name;
  for (final item in config['tables'] as List) {
    for (final field in item['fields'] as List? ?? []) {
      if (field['generator'] == 'foreign_key' &&
          field['params']['parent_table'] == previous) {
        field['params']['parent_table'] = name;
      }
    }
  }
}

void replaceField(
  Json config,
  int tableIndex,
  int fieldIndex,
  Json replacement,
) {
  final table = config['tables'][tableIndex] as Json,
      fields = config['tables'][tableIndex]['fields'] as List;
  final previous = fields[fieldIndex]['name'] as String,
      name = replacement['name'] as String;
  fields[fieldIndex] = replacement;
  if (previous == name) return;
  for (final item in config['tables'] as List) {
    for (final field in item['fields'] as List? ?? []) {
      final params = field['params'] as Json;
      if (field['generator'] == 'foreign_key' &&
          params['parent_table'] == table['name'] &&
          (params['parent_field'] ?? 'id') == previous) {
        params['parent_field'] = name;
      }
      if (identical(item, table) &&
          field['generator'] == 'lookup' &&
          params['source_field'] == previous) {
        params['source_field'] = name;
      }
      if (identical(item, table) && field['generator'] == 'template') {
        params['template'] = (params['template'] as String).replaceAllMapped(
          RegExp('(\\{+)${RegExp.escape(previous)}(?=[:!}])'),
          (m) => m[1]!.length.isOdd ? '${m[1]}$name' : m[0]!,
        );
      }
      if (identical(item, table) &&
          field['generator'] == 'grammar' &&
          params['bindings'] is Json) {
        final bindings = params['bindings'] as Json;
        for (final key in bindings.keys.toList()) {
          if (bindings[key] == previous) bindings[key] = name;
        }
      }
    }
  }
  final correlations = table['correlations'];
  if (correlations is Json && correlations['fields'] is List) {
    correlations['fields'] = [
      for (final field in correlations['fields'] as List)
        field == previous ? name : field,
    ];
  } else {
    final pairs = correlations is List
        ? correlations
        : correlations is Json
        ? correlations['pairs']
        : null;
    if (pairs is List) {
      for (final pair in pairs.whereType<Json>()) {
        for (final key in ['field1', 'field2']) {
          if (pair[key] == previous) pair[key] = name;
        }
      }
    }
  }
  final splits = config['splits'];
  if (splits is Json &&
      splits['group_by'] == previous &&
      (config['tables'] as List).length == 1) {
    splits['group_by'] = name;
  }
}

Future<bool> confirm(BuildContext context, String message) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(tr('Confirm change', 'Підтвердити дію')),
        content: Text(message),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(tr('Cancel', 'Скасувати')),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: Text(tr('Confirm', 'Підтвердити')),
          ),
        ],
      ),
    ) ??
    false;

Future<String?> editText(
  BuildContext context,
  String title,
  String value, {
  String label = 'Value',
}) => showDialog<String>(
  context: context,
  builder: (_) => _TextDialog(title: title, value: value, label: label),
);

class _TextDialog extends StatefulWidget {
  const _TextDialog({
    required this.title,
    required this.value,
    required this.label,
  });
  final String title, value, label;
  @override
  State<_TextDialog> createState() => _TextDialogState();
}

class _TextDialogState extends State<_TextDialog> {
  late final _text = TextEditingController(text: widget.value);
  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.title),
    content: SizedBox(
      width: 440,
      child: TextField(
        controller: _text,
        autofocus: true,
        decoration: InputDecoration(labelText: widget.label),
        onSubmitted: (v) => Navigator.pop(context, v.trim()),
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: Text(tr('Cancel', 'Скасувати')),
      ),
      FilledButton(
        onPressed: () => Navigator.pop(context, _text.text.trim()),
        child: Text(tr('Apply', 'Застосувати')),
      ),
    ],
  );
}

Future<Object?> editJson(
  BuildContext context,
  String title,
  Object? value, {
  bool readOnly = false,
  String? help,
}) => showDialog<Object>(
  context: context,
  builder: (_) =>
      _JsonDialog(title: title, value: value, readOnly: readOnly, help: help),
);

class _JsonDialog extends StatefulWidget {
  const _JsonDialog({
    required this.title,
    required this.value,
    required this.readOnly,
    this.help,
  });
  final String title;
  final Object? value;
  final bool readOnly;
  final String? help;
  @override
  State<_JsonDialog> createState() => _JsonDialogState();
}

class _JsonDialogState extends State<_JsonDialog> {
  late final _text = TextEditingController(
    text: prettyJson.convert(widget.value),
  );
  String? _error;
  bool _copied = false;

  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  Future<void> _copy() async {
    await Clipboard.setData(ClipboardData(text: _text.text));
    if (!mounted) return;
    setState(() => _copied = true);
    Future<void>.delayed(const Duration(seconds: 2), () {
      if (mounted) setState(() => _copied = false);
    });
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Row(
      children: [
        Expanded(child: Text(widget.title, overflow: TextOverflow.ellipsis)),
        IconButton(
          tooltip: tr('Copy JSON', 'Копіювати JSON'),
          onPressed: _copy,
          icon: Icon(
            _copied ? Icons.check : Icons.copy_outlined,
            size: 19,
            color: _copied ? mint : muted,
          ),
        ),
      ],
    ),
    content: SizedBox(
      width: 760,
      height: MediaQuery.sizeOf(context).height * 0.62,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (widget.help != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 14),
              child: InfoNote(widget.help!),
            ),
          Expanded(
            child: TextField(
              controller: _text,
              readOnly: widget.readOnly,
              expands: true,
              minLines: null,
              maxLines: null,
              style: const TextStyle(fontFamily: 'monospace', fontSize: 13),
              decoration: InputDecoration(errorText: _error),
            ),
          ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: Text(
          widget.readOnly ? tr('Close', 'Закрити') : tr('Cancel', 'Скасувати'),
        ),
      ),
      if (!widget.readOnly)
        FilledButton(
          onPressed: () {
            try {
              final value = jsonDecode(_text.text);
              if (value == null) {
                throw const FormatException('Enter a JSON value, not null.');
              }
              Navigator.pop(context, value);
            } on FormatException catch (e) {
              setState(() => _error = e.message);
            }
          },
          child: Text(tr('Apply', 'Застосувати')),
        ),
    ],
  );
}

Future<Json?> editSettings(
  BuildContext context,
  Json config, {
  int initialTab = 0,
  Json health = const {},
  int activeTableIndex = 0,
}) => showDialog<Json>(
  context: context,
  builder: (_) => DatasetSettingsDialog(
    config: config,
    initialTab: initialTab,
    health: health,
    activeTableIndex: activeTableIndex,
  ),
);

/// Unified tabbed dialog for Execution, Splits, Anomalies, Correlations, and AI.
class DatasetSettingsDialog extends StatefulWidget {
  const DatasetSettingsDialog({
    super.key,
    required this.config,
    this.initialTab = 0,
    this.health = const {},
    this.activeTableIndex = 0,
  });

  final Json config;
  final int initialTab;
  final Json health;
  final int activeTableIndex;

  @override
  State<DatasetSettingsDialog> createState() => _DatasetSettingsDialogState();
}

class _DatasetSettingsDialogState extends State<DatasetSettingsDialog>
    with SingleTickerProviderStateMixin {
  late final _config = cloneJson(widget.config);
  late final TabController _tabs = TabController(
    length: 5,
    vsync: this,
    initialIndex: widget.initialTab.clamp(0, 4),
  );
  late bool _pinSeed = _config['seed'] is int;
  late final TextEditingController _seedController = TextEditingController(
    text: _config['seed'] is int ? '${_config['seed']}' : '42',
  );
  late final TextEditingController _chunkController = TextEditingController(
    text: '${_config['chunk_size'] ?? 100000}',
  );
  late int _corrTableIndex = widget.activeTableIndex;
  final _rng = math.Random();
  String? _error;

  @override
  void dispose() {
    _tabs.dispose();
    _seedController.dispose();
    _chunkController.dispose();
    super.dispose();
  }

  List<Json> get _ordinaryTables => [
    for (final t in _config['tables'] as List? ?? const [])
      if (t is Json && t['scenario'] == null) t,
  ];

  List<String> get _allFields => [
    for (final t in _config['tables'] as List? ?? const [])
      for (final f in (t as Json)['fields'] as List? ?? const [])
        if (f is Json && f['name'] is String) f['name'] as String,
  ];

  void _randomizeSeed() {
    final next = _rng.nextInt(999999999) + 1;
    setState(() {
      _pinSeed = true;
      _seedController.text = '$next';
      _config['seed'] = next;
    });
  }

  void _apply() {
    if (!_pinSeed) {
      _config['seed'] = null;
    } else {
      final parsed = int.tryParse(_seedController.text.trim());
      _config['seed'] = parsed;
    }
    final chunk = int.tryParse(_chunkController.text.trim());
    if (chunk != null && chunk > 0) {
      _config['chunk_size'] = chunk;
    }
    Navigator.pop(context, _config);
  }

  Widget _numberField(
    Json object,
    String key,
    String label, {
    bool isInt = false,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: TextFormField(
      initialValue: '${object[key] ?? ''}',
      decoration: InputDecoration(labelText: label),
      keyboardType: TextInputType.numberWithOptions(decimal: !isInt),
      onChanged: (v) {
        final trimmed = v.trim();
        if (trimmed.isEmpty) return;
        final parsed = isInt ? int.tryParse(trimmed) : num.tryParse(trimmed);
        if (parsed != null) object[key] = parsed;
      },
    ),
  );

  Widget _buildExecutionTab() {
    final requested = (_config['workers'] as num?)?.toInt() ?? 0;
    final shard = (_config['rows_per_file'] as num?)?.toInt() ?? 1000000;
    final cpus = (widget.health['cpu_capacity'] as num?)?.toInt();
    final recommended = (widget.health['recommended_workers'] as num?)?.toInt();

    return ListView(
      padding: const EdgeInsets.only(top: 16),
      children: [
        if (cpus != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 14),
            child: InfoNote(
              tr(
                'Detected $cpus CPU threads · recommended $recommended workers.',
                'Виявлено $cpus потоків CPU · рекомендовано $recommended воркерів.',
              ),
            ),
          ),
        Wrap(
          spacing: 12,
          runSpacing: 14,
          children: [
            SizedBox(
              width: 280,
              child: DropdownButtonFormField<int>(
                key: ValueKey('settings-workers-$requested'),
                initialValue: requested,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: tr('Parallel workers', 'Паралельні воркери'),
                ),
                items: [
                  DropdownMenuItem(
                    value: 0,
                    child: Text(
                      tr('Auto · recommended', 'Авто · рекомендовано'),
                    ),
                  ),
                  for (final n in {
                    1,
                    2,
                    4,
                    6,
                    8,
                    12,
                    16,
                    32,
                    64,
                    if (requested > 0) requested,
                  }.toList()..sort())
                    DropdownMenuItem(
                      value: n,
                      child: Text(
                        '$n ${n == 1 ? tr('worker', 'воркер') : tr('workers', 'воркерів')}',
                      ),
                    ),
                ],
                onChanged: (v) => setState(() => _config['workers'] = v ?? 0),
              ),
            ),
            SizedBox(
              width: 280,
              child: DropdownButtonFormField<int>(
                key: ValueKey('settings-shard-$shard'),
                initialValue: shard,
                isExpanded: true,
                decoration: InputDecoration(
                  labelText: tr('Source rows per file', 'Рядків на файл'),
                ),
                items: [
                  DropdownMenuItem(
                    value: 0,
                    child: Text(
                      tr('Auto · optimal chunks', 'Авто · оптимальні файли'),
                    ),
                  ),
                  for (final n in {
                    10000,
                    100000,
                    250000,
                    1000000,
                    10000000,
                    1000000000,
                    if (shard > 0) shard,
                  }.toList()..sort())
                    DropdownMenuItem(
                      value: n,
                      child: Text(
                        '${groupedNumber(n)} ${tr('rows', 'рядків')}',
                      ),
                    ),
                ],
                onChanged: (v) =>
                    setState(() => _config['rows_per_file'] = v ?? 0),
              ),
            ),
            SizedBox(
              width: 280,
              child: DropdownButtonFormField<String>(
                isExpanded: true,
                initialValue: _config['package'] as String? ?? 'files',
                decoration: InputDecoration(
                  labelText: tr('Download delivery', 'Формат доставки'),
                ),
                items: [
                  DropdownMenuItem(
                    value: 'files',
                    child: Text(
                      tr(
                        'Separate files · scalable',
                        'Окремі файли · масштабовано',
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  DropdownMenuItem(
                    value: 'zip',
                    child: Text(
                      tr('One ZIP · convenient', 'Один ZIP · зручно'),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ],
                onChanged: (v) =>
                    setState(() => _config['package'] = v ?? 'files'),
              ),
            ),
            SizedBox(
              width: 280,
              child: TextField(
                controller: _chunkController,
                decoration: InputDecoration(
                  labelText: tr(
                    'Batch chunk size',
                    'Розмір батчу (chunk_size)',
                  ),
                ),
                keyboardType: TextInputType.number,
                onChanged: (v) {
                  final parsed = int.tryParse(v.trim());
                  if (parsed != null && parsed > 0) {
                    _config['chunk_size'] = parsed;
                  }
                },
              ),
            ),
          ],
        ),
        const SizedBox(height: 14),
        const Divider(height: 1),
        const SizedBox(height: 8),
        SwitchListTile(
          key: const ValueKey('settings-pin-seed'),
          contentPadding: EdgeInsets.zero,
          title: Text(
            tr('Pin seed (reproducible)', 'Закріпити seed (відтворюваність)'),
          ),
          subtitle: Text(
            _pinSeed
                ? tr(
                    'Fixed integer seed produces identical rows across runs.',
                    'Фіксований цілий seed дає однакові рядки при повторі.',
                  )
                : tr(
                    'Auto: fresh random seed on each preview and run.',
                    'Авто: новий випадковий seed на кожне прев’ю та генерацію.',
                  ),
            style: const TextStyle(fontSize: 12, color: muted),
          ),
          value: _pinSeed,
          onChanged: (v) {
            setState(() {
              _pinSeed = v;
              if (!v) {
                _config['seed'] = null;
              } else {
                final existing =
                    int.tryParse(_seedController.text.trim()) ?? 42;
                _seedController.text = '$existing';
                _config['seed'] = existing;
              }
            });
          },
        ),
        if (_pinSeed)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Row(
              children: [
                Expanded(
                  child: TextField(
                    key: const ValueKey('settings-seed-input'),
                    controller: _seedController,
                    keyboardType: TextInputType.number,
                    decoration: InputDecoration(
                      labelText: tr('Seed integer', 'Ціле число seed'),
                      hintText: tr('Empty = Auto seed', 'Порожньо = Авто-seed'),
                    ),
                    onChanged: (v) {
                      final trimmed = v.trim();
                      if (trimmed.isEmpty) {
                        _config['seed'] = null;
                      } else {
                        final parsed = int.tryParse(trimmed);
                        if (parsed != null) _config['seed'] = parsed;
                      }
                    },
                  ),
                ),
                const SizedBox(width: 8),
                IconButton.filledTonal(
                  tooltip: tr('Randomize seed', 'Випадковий seed'),
                  onPressed: _randomizeSeed,
                  icon: const Icon(Icons.casino_outlined, size: 20),
                ),
              ],
            ),
          ),
        const Divider(height: 1),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(tr('Gzip data files', 'Стискати файли в Gzip')),
          subtitle: Text(
            tr(
              'Smaller on disk; slightly more CPU work.',
              'Менший розмір на диску; трохи більше роботи CPU.',
            ),
            style: const TextStyle(fontSize: 12, color: muted),
          ),
          value: _config['gzip'] == true,
          onChanged: (v) => setState(() => _config['gzip'] = v),
        ),
        if (_config['package'] == 'zip')
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: DropdownButtonFormField<String>(
              initialValue:
                  _config['archive_compression'] as String? ?? 'stored',
              decoration: InputDecoration(
                labelText: tr('ZIP compression', 'Стиснення ZIP'),
              ),
              items: [
                DropdownMenuItem(
                  value: 'stored',
                  child: Text(
                    tr(
                      'Stored · fast, no second compression',
                      'Stored · швидко, без повторного стиснення',
                    ),
                  ),
                ),
                DropdownMenuItem(
                  value: 'deflate',
                  child: Text(
                    tr(
                      'Deflate · smaller, slower',
                      'Deflate · компактніше, повільніше',
                    ),
                  ),
                ),
              ],
              onChanged: (v) => setState(
                () => _config['archive_compression'] = v ?? 'stored',
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildSplitsTab() {
    return ListView(
      padding: const EdgeInsets.only(top: 16),
      children: [
        SplitsEditor(
          splits: _config['splits'] as Json?,
          availableFields: _allFields,
          onChanged: (v) {
            if (v == null) {
              _config.remove('splits');
            } else {
              _config['splits'] = v;
            }
          },
        ),
        const SizedBox(height: 12),
        InfoNote(
          tr(
            'Fractions must sum to 1. Add group_by to keep matching groups together. SQL/SQLite exports do not support splits.',
            'Сума часток має дорівнювати 1. Додайте group_by, щоб тримати пов’язані групи разом. SQL/SQLite не підтримують спліти.',
          ),
        ),
      ],
    );
  }

  Widget _buildAnomaliesTab() {
    return ListView(
      padding: const EdgeInsets.only(top: 16),
      children: [
        AnomaliesEditor(
          value: (_config['global_anomalies'] as Json?) ?? {},
          availableFields: _allFields,
          onChanged: (v) => _config['global_anomalies'] = v,
          title: tr('Expert anomalies JSON', 'Експертний JSON аномалій'),
        ),
      ],
    );
  }

  List<Json> _parsePairs(Object? raw) {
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

  Widget _buildCorrelationsTab() {
    final tables = _ordinaryTables;
    if (tables.isEmpty) {
      return ListView(
        padding: const EdgeInsets.only(top: 16),
        children: [
          InfoNote(
            tr(
              'Correlations apply to ordinary tables with at least 2 numeric columns.',
              'Кореляції застосовуються до звичайних таблиць із принаймні 2 числовими колонками.',
            ),
          ),
        ],
      );
    }
    if (_corrTableIndex >= tables.length) _corrTableIndex = 0;
    final table = tables[_corrTableIndex];
    final fields = (table['fields'] as List? ?? const []).whereType<Json>();
    final numericFields = [
      for (final f in fields)
        if (f['generator'] is String &&
            generators.any(
              (g) => g.id == f['generator'] && g.category == 'Numbers',
            ))
          f['name'] as String,
    ];
    final pairs = _parsePairs(table['correlations']);

    return ListView(
      padding: const EdgeInsets.only(top: 16),
      children: [
        if (tables.length > 1)
          Padding(
            padding: const EdgeInsets.only(bottom: 12),
            child: DropdownButtonFormField<int>(
              initialValue: _corrTableIndex,
              decoration: InputDecoration(labelText: tr('Table', 'Таблиця')),
              items: [
                for (int i = 0; i < tables.length; i++)
                  DropdownMenuItem(
                    value: i,
                    child: Text('${tables[i]['name']}'),
                  ),
              ],
              onChanged: (v) => setState(() => _corrTableIndex = v ?? 0),
            ),
          ),
        if (numericFields.length < 2)
          InfoNote(
            tr(
              'Table “${table['name']}” has ${numericFields.length} numeric column(s). Add at least 2 numeric columns to configure correlations.',
              'У таблиці «${table['name']}» є ${numericFields.length} числова колонка. Додайте щонайменше 2 числові колонки для кореляцій.',
            ),
          )
        else ...[
          Row(
            children: [
              Expanded(
                child: Text(
                  tr(
                    '${pairs.length} correlation pair(s) on “${table['name']}”',
                    '${pairs.length} пар кореляцій у «${table['name']}»',
                  ),
                  style: const TextStyle(fontSize: 13, color: muted),
                ),
              ),
              OutlinedButton.icon(
                onPressed: () async {
                  final edited = await editCorrelations(
                    context,
                    table['correlations'] ?? [],
                    numericFields,
                  );
                  if (edited != null && mounted) {
                    setState(() => table['correlations'] = edited);
                  }
                },
                icon: const Icon(Icons.hub_outlined, size: 17),
                label: Text(tr('Edit & PSD check', 'Редактор і перевірка PSD')),
              ),
            ],
          ),
          const SizedBox(height: 12),
          if (pairs.isEmpty)
            InfoNote(
              tr(
                'No correlations configured yet. Add a pair below or open the visual editor with live Cholesky PSD validation.',
                'Кореляції ще не налаштовані. Додайте пару нижче або відкрийте візуальний редактор із перевіркою Cholesky PSD.',
              ),
            )
          else
            for (int i = 0; i < pairs.length; i++)
              Card(
                margin: const EdgeInsets.only(bottom: 8),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 8,
                  ),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          '${pairs[i]['field1']} ↔ ${pairs[i]['field2']}',
                          style: const TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      Text(
                        'r = ${(pairs[i]['coefficient'] as num).toStringAsFixed(2)}',
                        style: const TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 12,
                          color: mint,
                        ),
                      ),
                      IconButton(
                        tooltip: tr('Remove pair', 'Видалити пару'),
                        icon: const Icon(Icons.delete_outline, size: 18),
                        onPressed: () => setState(() {
                          pairs.removeAt(i);
                          table['correlations'] = pairs;
                        }),
                      ),
                    ],
                  ),
                ),
              ),
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton.tonalIcon(
              onPressed: () => setState(() {
                pairs.add({
                  'field1': numericFields[0],
                  'field2': numericFields[1],
                  'coefficient': 0.5,
                });
                table['correlations'] = pairs;
              }),
              icon: const Icon(Icons.add, size: 18),
              label: Text(tr('Quick add pair', 'Швидко додати пару')),
            ),
          ),
        ],
      ],
    );
  }

  Widget _buildAiTab() {
    final llm =
        (_config['llm'] as Json?) ??
        (_config['llm'] = <String, dynamic>{
          'temperature': 0.3,
          'max_tokens': 4096,
          'retries': 1,
          'top_k': 4,
          'use_rag': true,
          'source_ids': <String>[],
        });
    return ListView(
      padding: const EdgeInsets.only(top: 16),
      children: [
        _numberField(llm, 'temperature', tr('Temperature', 'Температура')),
        _numberField(
          llm,
          'max_tokens',
          tr('Maximum response tokens', 'Максимум токенів відповіді'),
          isInt: true,
        ),
        _numberField(
          llm,
          'retries',
          tr(
            'Extra repair attempts after invalid schema',
            'Додаткові спроби виправлення схеми',
          ),
          isInt: true,
        ),
        _numberField(
          llm,
          'top_k',
          tr(
            'Retrieved document fragments (top_k)',
            'Фрагментів контексту (top_k)',
          ),
          isInt: true,
        ),
        InfoNote(
          tr(
            'Choose reference documents in the Documents tab. Provider credentials and local LLM models stay on the backend.',
            'Оберіть довідкові документи у вкладці «Документи». Ключі провайдера та локальні LLM залишаються на бекенді.',
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final screen = MediaQuery.sizeOf(context);
    return AlertDialog(
      title: Text(tr('Dataset settings', 'Налаштування датасету')),
      content: SizedBox(
        width: math.min(680, screen.width - 32),
        height: math.min(540, screen.height * 0.68),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TabBar(
              controller: _tabs,
              isScrollable: true,
              tabAlignment: TabAlignment.start,
              tabs: [
                Tab(text: tr('Execution', 'Виконання')),
                Tab(text: tr('Splits', 'Спліти')),
                Tab(text: tr('Anomalies', 'Аномалії')),
                Tab(text: tr('Correlations', 'Кореляції')),
                Tab(text: tr('AI', 'AI')),
              ],
            ),
            Expanded(
              child: TabBarView(
                controller: _tabs,
                children: [
                  _buildExecutionTab(),
                  _buildSplitsTab(),
                  _buildAnomaliesTab(),
                  _buildCorrelationsTab(),
                  _buildAiTab(),
                ],
              ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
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
          onPressed: _apply,
          child: Text(tr('Apply', 'Застосувати')),
        ),
      ],
    );
  }
}

Future<Json?> editSource(
  BuildContext context, {
  String name = '',
  String text = '',
}) => showDialog<Json>(
  context: context,
  builder: (_) => _SourceDialog(name: name, text: text),
);

class _SourceDialog extends StatefulWidget {
  const _SourceDialog({required this.name, required this.text});
  final String name, text;
  @override
  State<_SourceDialog> createState() => _SourceDialogState();
}

class _SourceDialogState extends State<_SourceDialog> {
  late final _name = TextEditingController(text: widget.name),
      _text = TextEditingController(text: widget.text);
  String? _error;
  @override
  void dispose() {
    _name.dispose();
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(tr('Reference document', 'Довідковий документ')),
    content: SizedBox(
      width: 640,
      height: MediaQuery.sizeOf(context).height * 0.6,
      child: Column(
        children: [
          TextField(
            controller: _name,
            maxLength: 120,
            decoration: InputDecoration(
              labelText: tr('Document name', 'Назва документа'),
            ),
          ),
          const SizedBox(height: 12),
          Expanded(
            child: TextField(
              controller: _text,
              expands: true,
              minLines: null,
              maxLines: null,
              decoration: InputDecoration(
                labelText: tr(
                  'Text · up to 500,000 characters',
                  'Текст · до 500 000 символів',
                ),
                errorText: _error,
              ),
            ),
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
          if (_name.text.trim().isEmpty ||
              _text.text.trim().isEmpty ||
              _text.text.length > 500000) {
            setState(
              () => _error = tr(
                'Enter a name and text within the document limit.',
                'Введіть назву та текст у межах ліміту.',
              ),
            );
            return;
          }
          Navigator.pop(context, {
            'name': _name.text.trim(),
            'text': _text.text.trim(),
          });
        },
        child: Text(tr('Save document', 'Зберегти документ')),
      ),
    ],
  );
}

Future<bool?> editConnection(
  BuildContext context,
  ZeroApi api, {
  bool llmConfigured = false,
  Json aiStatus = const {},
  bool connected = false,
}) => showDialog<bool>(
  context: context,
  builder: (_) => _ConnectionDialog(
    api: api,
    llmConfigured: llmConfigured,
    aiStatus: aiStatus,
    connected: connected,
  ),
);

class _ConnectionDialog extends StatefulWidget {
  const _ConnectionDialog({
    required this.api,
    this.llmConfigured = false,
    this.aiStatus = const {},
    this.connected = false,
  });
  final ZeroApi api;
  final bool llmConfigured;
  final Json aiStatus;
  final bool connected;
  @override
  State<_ConnectionDialog> createState() => _ConnectionDialogState();
}

class _ConnectionDialogState extends State<_ConnectionDialog> {
  static const _defaultPresets = [
    'bonsai-8b',
    'bonsai-4b',
    'qwen-3b',
    'qwen3-4b',
  ];

  late final _address = TextEditingController(text: widget.api.baseUrl);
  final _token = TextEditingController();
  String? _error;
  Json? _localAi;
  bool _localBusy = false;
  String? _localError;
  String _selectedPreset = 'bonsai-8b';

  @override
  void initState() {
    super.initState();
    if (widget.connected) {
      _loadLocalAiStatus();
    }
  }

  @override
  void dispose() {
    _address.dispose();
    _token.dispose();
    super.dispose();
  }

  List<String> get _presetIds {
    final raw = _localAi?['presets'];
    if (raw is Map && raw.isNotEmpty) {
      return raw.keys.map((k) => '$k').toList();
    }
    if (raw is List && raw.isNotEmpty) {
      return [
        for (final item in raw)
          if (item is Map && item['id'] is String)
            item['id'] as String
          else if (item is String)
            item,
      ];
    }
    return _defaultPresets;
  }

  String _presetLabel(String id) {
    final raw = _localAi?['presets'];
    if (raw is Map && raw[id] is Map) {
      final info = raw[id] as Map;
      final label = info['label'] ?? info['name'] ?? id;
      final size = info['size_hint'] ?? info['quant'];
      return size != null ? '$label ($size)' : '$label';
    }
    return switch (id) {
      'bonsai-8b' => 'Bonsai-8B · Q1_0_g128 (~1.1 GB, default)',
      'bonsai-4b' => 'Bonsai-4B · Q1_0_g128 (~560 MB)',
      'qwen-3b' => 'Qwen2.5-Coder-3B · Q4_K_M (~1.9 GB)',
      'qwen3-4b' => 'Qwen3-4B · Q4_K_M (~2.5 GB)',
      _ => id,
    };
  }

  Future<void> _loadLocalAiStatus() async {
    setState(() {
      _localBusy = true;
      _localError = null;
    });
    try {
      final status = await widget.api.localAiStatus();
      if (!mounted) return;
      setState(() {
        _localAi = status;
        final active = status['active_preset'] ?? status['default_preset'];
        if (active is String && _presetIds.contains(active)) {
          _selectedPreset = active;
        } else if (!_presetIds.contains(_selectedPreset) &&
            _presetIds.isNotEmpty) {
          _selectedPreset = _presetIds.first;
        }
      });
    } catch (e) {
      if (mounted) setState(() => _localError = '$e');
    } finally {
      if (mounted) setState(() => _localBusy = false);
    }
  }

  Future<void> _startLocalAi() async {
    setState(() {
      _localBusy = true;
      _localError = null;
    });
    try {
      final res = await widget.api.startLocalAi(_selectedPreset);
      if (!mounted) return;
      if (res['presets'] != null || res['running'] != null) {
        setState(() => _localAi = {...?_localAi, ...res});
      }
      await _loadLocalAiStatus();
    } catch (e) {
      if (mounted) {
        setState(() {
          _localError = '$e';
          _localBusy = false;
        });
      }
    }
  }

  Future<void> _stopLocalAi() async {
    setState(() {
      _localBusy = true;
      _localError = null;
    });
    try {
      await widget.api.stopLocalAi();
      if (!mounted) return;
      await _loadLocalAiStatus();
    } catch (e) {
      if (mounted) {
        setState(() {
          _localError = '$e';
          _localBusy = false;
        });
      }
    }
  }

  Widget _localAiCard() {
    final running = _localAi?['running'] == true;
    final activePreset = _localAi?['active_preset'] as String?;
    final binaryFound =
        _localAi?['binary_available'] ?? _localAi?['llama_server_available'];
    final installed = _localAi?['installed_models'] is List
        ? List<String>.from(
            (_localAi!['installed_models'] as List).map((e) => '$e'),
          )
        : _localAi?['installed'] is Map
        ? (_localAi!['installed'] as Map).entries
              .where((e) => e.value == true)
              .map((e) => '${e.key}')
              .toList()
        : const <String>[];
    final presets = _presetIds;
    final currentPreset = presets.contains(_selectedPreset)
        ? _selectedPreset
        : presets.first;

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: ink,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: running ? mint.withValues(alpha: 0.5) : stroke,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(
                Icons.memory_outlined,
                size: 18,
                color: running ? mint : muted,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  tr(
                    'Local Lightweight AI (Bonsai-8B / Qwen)',
                    'Локальний легкий AI (Bonsai-8B / Qwen)',
                  ),
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: (running ? mint : muted).withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(6),
                ),
                child: Text(
                  running
                      ? tr('Running', 'Запущено')
                      : tr('Idle (0 RAM)', 'Зупинено (0 RAM)'),
                  style: TextStyle(
                    fontSize: 11,
                    color: running ? mint : muted,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          DropdownButtonFormField<String>(
            key: ValueKey('local-preset-$currentPreset'),
            initialValue: currentPreset,
            isExpanded: true,
            decoration: InputDecoration(
              labelText: tr('Model preset', 'Пресет моделі'),
            ),
            items: [
              for (final id in presets)
                DropdownMenuItem(
                  value: id,
                  child: Text(
                    _presetLabel(id),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
            ],
            onChanged: _localBusy
                ? null
                : (v) {
                    if (v != null) setState(() => _selectedPreset = v);
                  },
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              FilledButton.tonalIcon(
                onPressed: _localBusy ? null : _startLocalAi,
                icon: _localBusy
                    ? const SizedBox(
                        width: 14,
                        height: 14,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.play_arrow, size: 17),
                label: Text(tr('Start', 'Запустити')),
              ),
              OutlinedButton.icon(
                onPressed: _localBusy || !running ? null : _stopLocalAi,
                icon: const Icon(Icons.stop, size: 17),
                label: Text(tr('Stop', 'Зупинити')),
              ),
              if (activePreset != null && running)
                Text(
                  activePreset,
                  style: const TextStyle(fontSize: 11, color: mint),
                ),
            ],
          ),
          if (binaryFound == false ||
              installed.isEmpty && _localAi != null) ...[
            const SizedBox(height: 8),
            Text(
              tr(
                'Run `./zero-data ai-setup $currentPreset` to install the model locally.',
                'Виконайте `./zero-data ai-setup $currentPreset`, щоб встановити модель локально.',
              ),
              style: const TextStyle(
                fontSize: 11,
                fontFamily: 'monospace',
                color: muted,
              ),
            ),
          ],
          if (_localError != null) ...[
            const SizedBox(height: 8),
            Text(
              _localError!,
              style: TextStyle(
                fontSize: 11,
                color: Theme.of(context).colorScheme.error,
              ),
            ),
          ],
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(tr('Backend & Local AI', 'Бекенд та локальний AI')),
    content: SizedBox(
      width: 500,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: _address,
              decoration: InputDecoration(
                labelText: tr('Backend URL', 'URL бекенду'),
              ),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: _token,
              obscureText: true,
              enableSuggestions: false,
              autocorrect: false,
              decoration: InputDecoration(
                labelText: tr(
                  'API access token (optional)',
                  'Токен доступу API (опційно)',
                ),
              ),
            ),
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerLeft,
              child: Text(
                widget.llmConfigured
                    ? '${tr('Config assistant', 'AI-помічник')}: ${widget.aiStatus['model'] ?? 'LLM'} (${widget.aiStatus['status'] ?? 'ready'})'
                    : tr(
                        'Config assistant: not configured · Data generation is 100% offline on CPU.',
                        'AI-помічник: не налаштовано · Генерація даних працює 100% офлайн на CPU.',
                      ),
                style: const TextStyle(color: muted, fontSize: 12),
              ),
            ),
            if (widget.connected) ...[
              const SizedBox(height: 14),
              _localAiCard(),
            ],
            const SizedBox(height: 12),
            InfoNote(
              tr(
                'Tokens stay in memory and never enter your schema. External providers are configured via server-side ZDG_LLM_* variables.',
                'Токени зберігаються лише в пам’яті й не потрапляють у схему. Зовнішні провайдери налаштовуються через ZDG_LLM_* на сервері.',
              ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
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
      FilledButton(
        onPressed: () {
          try {
            widget.api.configure(_address.text, _token.text);
            Navigator.pop(context, true);
          } on ApiException catch (e) {
            setState(() => _error = e.message);
          }
        },
        child: Text(tr('Connect', 'Підключити')),
      ),
    ],
  );
}
