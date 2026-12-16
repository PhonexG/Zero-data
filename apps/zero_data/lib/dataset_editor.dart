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

  bool _hasScenarioTables(Json cfg) => (cfg['tables'] as List? ?? const []).any(
    (t) => t is Map && t['scenario'] != null,
  );

  void _format(String value) {
    final next = cloneJson(config)..['format'] = value;
    if (value == 'sql' || value == 'sqlite') next.remove('splits');
    if (value == 'custom_text' &&
        (next['custom_template'] as String? ?? '').trim().isEmpty) {
      String firstField = 'id';
      final tables = next['tables'] as List? ?? const [];
      if (tables.isNotEmpty && tables.first is Map) {
        final fields = (tables.first as Map)['fields'] as List? ?? const [];
        if (fields.isNotEmpty &&
            fields.first is Map &&
            (fields.first as Map)['name'] is String) {
          firstField = (fields.first as Map)['name'] as String;
        }
      }
      next['custom_template'] = '{$firstField}';
    }
    // Backend enforces quality.strict only for JSONL scenario audits.
    // Auto-toggle strict when switching formats so Preview/Benchmark/Generate never fail.
    if (_hasScenarioTables(next) && next['rule_packs'] is Map) {
      final packs = next['rule_packs'] as Map;
      for (final table in (next['tables'] as List? ?? const [])) {
        if (table is Map && table['scenario'] is Map) {
          final packName = (table['scenario'] as Map)['pack'];
          final pack = packs[packName];
          if (pack is Map) {
            final quality =
                pack.putIfAbsent('quality', () => <String, dynamic>{}) as Map;
            quality['strict'] = value == 'jsonl';
          }
        }
      }
    }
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
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 10,
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Wrap(
                              spacing: 8,
                              runSpacing: 2,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: [
                                Text(
                                  f.label,
                                  style: TextStyle(
                                    fontSize: 13,
                                    fontWeight: f.id == format
                                        ? FontWeight.w700
                                        : FontWeight.w600,
                                    color: f.id == format ? mint : null,
                                  ),
                                ),
                                Text(
                                  f.category,
                                  style: const TextStyle(
                                    fontSize: 11,
                                    color: muted,
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 3),
                            Text(
                              f.detail,
                              style: const TextStyle(
                                fontSize: 11,
                                color: muted,
                                height: 1.35,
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
        if (_hasScenarioTables(config) && format != 'jsonl')
          Padding(
            padding: const EdgeInsets.only(top: 10),
            child: InfoNote(
              tr(
                'Exporting scenarios as ${fmtInfo.label} (strict JSONL audit is enabled automatically for JSONL).',
                'Експорт сценаріїв у ${fmtInfo.label} (суворий JSONL-аудит автоматично активний для JSONL).',
              ),
            ),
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
                    decoration: InputDecoration(
                      labelText: tr('SQL import style', 'Стиль імпорту SQL'),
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
    this.onTableSelected,
  });
  final Json config;
  final ValueChanged<Json> onChanged;
  final Map<String, String> fieldErrors;
  final VoidCallback? onInPlaceEdit;
  final ValueChanged<int>? onTableSelected;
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
      tr('Add a table', 'Додати таблицю'),
      'table_${_tables.length + 1}',
      label: tr('Table name', 'Назва таблиці'),
    );
    if (name == null || name.isEmpty || !mounted) return;
    if ((widget.config['tables'] as List).any((t) => t['name'] == name)) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            tr(
              'That table name is already in use.',
              'Така назва таблиці вже використовується.',
            ),
          ),
        ),
      );
      return;
    }
    final index = _tables.length;
    _change((config) => (config['tables'] as List).add(newTable(name)));
    setState(() {
      _selected = index;
      _tableRevision++;
    });
    widget.onTableSelected?.call(index);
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

  void _duplicateField(int index) {
    _tableChange((t) {
      final fields = t['fields'] as List;
      final existing = {
        for (final f in fields.whereType<Json>()) '${f['name']}',
      };
      final original = cloneJson(fields[index] as Json);
      final base = '${original['name']}_copy';
      var candidate = base;
      var suffix = 2;
      while (existing.contains(candidate)) {
        candidate = '${base}_${suffix++}';
      }
      original['name'] = candidate;
      original.remove('primary_key');
      fields.insert(index + 1, original);
    });
  }

  Future<void> _rename() async {
    final name = await editText(
      context,
      tr('Rename table', 'Перейменувати таблицю'),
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

  int _correlationCount(Json table) {
    final raw = table['correlations'];
    if (raw is List) return raw.length;
    if (raw is Json && raw['pairs'] is List) {
      return (raw['pairs'] as List).length;
    }
    if (raw is Json && raw['fields'] is List) {
      return (raw['fields'] as List).length;
    }
    return 0;
  }

  @override
  Widget build(BuildContext context) {
    if (_tables.isEmpty) {
      return SectionCard(
        child: OutlinedButton.icon(
          onPressed: _addTable,
          icon: const Icon(Icons.add),
          label: Text(tr('Add ordinary data table', 'Додати таблицю даних')),
        ),
      );
    }
    if (_selected >= _tables.length) _selected = 0;
    final table = _tables[_selected];
    final fields = List<Json>.from(table['fields'] as List);
    final corrCount = _correlationCount(table);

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
                      onSelected: (_) {
                        setState(() {
                          _selected = i;
                          _tableRevision++;
                        });
                        widget.onTableSelected?.call(i);
                      },
                    ),
                  IconButton(
                    tooltip: tr('Add table', 'Додати таблицю'),
                    onPressed: _tables.length < 32 ? _addTable : null,
                    icon: const Icon(Icons.add_circle_outline, color: mint),
                  ),
                ],
              ),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  SizedBox(
                    width: 176,
                    child: TextFormField(
                      key: ValueKey('rows-$_tableRevision'),
                      initialValue: '${table['rows_count'] ?? 1000}',
                      keyboardType: TextInputType.number,
                      decoration: InputDecoration(
                        labelText: tr('Rows', 'Рядків'),
                        suffixIcon: PopupMenuButton<int>(
                          key: const ValueKey('rows-presets'),
                          tooltip: tr('Row count presets', 'Пресети рядків'),
                          icon: const Icon(
                            Icons.arrow_drop_down,
                            size: 20,
                            color: muted,
                          ),
                          onSelected: (n) {
                            _tableChange((t) => t['rows_count'] = n);
                            setState(() => _tableRevision++);
                          },
                          itemBuilder: (_) => [
                            for (final n in [1000, 100000, 1000000, 1000000000])
                              PopupMenuItem(
                                value: n,
                                child: Text(
                                  '${compactNumber(n)}  (${groupedNumber(n)})',
                                ),
                              ),
                          ],
                        ),
                      ),
                      onChanged: (v) {
                        final cleaned = v.replaceAll(',', '').trim();
                        final parsed = int.tryParse(cleaned);
                        if (parsed == null || parsed < 1) return;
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
                  PopupMenuButton<String>(
                    tooltip: tr('Table actions', 'Дії з таблицею'),
                    icon: const Icon(Icons.more_horiz, size: 20),
                    onSelected: (action) async {
                      if (action == 'rename') {
                        await _rename();
                      } else if (action == 'delete' &&
                          await confirm(
                            context,
                            tr(
                              'Remove this table and its columns?',
                              'Видалити цю таблицю та її колонки?',
                            ),
                          ) &&
                          mounted) {
                        _change(
                          (c) => (c['tables'] as List).removeAt(_selected),
                        );
                        setState(() {
                          _selected = 0;
                          _tableRevision++;
                        });
                        widget.onTableSelected?.call(0);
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
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            decoration: BoxDecoration(
              color: ink,
              borderRadius: BorderRadius.circular(8),
            ),
            child: Row(
              children: [
                Expanded(
                  flex: 3,
                  child: Text(
                    tr('COLUMN', 'КОЛОНКА'),
                    style: const TextStyle(
                      color: muted,
                      fontSize: 10,
                      letterSpacing: 1.2,
                    ),
                  ),
                ),
                Expanded(
                  flex: 5,
                  child: Text(
                    tr('HOW VALUES ARE GENERATED', 'ЯК ГЕНЕРУЮТЬСЯ ЗНАЧЕННЯ'),
                    style: const TextStyle(
                      color: muted,
                      fontSize: 10,
                      letterSpacing: 1.2,
                    ),
                  ),
                ),
                const SizedBox(width: 52),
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
              FilledButton.tonalIcon(
                key: const ValueKey('add-column'),
                onPressed: fields.length < 128 ? () => _editField() : null,
                icon: const Icon(Icons.add, size: 18),
                label: Text(tr('Add column', 'Додати колонку')),
              ),
              if (corrCount > 0)
                ActionChip(
                  avatar: const Icon(Icons.hub_outlined, size: 16, color: mint),
                  label: Text(
                    '${tr('Correlations', 'Кореляції')} ($corrCount)',
                    style: const TextStyle(fontSize: 12),
                  ),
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
                ),
            ],
          ),
          const SizedBox(height: 10),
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
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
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
                              fieldName,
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
                    tooltip: tr('Column actions', 'Дії з колонкою'),
                    icon: const Icon(Icons.more_horiz, size: 20, color: muted),
                    itemBuilder: (_) => [
                      PopupMenuItem(
                        value: 'edit',
                        child: Text(tr('Edit column', 'Редагувати колонку')),
                      ),
                      if (count < 128)
                        PopupMenuItem(
                          value: 'duplicate',
                          child: Text(
                            tr('Duplicate column', 'Дублювати колонку'),
                          ),
                        ),
                      if (index > 0)
                        PopupMenuItem(
                          value: 'up',
                          child: Text(tr('Move up', 'Перемістити вгору')),
                        ),
                      if (index < count - 1)
                        PopupMenuItem(
                          value: 'down',
                          child: Text(tr('Move down', 'Перемістити вниз')),
                        ),
                      if (count > 1)
                        PopupMenuItem(
                          value: 'delete',
                          child: Text(tr('Remove column', 'Видалити колонку')),
                        ),
                    ],
                    onSelected: (action) {
                      if (action == 'edit') {
                        _editField(index);
                      } else if (action == 'duplicate') {
                        _duplicateField(index);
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

/// Compact summary footer bar with Benchmark + Settings buttons and conditional notices.
class ExecutionPanel extends StatelessWidget {
  const ExecutionPanel({
    super.key,
    required this.config,
    required this.health,
    required this.onChanged,
    this.benchmark,
    this.onBenchmark,
    this.onOpenSettings,
    this.busy = false,
    this.execution = const {},
    this.scenarioPlans = const {},
  });
  final Json config, health;
  final Json? benchmark;
  final ValueChanged<Json> onChanged;
  final VoidCallback? onBenchmark;
  final VoidCallback? onOpenSettings;
  final bool busy;
  final Json execution, scenarioPlans;

  int _totalCorrelations(List<Json> tables) {
    var count = 0;
    for (final t in tables) {
      final raw = t['correlations'];
      if (raw is List) {
        count += raw.length;
      } else if (raw is Json && raw['pairs'] is List) {
        count += (raw['pairs'] as List).length;
      } else if (raw is Json && raw['fields'] is List) {
        count += (raw['fields'] as List).length;
      }
    }
    return count;
  }

  @override
  Widget build(BuildContext context) {
    final tables = List<Json>.from(config['tables'] as List).map((table) {
      if (table['scenario'] == null || scenarioPlans[table['name']] is! Json) {
        return table;
      }
      return {...table, 'rows_count': scenarioPlans[table['name']]['rows']};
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
        if (t['scenario'] != null) {
          return rows < 1000
              ? 1
              : math.min(
                  (rows / 250).ceil(),
                  math.max(1, effectiveRecommended * 4),
                );
        }
        return rows < 50000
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
    final effectiveWorkers = execution['effective_workers'] as int? ?? workers;
    final splitsMap = config['splits'] is Map ? config['splits'] as Map : null;
    final splitCount = splitsMap != null
        ? splitsMap.entries
              .where(
                (e) =>
                    ['train', 'validation', 'test'].contains(e.key) &&
                    e.value is num &&
                    e.value > 0,
              )
              .length
        : 0;
    final fileCount = parts * math.max(splitCount, 1);
    final seed = config['seed'];
    final seedText = seed == null ? tr('Auto seed', 'Авто-seed') : 'Seed $seed';
    final splitsText = splitCount > 0
        ? '${tr('Splits', 'Спліти')} ($splitCount)'
        : tr('No splits', 'Без сплітів');
    final corrCount = _totalCorrelations(tables);
    final modeText = requested == 0 ? tr('Auto', 'Авто') : '$requested';
    final summary =
        '$modeText · $effectiveWorkers ${effectiveWorkers == 1 ? tr('worker', 'потік') : tr('workers', 'потоків')} · $fileCount ${fileCount == 1 ? tr('file', 'файл') : tr('files', 'файлів')} · $seedText · $splitsText · $corrCount ${tr('corr.', 'кор.')}';

    return SectionCard(
      padding: 14,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Wrap(
            spacing: 10,
            runSpacing: 8,
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.tune, size: 16, color: mint),
                  const SizedBox(width: 8),
                  Flexible(
                    child: Text(
                      summary,
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                ],
              ),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  OutlinedButton.icon(
                    key: const ValueKey('execution-benchmark'),
                    onPressed: busy ? null : onBenchmark,
                    icon: const Icon(Icons.speed, size: 17),
                    label: Text(tr('Benchmark', 'Тест швидкості')),
                  ),
                  FilledButton.tonalIcon(
                    key: const ValueKey('execution-settings'),
                    onPressed: onOpenSettings,
                    icon: const Icon(
                      Icons.settings_outlined,
                      size: 17,
                      color: mint,
                    ),
                    label: Text(tr('Settings', 'Налаштування')),
                  ),
                ],
              ),
            ],
          ),
          if (total >= 10000000) ...[
            const SizedBox(height: 10),
            InfoNote(
              tr(
                'Large run: verify free disk space first. Prefer separate files for faster streaming downloads.',
                'Великий обсяг: перевірте вільне місце на диску. Рекомендовано окремі файли для швидшого завантаження.',
              ),
              warning: true,
            ),
          ],
          for (final table in execution['tables'] as List? ?? [])
            if (table['procedural'] == true)
              Padding(
                padding: const EdgeInsets.only(top: 10),
                child: InfoNote(
                  '${table['table']}: ${table['batch_rows']} records/batch · ${table['workers']} shard workers. After writing: ${table['audit']}.',
                ),
              ),
          if (benchmark != null && benchmark!.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: InfoNote(
                'Measured ${groupedNumber(benchmark!['sample_rows'] as num)} rows in ${durationLabel(benchmark!['seconds'] as num)} · ${groupedNumber(benchmark!['rows_per_second'] as num)} rows/s. Estimate: ${durationLabel(benchmark!['estimated_generation_seconds'] as num)}, ${byteSize(benchmark!['estimated_data_bytes'] as num)}.',
              ),
            ),
        ],
      ),
    );
  }
}
