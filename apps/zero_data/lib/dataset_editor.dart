import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'api.dart';
import 'catalog.dart';
import 'design.dart';
import 'editors.dart';
import 'field_editor.dart';
import 'l10n.dart';
import 'visual_editors.dart';

class OutputPicker extends StatelessWidget {
  const OutputPicker({
    super.key,
    required this.config,
    required this.onChanged,
    this.modeSwitcher,
  });
  final Json config;
  final ValueChanged<Json> onChanged;
  final Widget? modeSwitcher;

  static const _popularIds = ['csv', 'jsonl', 'parquet', 'sql', 'bson'];

  void _format(String value) {
    final next = cloneJson(config)..['format'] = value;
    if (value == 'sql' || value == 'sqlite') next.remove('splits');
    onChanged(next);
  }

  @override
  Widget build(BuildContext context) {
    final format = config['format'] as String? ?? 'csv';
    final fmtInfo = exportFormats.firstWhere(
      (f) => f.id == format,
      orElse: () => exportFormats.first,
    );
    final popular = [
      for (final id in _popularIds) exportFormats.firstWhere((f) => f.id == id),
    ];
    final otherFormats = [
      for (final f in exportFormats)
        if (!_popularIds.contains(f.id)) f,
    ];
    final isOtherSelected = otherFormats.any((f) => f.id == format);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 10,
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Wrap(
              spacing: 8,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Text(
                  tr('Format:', 'Формат:'),
                  style: const TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: muted,
                  ),
                ),
                for (final f in popular)
                  ChoiceChip(
                    key: ValueKey('format-${f.id}'),
                    label: Text(f.label),
                    tooltip: f.detail,
                    selected: format == f.id,
                    onSelected: (_) => _format(f.id),
                  ),
                PopupMenuButton<String>(
                  key: const ValueKey('format-more'),
                  tooltip: tr('More export formats', 'Інші формати експорту'),
                  onSelected: _format,
                  itemBuilder: (_) => [
                    for (final f in otherFormats)
                      PopupMenuItem(
                        value: f.id,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              '${f.label} · ${f.category}',
                              style: TextStyle(
                                fontWeight: f.id == format
                                    ? FontWeight.w700
                                    : FontWeight.w500,
                                color: f.id == format ? mint : null,
                              ),
                            ),
                            Text(
                              f.detail,
                              style: const TextStyle(
                                fontSize: 11,
                                color: muted,
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 12,
                      vertical: 8,
                    ),
                    decoration: BoxDecoration(
                      color: isOtherSelected
                          ? mint.withValues(alpha: 0.14)
                          : panel,
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(
                        color: isOtherSelected ? mint : stroke,
                      ),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          isOtherSelected
                              ? fmtInfo.label
                              : tr(
                                  'More (${otherFormats.length})',
                                  'Інші (${otherFormats.length})',
                                ),
                          style: TextStyle(
                            fontSize: 13,
                            color: isOtherSelected ? mint : null,
                            fontWeight: isOtherSelected
                                ? FontWeight.w600
                                : FontWeight.w400,
                          ),
                        ),
                        const SizedBox(width: 4),
                        Icon(
                          Icons.arrow_drop_down,
                          size: 18,
                          color: isOtherSelected ? mint : muted,
                        ),
                      ],
                    ),
                  ),
                ),
                HelpTip('${fmtInfo.label}: ${fmtInfo.detail}'),
              ],
            ),
            ?modeSwitcher,
          ],
        ),
        if (format == 'sql')
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                SizedBox(
                  width: 240,
                  child: DropdownButtonFormField<String>(
                    initialValue:
                        config['sql_dialect'] as String? ?? 'postgres',
                    decoration: InputDecoration(
                      labelText: tr('SQL dialect', 'Діалект SQL'),
                    ),
                    items: const [
                      DropdownMenuItem(
                        value: 'postgres',
                        child: Text('PostgreSQL'),
                      ),
                      DropdownMenuItem(value: 'mysql', child: Text('MySQL')),
                      DropdownMenuItem(value: 'sqlite', child: Text('SQLite')),
                    ],
                    onChanged: (v) =>
                        onChanged(cloneJson(config)..['sql_dialect'] = v),
                  ),
                ),
                SizedBox(
                  width: 300,
                  child: DropdownButtonFormField<String>(
                    isExpanded: true,
                    initialValue: config['sql_mode'] as String? ?? 'copy',
                    decoration: const InputDecoration(
                      labelText: 'SQL import style',
                    ),
                    items: const [
                      DropdownMenuItem(
                        value: 'copy',
                        child: Text('COPY · fast bulk import'),
                      ),
                      DropdownMenuItem(
                        value: 'insert',
                        child: Text('INSERT · portable batched statements'),
                      ),
                    ],
                    onChanged: (v) =>
                        onChanged(cloneJson(config)..['sql_mode'] = v),
                  ),
                ),
              ],
            ),
          ),
        if (format == 'custom_text')
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: TextFormField(
              initialValue: config['custom_template'] as String? ?? '{id}',
              decoration: InputDecoration(
                labelText: tr(
                  'Custom row template',
                  'Шаблон рядка (custom_template)',
                ),
              ),
              onChanged: (v) => config['custom_template'] = v,
            ),
          ),
      ],
    );
  }
}

class SchemaPanel extends StatefulWidget {
  const SchemaPanel({
    super.key,
    required this.config,
    required this.onChanged,
    this.fieldErrors = const {},
    this.onInPlaceEdit,
  });
  final Json config;
  final ValueChanged<Json> onChanged;
  final Map<String, String> fieldErrors;
  final VoidCallback? onInPlaceEdit;
  @override
  State<SchemaPanel> createState() => _SchemaPanelState();
}

class _SchemaPanelState extends State<SchemaPanel> {
  int _selected = 0, _tableRevision = 0;
  List<Json> get _tables => List<Json>.from(
    (widget.config['tables'] as List).where((t) => t['scenario'] == null),
  );
  void _change(void Function(Json) update) {
    final config = cloneJson(widget.config);
    final scenarioTables = (config['tables'] as List)
        .where((t) => t['scenario'] != null)
        .toList();
    config['tables'] = (config['tables'] as List)
        .where((t) => t['scenario'] == null)
        .toList();
    update(config);
    (config['tables'] as List).addAll(scenarioTables);
    widget.onChanged(config);
  }

  void _tableChange(void Function(Json) update) =>
      _change((config) => update(config['tables'][_selected] as Json));

  Future<void> _addTable() async {
    final name = await editText(
      context,
      'Add a table',
      'table_${_tables.length + 1}',
      label: 'Table name',
    );
    if (name == null || name.isEmpty || !mounted) return;
    if ((widget.config['tables'] as List).any((t) => t['name'] == name)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('That table name is already in use.')),
      );
      return;
    }
    final index = _tables.length;
    _change((config) => (config['tables'] as List).add(newTable(name)));
    setState(() {
      _selected = index;
      _tableRevision++;
    });
  }

  Future<void> _editField([int? index, String? initialGenerator]) async {
    final fields = List<Json>.from(_tables[_selected]['fields'] as List);
    final replacement = await editField(
      context,
      field: index == null ? null : fields[index],
      existingNames: {
        for (int i = 0; i < fields.length; i++)
          if (i != index) fields[i]['name'] as String,
      },
      earlierFields: index == null ? fields : fields.take(index).toList(),
      tables: _tables,
      initialGenerator: initialGenerator,
      rulePacks: widget.config['rule_packs'] as Json? ?? {},
    );
    if (replacement == null || !mounted) return;
    _change((config) {
      if (index == null) {
        (config['tables'][_selected]['fields'] as List).add(replacement);
      } else {
        replaceField(config, _selected, index, replacement);
      }
    });
  }

  Future<void> _rename() async {
    final name = await editText(
      context,
      'Rename table',
      _tables[_selected]['name'] as String,
    );
    if (name == null || name.isEmpty || !mounted) return;
    if ((widget.config['tables'] as List).any(
      (t) => t['name'] == name && t['name'] != _tables[_selected]['name'],
    )) {
      return;
    }
    _change((config) => renameTable(config, _selected, name));
  }

  @override
  Widget build(BuildContext context) {
    if (_tables.isEmpty) {
      return SectionCard(
        child: OutlinedButton.icon(
          onPressed: _addTable,
          icon: const Icon(Icons.add),
          label: const Text('Add ordinary data table'),
        ),
      );
    }
    if (_selected >= _tables.length) _selected = 0;
    final table = _tables[_selected],
        fields = List<Json>.from(_tables[_selected]['fields'] as List);
    final corrCount = (table['correlations'] as List?)?.length ?? 0;
    return SectionCard(
      padding: 18,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 8,
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  for (int i = 0; i < _tables.length; i++)
                    ChoiceChip(
                      label: Text(_tables[i]['name'] as String),
                      selected: _selected == i,
                      onSelected: (_) => setState(() {
                        _selected = i;
                        _tableRevision++;
                      }),
                    ),
                  IconButton(
                    tooltip: tr('Add table', 'Додати таблицю'),
                    onPressed: _tables.length < 32 ? _addTable : null,
                    icon: const Icon(Icons.add_circle_outline, color: mint),
                  ),
                  HelpTip(
                    tr(
                      'Define tables, columns and row counts. Click any column to edit its generator.',
                      'Визначте таблиці, колонки та кількість рядків. Натисніть на колонку для редагування.',
                    ),
                  ),
                ],
              ),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  SizedBox(
                    width: 150,
                    child: TextFormField(
                      key: ValueKey('rows-$_tableRevision'),
                      initialValue: '${table['rows_count']}',
                      keyboardType: TextInputType.number,
                      decoration: InputDecoration(
                        labelText: tr('Rows', 'Рядків'),
                      ),
                      onChanged: (v) {
                        final parsed = int.tryParse(v.replaceAll(',', '')) ?? v;
                        final tables = (widget.config['tables'] as List)
                            .where((t) => t['scenario'] == null)
                            .toList();
                        if (_selected < tables.length) {
                          (tables[_selected] as Json)['rows_count'] = parsed;
                          widget.onInPlaceEdit?.call();
                        }
                      },
                    ),
                  ),
                  for (final n in [1000, 100000, 1000000, 1000000000])
                    ActionChip(
                      label: Text(
                        compactNumber(n),
                        style: const TextStyle(fontSize: 12),
                      ),
                      onPressed: () {
                        _tableChange((t) => t['rows_count'] = n);
                        setState(() => _tableRevision++);
                      },
                    ),
                  PopupMenuButton<String>(
                    tooltip: tr('Table actions', 'Дії з таблицею'),
                    icon: const Icon(Icons.more_horiz, size: 20),
                    onSelected: (action) async {
                      if (action == 'rename') {
                        await _rename();
                      } else if (action == 'delete' &&
                          await confirm(
                            context,
                            'Remove this table and its columns?',
                          ) &&
                          mounted) {
                        _change(
                          (c) => (c['tables'] as List).removeAt(_selected),
                        );
                        setState(() {
                          _selected = 0;
                          _tableRevision++;
                        });
                      }
                    },
                    itemBuilder: (_) => [
                      PopupMenuItem(
                        value: 'rename',
                        child: Text(tr('Rename table', 'Перейменувати')),
                      ),
                      if (_tables.length > 1)
                        PopupMenuItem(
                          value: 'delete',
                          child: Text(tr('Remove table', 'Видалити таблицю')),
                        ),
                    ],
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 16),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            decoration: BoxDecoration(
              color: ink,
              borderRadius: BorderRadius.circular(8),
            ),
            child: const Row(
              children: [
                Expanded(
                  flex: 3,
                  child: Text(
                    'COLUMN',
                    style: TextStyle(
                      color: muted,
                      fontSize: 10,
                      letterSpacing: 1.2,
                    ),
                  ),
                ),
                Expanded(
                  flex: 5,
                  child: Text(
                    'HOW VALUES ARE GENERATED',
                    style: TextStyle(
                      color: muted,
                      fontSize: 10,
                      letterSpacing: 1.2,
                    ),
                  ),
                ),
                SizedBox(width: 52),
              ],
            ),
          ),
          const SizedBox(height: 6),
          if (fields.length > 25)
            SizedBox(
              height: 480,
              child: ListView.builder(
                itemCount: fields.length,
                itemBuilder: (_, i) => _fieldRow(
                  fields[i],
                  i,
                  fields.length,
                  table['name'] as String,
                ),
              ),
            )
          else
            ListView.builder(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              itemCount: fields.length,
              itemBuilder: (_, i) => _fieldRow(
                fields[i],
                i,
                fields.length,
                table['name'] as String,
              ),
            ),
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  FilledButton.tonalIcon(
                    onPressed: fields.length < 128 ? () => _editField() : null,
                    icon: const Icon(Icons.add, size: 18),
                    label: Text(tr('Add column', 'Додати колонку')),
                  ),
                  PopupMenuButton<String>(
                    tooltip: tr('Quick presets', 'Швидкі пресети'),
                    enabled: fields.length < 128,
                    onSelected: (gen) => _editField(null, gen),
                    itemBuilder: (_) => [
                      PopupMenuItem(
                        value: 'text',
                        child: Text(tr('Text / pattern', 'Текст / патерн')),
                      ),
                      PopupMenuItem(
                        value: 'choice',
                        child: Text(tr('Categories', 'Категорії')),
                      ),
                      PopupMenuItem(
                        value: 'template',
                        child: Text(tr('Template', 'Шаблон')),
                      ),
                      PopupMenuItem(
                        value: 'foreign_key',
                        child: Text(tr('Foreign key', 'Зовнішній ключ')),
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
                            tr('Presets', 'Пресети'),
                            style: const TextStyle(fontSize: 13),
                          ),
                          const SizedBox(width: 4),
                          const Icon(Icons.arrow_drop_down, size: 18),
                        ],
                      ),
                    ),
                  ),
                ],
              ),
              OutlinedButton.icon(
                onPressed: () async {
                  final numericFields = [
                    for (final f in fields)
                      if (generatorInfo(f['generator'] as String).category ==
                          'Numbers')
                        f['name'] as String,
                  ];
                  final value = await editCorrelations(
                    context,
                    table['correlations'] ?? [],
                    numericFields,
                  );
                  if (value != null && mounted) {
                    _tableChange((t) => t['correlations'] = value);
                  }
                },
                icon: const Icon(Icons.hub_outlined, size: 17),
                label: Text(
                  corrCount > 0
                      ? '${tr('Correlations', 'Кореляції')} ($corrCount)'
                      : tr('Correlations', 'Кореляції'),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          ErDiagram(tables: _tables),
        ],
      ),
    );
  }

  Widget _fieldRow(Json field, int index, int count, String tableName) {
    final info = generatorInfo(field['generator'] as String);
    final fieldName = field['name'] as String;
    final inlineError =
        widget.fieldErrors['$tableName.$fieldName'] ??
        widget.fieldErrors[fieldName];
    return LayoutBuilder(
      builder: (context, box) => Material(
        color: inlineError != null
            ? Colors.redAccent.withValues(alpha: 0.08)
            : Colors.transparent,
        shape: inlineError != null
            ? RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(10),
                side: BorderSide(
                  color: Colors.redAccent.withValues(alpha: 0.65),
                ),
              )
            : null,
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: () => _editField(index),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 13),
            child: Row(
              children: [
                Expanded(
                  flex: 3,
                  child: Row(
                    children: [
                      Container(
                        width: 32,
                        height: 32,
                        decoration: BoxDecoration(
                          color: mint.withValues(alpha: 0.08),
                          borderRadius: BorderRadius.circular(8),
                        ),
                        child: Icon(
                          field['primary_key'] == true ? Icons.key : info.icon,
                          size: 16,
                          color: mint,
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              field['name'] as String,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                                fontSize: 13,
                              ),
                              overflow: TextOverflow.ellipsis,
                            ),
                            if (box.maxWidth < 600)
                              Text(
                                fieldSummary(field),
                                style: const TextStyle(
                                  color: muted,
                                  fontSize: 11,
                                ),
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                              ),
                            if (inlineError != null)
                              Text(
                                inlineError,
                                style: const TextStyle(
                                  color: Colors.redAccent,
                                  fontSize: 11,
                                ),
                              ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                if (box.maxWidth >= 600)
                  Expanded(
                    flex: 5,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          fieldSummary(field),
                          style: const TextStyle(fontSize: 13),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                        Text(
                          '${typeLabels[field['type']] ?? 'Text'}${field['primary_key'] == true ? ' · primary key' : ''}',
                          style: const TextStyle(color: muted, fontSize: 11),
                        ),
                        if (inlineError != null)
                          Text(
                            inlineError,
                            style: const TextStyle(
                              color: Colors.redAccent,
                              fontSize: 11,
                            ),
                          ),
                      ],
                    ),
                  ),
                SizedBox(
                  width: 52,
                  child: PopupMenuButton<String>(
                    tooltip: 'Column actions',
                    icon: const Icon(Icons.more_horiz, size: 20, color: muted),
                    itemBuilder: (_) => [
                      const PopupMenuItem(
                        value: 'edit',
                        child: Text('Edit column'),
                      ),
                      if (index > 0)
                        const PopupMenuItem(
                          value: 'up',
                          child: Text('Move up'),
                        ),
                      if (index < count - 1)
                        const PopupMenuItem(
                          value: 'down',
                          child: Text('Move down'),
                        ),
                      if (count > 1)
                        const PopupMenuItem(
                          value: 'delete',
                          child: Text('Remove column'),
                        ),
                    ],
                    onSelected: (action) {
                      if (action == 'edit') {
                        _editField(index);
                      } else {
                        _tableChange((t) {
                          final fields = t['fields'] as List;
                          if (action == 'delete') {
                            fields.removeAt(index);
                          } else {
                            fields.insert(
                              action == 'up' ? index - 1 : index + 1,
                              fields.removeAt(index),
                            );
                          }
                        });
                      }
                    },
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class ExecutionPanel extends StatefulWidget {
  const ExecutionPanel({
    super.key,
    required this.config,
    required this.health,
    required this.onChanged,
    this.benchmark,
    this.onBenchmark,
    this.busy = false,
    this.execution = const {},
    this.scenarioPlans = const {},
  });
  final Json config, health;
  final Json? benchmark;
  final ValueChanged<Json> onChanged;
  final VoidCallback? onBenchmark;
  final bool busy;
  final Json execution, scenarioPlans;

  @override
  State<ExecutionPanel> createState() => _ExecutionPanelState();
}

class _ExecutionPanelState extends State<ExecutionPanel> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final config = widget.config;
    final health = widget.health;
    final tables = List<Json>.from(config['tables'] as List).map((table) {
      if (table['scenario'] == null ||
          widget.scenarioPlans[table['name']] is! Json) {
        return table;
      }
      return {
        ...table,
        'rows_count': widget.scenarioPlans[table['name']]['rows'],
      };
    }).toList();
    final cpus = (health['cpu_capacity'] as num?)?.toInt() ?? 1;
    final recommended =
        (health['recommended_workers'] as num?)?.toInt() ?? cpus;
    final requested = (config['workers'] as num?)?.toInt() ?? 0;
    final shard = (config['rows_per_file'] as num?)?.toInt() ?? 1000000;
    final total = tables.fold<int>(
      0,
      (sum, t) => sum + ((t['rows_count'] as num?)?.toInt() ?? 0),
    );
    final effectiveRecommended = requested == 0 ? recommended : requested;
    int tableParts(Json t) {
      final rows = (t['rows_count'] as num?)?.toInt() ?? 1;
      if (shard == 0) {
        return rows < 50000 && t['scenario'] == null
            ? 1
            : math.min(rows, math.max(1, effectiveRecommended * 4));
      }
      return math.max(1, (rows / math.max(1, shard)).ceil());
    }

    final parts = tables.fold<int>(0, (sum, t) => sum + tableParts(t));
    final workers = tables.fold<int>(
      1,
      (n, t) => math.max(n, math.min(effectiveRecommended, tableParts(t))),
    );
    final effectiveWorkers =
        widget.execution['effective_workers'] as int? ?? workers;
    final hasUnplanned = tables.any(
      (t) => t['scenario'] != null && t['rows_count'] is! num,
    );
    final splitCount = config['splits'] is Map
        ? (config['splits'] as Map).entries
              .where(
                (e) =>
                    ['train', 'validation', 'test'].contains(e.key) &&
                    e.value is num &&
                    e.value > 0,
              )
              .length
        : 1;
    final fileCount = parts * math.max(splitCount, 1);
    final delivery = config['package'] == 'zip'
        ? 'ZIP'
        : tr('separate files', 'окремі файли');
    void set(String key, dynamic value) =>
        widget.onChanged(cloneJson(config)..[key] = value);

    return SectionCard(
      padding: 16,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 10,
            runSpacing: 8,
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              InkWell(
                borderRadius: BorderRadius.circular(8),
                onTap: () => setState(() => _expanded = !_expanded),
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 4),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        _expanded ? Icons.expand_less : Icons.expand_more,
                        size: 20,
                        color: muted,
                      ),
                      const SizedBox(width: 6),
                      Flexible(
                        child: Text(
                          '${tr('Execution', 'Виконання')}: ${requested == 0 ? tr('Auto', 'Авто') : '$requested'} ($effectiveWorkers ${effectiveWorkers == 1 ? tr('worker', 'потік') : tr('workers', 'потоків')} · $fileCount ${tr('files', 'файлів')} · $delivery)',
                          style: const TextStyle(fontSize: 13),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  OutlinedButton.icon(
                    onPressed: widget.busy ? null : widget.onBenchmark,
                    icon: const Icon(Icons.speed, size: 17),
                    label: Text(tr('Run sample', 'Тест швидкості')),
                  ),
                  TextButton(
                    onPressed: () => setState(() => _expanded = !_expanded),
                    child: Text(
                      _expanded
                          ? tr('Hide', 'Згорнути')
                          : tr('Configure', 'Налаштувати'),
                    ),
                  ),
                ],
              ),
            ],
          ),
          if (total >= 10000000) ...[
            const SizedBox(height: 10),
            const InfoNote(
              'Large run: verify free disk space first. Prefer separate files for faster streaming downloads.',
              warning: true,
            ),
          ],
          for (final table in widget.execution['tables'] as List? ?? [])
            if (table['procedural'] == true)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: InfoNote(
                  '${table['table']}: ${table['batch_rows']} records/batch · ${table['workers']} shard workers. After writing: ${table['audit']}. Audit takes additional time and temporary disk space.',
                ),
              ),
          if (widget.benchmark != null && widget.benchmark!.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: InfoNote(
                'Measured ${groupedNumber(widget.benchmark!['sample_rows'] as num)} rows in ${durationLabel(widget.benchmark!['seconds'] as num)} · ${groupedNumber(widget.benchmark!['rows_per_second'] as num)} rows/s. Rough full-run estimate: ${durationLabel(widget.benchmark!['estimated_generation_seconds'] as num)}, ${byteSize(widget.benchmark!['estimated_data_bytes'] as num)} of data.',
              ),
            ),
          if (_expanded) ...[
            const SizedBox(height: 16),
            Wrap(
              spacing: 12,
              runSpacing: 14,
              children: [
                SizedBox(
                  width: 230,
                  child: DropdownButtonFormField<int>(
                    key: ValueKey('workers-$requested'),
                    initialValue: requested,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Parallel workers',
                    ),
                    items: [
                      const DropdownMenuItem(
                        value: 0,
                        child: Text('Auto · recommended'),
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
                          child: Text('$n ${n == 1 ? 'worker' : 'workers'}'),
                        ),
                    ],
                    onChanged: (v) => set('workers', v),
                  ),
                ),
                SizedBox(
                  width: 220,
                  child: DropdownButtonFormField<int>(
                    key: ValueKey('shard-$shard'),
                    initialValue: shard,
                    isExpanded: true,
                    decoration: const InputDecoration(
                      labelText: 'Source rows per file',
                    ),
                    items: [
                      const DropdownMenuItem(
                        value: 0,
                        child: Text('Auto · optimal chunks'),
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
                          child: Text('${groupedNumber(n)} rows'),
                        ),
                    ],
                    onChanged: (v) => set('rows_per_file', v),
                  ),
                ),
                SizedBox(
                  width: 210,
                  child: DropdownButtonFormField<String>(
                    isExpanded: true,
                    initialValue: config['package'] as String? ?? 'files',
                    decoration: const InputDecoration(
                      labelText: 'Download delivery',
                    ),
                    items: const [
                      DropdownMenuItem(
                        value: 'files',
                        child: Text(
                          'Separate files · scalable',
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      DropdownMenuItem(
                        value: 'zip',
                        child: Text(
                          'One ZIP · convenient',
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ],
                    onChanged: (v) => set('package', v),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 18,
              runSpacing: 10,
              children: [
                _stat(
                  hasUnplanned
                      ? 'Preview to plan records'
                      : '${compactNumber(total)} rows',
                  Icons.table_rows_outlined,
                ),
                _stat(
                  '$effectiveWorkers active ${effectiveWorkers == 1 ? 'worker' : 'workers'}',
                  Icons.memory,
                ),
                _stat('$fileCount data files', Icons.folder_outlined),
                _stat('$cpus CPU threads available', Icons.speed),
              ],
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                SizedBox(
                  width: 220,
                  child: TextFormField(
                    initialValue: '${config['chunk_size'] ?? 100000}',
                    decoration: const InputDecoration(
                      labelText: 'Maximum rows per batch',
                    ),
                    keyboardType: TextInputType.number,
                    onChanged: (v) => set('chunk_size', int.tryParse(v) ?? v),
                  ),
                ),
                SizedBox(
                  width: 160,
                  child: TextFormField(
                    initialValue: '${config['seed'] ?? 42}',
                    decoration: const InputDecoration(labelText: 'Random seed'),
                    keyboardType: TextInputType.number,
                    onChanged: (v) => set('seed', int.tryParse(v) ?? v),
                  ),
                ),
              ],
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Gzip data files'),
              subtitle: const Text('Smaller on disk; more CPU work.'),
              value: config['gzip'] == true,
              onChanged: (v) => set('gzip', v),
            ),
            if (config['package'] == 'zip')
              DropdownButtonFormField<String>(
                initialValue:
                    config['archive_compression'] as String? ?? 'stored',
                decoration: const InputDecoration(labelText: 'ZIP compression'),
                items: const [
                  DropdownMenuItem(
                    value: 'stored',
                    child: Text('Stored · fast, no second compression'),
                  ),
                  DropdownMenuItem(
                    value: 'deflate',
                    child: Text('Deflate · smaller, slower'),
                  ),
                ],
                onChanged: (v) => set('archive_compression', v),
              ),
          ],
        ],
      ),
    );
  }

  Widget _stat(String text, IconData icon) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      Icon(icon, size: 16, color: mint),
      const SizedBox(width: 7),
      Text(text, style: const TextStyle(fontSize: 12, color: muted)),
    ],
  );
}
