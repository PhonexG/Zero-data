import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'design.dart';
import 'l10n.dart';

enum _PreviewView { table, raw, stats }

/// Responsive, non-blocking live preview panel for tabular and procedural datasets.
class PreviewPanel extends StatefulWidget {
  const PreviewPanel({
    super.key,
    required this.tables,
    required this.procedural,
    required this.formatted,
    required this.stats,
    required this.qualityNotes,
    required this.schema,
    required this.rows,
    required this.busy,
    required this.outdated,
    this.effectiveSeed,
    this.isAutoSeed = false,
    this.error,
    required this.onRowsChanged,
    required this.onRefresh,
    this.onNewSample,
    this.onPinSeed,
    this.onCancel,
    required this.onClose,
  });

  final Json tables;
  final Json procedural;
  final Json formatted;
  final Json stats;
  final List<dynamic> qualityNotes;
  final Json schema;
  final int rows;
  final bool busy;
  final bool outdated;
  final int? effectiveSeed;
  final bool isAutoSeed;
  final String? error;
  final ValueChanged<int> onRowsChanged;
  final VoidCallback onRefresh;
  final VoidCallback? onNewSample;
  final ValueChanged<int>? onPinSeed;
  final VoidCallback? onCancel;
  final VoidCallback onClose;

  @override
  State<PreviewPanel> createState() => _PreviewPanelState();
}

class _PreviewPanelState extends State<PreviewPanel> {
  _PreviewView _view = _PreviewView.table;
  String? _selectedTable;
  final _hScroll = ScrollController();
  final _vScroll = ScrollController();
  final _rawScroll = ScrollController();
  final _statsScroll = ScrollController();
  final _scenarioScroll = ScrollController();

  @override
  void dispose() {
    _hScroll.dispose();
    _vScroll.dispose();
    _rawScroll.dispose();
    _statsScroll.dispose();
    _scenarioScroll.dispose();
    super.dispose();
  }

  List<String> get _tableNames => widget.tables.keys.toList();

  String? get _activeTable {
    final names = _tableNames;
    if (names.isEmpty) return null;
    if (_selectedTable != null && names.contains(_selectedTable)) {
      return _selectedTable;
    }
    return names.first;
  }

  List<Json> _rowsFor(String? tableName) {
    if (tableName == null) return const [];
    final raw = widget.tables[tableName];
    if (raw is! List) return const [];
    return [
      for (final r in raw)
        if (r is Json) r,
    ];
  }

  bool _isScenarioTable(String? tableName) {
    if (tableName == null) return false;
    if (widget.procedural.containsKey(tableName)) return true;
    final tableDef = _findSchemaTable(tableName);
    return tableDef != null && tableDef['scenario'] is Json;
  }

  Json? _findSchemaTable(String tableName) {
    final tables = widget.schema['tables'];
    if (tables is! List) return null;
    for (final item in tables) {
      if (item is Json && item['name'] == tableName) return item;
    }
    return null;
  }

  Json? _findRulePack(String tableName) {
    final tableDef = _findSchemaTable(tableName);
    final scenario = tableDef?['scenario'];
    if (scenario is! Json) return null;
    final packName = scenario['pack'];
    if (packName is! String) return null;
    final packs = widget.schema['rule_packs'];
    if (packs is! Json) return null;
    final pack = packs[packName];
    return pack is Json ? pack : null;
  }

  String _rawSnippetFor(String tableName, List<Json> rows) {
    final serverRaw = widget.formatted[tableName];
    if (serverRaw is String && serverRaw.isNotEmpty) return serverRaw;
    if (rows.isEmpty) return '';
    final format = widget.schema['format'] as String? ?? 'jsonl';
    if (format == 'csv' || format == 'tsv') {
      final sep = format == 'tsv' ? '\t' : ',';
      final cols = _orderedColumns(rows);
      String escape(Object? v) {
        if (v == null) return '';
        final s = v is String ? v : jsonEncode(v);
        if (s.contains(sep) ||
            s.contains('"') ||
            s.contains('\n') ||
            s.contains('\r')) {
          return '"${s.replaceAll('"', '""')}"';
        }
        return s;
      }

      final buf = StringBuffer()..writeln(cols.map(escape).join(sep));
      for (final row in rows) {
        buf.writeln(cols.map((c) => escape(row[c])).join(sep));
      }
      return buf.toString().trimRight();
    }
    if (format == 'json') {
      return prettyJson.convert(rows);
    }
    return rows.map(jsonEncode).join('\n');
  }

  List<String> _orderedColumns(List<Json> rows) {
    final seen = <String>{};
    final cols = <String>[];
    for (final r in rows) {
      for (final k in r.keys) {
        if (seen.add(k)) cols.add(k);
      }
    }
    return cols;
  }

  Future<void> _copyText(String text, [String? label]) async {
    await Clipboard.setData(ClipboardData(text: text));
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          label ?? tr('Copied to clipboard.', 'Скопійовано в буфер обміну.'),
        ),
        duration: const Duration(seconds: 2),
      ),
    );
  }

  void _copyActiveView() {
    final tableName = _activeTable;
    if (tableName == null) return;
    final rows = _rowsFor(tableName);
    final text = switch (_view) {
      _PreviewView.raw => _rawSnippetFor(tableName, rows),
      _PreviewView.stats => prettyJson.convert(
        widget.stats[tableName] ?? _computeFallbackStats(rows),
      ),
      _PreviewView.table => _rawSnippetFor(tableName, rows),
    };
    unawaited(_copyText(text));
  }

  Future<void> _inspectCell(String column, Object? value) async {
    final formatted = value == null
        ? 'null'
        : value is String
        ? value
        : prettyJson.convert(value);
    await showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Row(
          children: [
            Expanded(child: Text(column, overflow: TextOverflow.ellipsis)),
            IconButton(
              tooltip: tr('Copy value', 'Копіювати значення'),
              icon: const Icon(Icons.copy_outlined, size: 18),
              onPressed: () {
                unawaited(_copyText(formatted));
              },
            ),
          ],
        ),
        content: SizedBox(
          width: 560,
          child: ConstrainedBox(
            constraints: BoxConstraints(
              maxHeight: MediaQuery.sizeOf(dialogContext).height * 0.55,
            ),
            child: SingleChildScrollView(
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: ink,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: stroke),
                ),
                child: SelectableText(
                  formatted,
                  style: const TextStyle(
                    fontFamily: 'monospace',
                    fontSize: 12,
                    height: 1.5,
                  ),
                ),
              ),
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: Text(tr('Close', 'Закрити')),
          ),
        ],
      ),
    );
  }

  Json _computeFallbackStats(List<Json> rows) {
    if (rows.isEmpty) return <String, dynamic>{};
    final cols = _orderedColumns(rows);
    final colStats = <String, dynamic>{};
    for (final c in cols) {
      var nulls = 0;
      final counts = <String, int>{};
      final nums = <double>[];
      for (final r in rows) {
        final v = r[c];
        if (v == null) {
          nulls++;
          continue;
        }
        final key = v is String ? v : jsonEncode(v);
        counts[key] = (counts[key] ?? 0) + 1;
        if (v is num && v.isFinite) nums.add(v.toDouble());
      }
      final entry = <String, dynamic>{
        'null_pct': double.parse(
          ((nulls / rows.length) * 100).toStringAsFixed(1),
        ),
        'distinct': counts.length,
      };
      if (nums.isNotEmpty && nums.length == rows.length - nulls) {
        nums.sort();
        final mid = nums.length ~/ 2;
        final median = nums.length.isOdd
            ? nums[mid]
            : (nums[mid - 1] + nums[mid]) / 2;
        entry['min'] = nums.first;
        entry['median'] = double.parse(median.toStringAsFixed(4));
        entry['max'] = nums.last;
      } else {
        final top = counts.entries.toList()
          ..sort((a, b) => b.value.compareTo(a.value));
        entry['top_values'] = [
          for (final e in top.take(3)) {'value': e.key, 'count': e.value},
        ];
      }
      colStats[c] = entry;
    }
    return {'columns': colStats};
  }

  @override
  Widget build(BuildContext context) {
    final tableNames = _tableNames;
    final activeTable = _activeTable;
    final rows = _rowsFor(activeTable);
    final isScenario = _isScenarioTable(activeTable);
    final rowOptions = <int>{5, 10, 20, 50, widget.rows}.toList()..sort();

    return Container(
      decoration: BoxDecoration(
        color: panel,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: stroke),
      ),
      clipBehavior: Clip.antiAlias,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          // Header bar
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 10, 8, 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Row(
                  children: [
                    const Icon(
                      Icons.visibility_outlined,
                      size: 17,
                      color: mint,
                    ),
                    const SizedBox(width: 8),
                    Text(
                      tr('Preview', 'Прев’ю'),
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    if (widget.outdated) ...[
                      const SizedBox(width: 8),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 7,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: Colors.amber.withValues(alpha: 0.16),
                          borderRadius: BorderRadius.circular(999),
                          border: Border.all(
                            color: Colors.amber.withValues(alpha: 0.55),
                          ),
                        ),
                        child: Text(
                          tr('Outdated', 'Застаріле'),
                          style: const TextStyle(
                            color: Colors.amber,
                            fontSize: 10,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ],
                    const Spacer(),
                    DropdownButton<int>(
                      value: widget.rows,
                      isDense: true,
                      underline: const SizedBox.shrink(),
                      items: rowOptions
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
                      onChanged: widget.busy
                          ? null
                          : (n) {
                              if (n != null && n != widget.rows) {
                                widget.onRowsChanged(n);
                              }
                            },
                    ),
                    if (widget.isAutoSeed && widget.onNewSample != null)
                      IconButton(
                        tooltip: tr('New sample', 'Нова вибірка'),
                        onPressed: widget.busy ? null : widget.onNewSample,
                        icon: const Icon(
                          Icons.casino_outlined,
                          size: 18,
                          color: mint,
                        ),
                        visualDensity: VisualDensity.compact,
                      ),
                    IconButton(
                      tooltip: tr('Refresh preview', 'Оновити прев’ю'),
                      onPressed: widget.busy ? null : widget.onRefresh,
                      icon: const Icon(Icons.refresh, size: 18),
                      visualDensity: VisualDensity.compact,
                    ),
                    IconButton(
                      tooltip: tr('Copy', 'Копіювати'),
                      onPressed: activeTable == null ? null : _copyActiveView,
                      icon: const Icon(Icons.copy_outlined, size: 17),
                      visualDensity: VisualDensity.compact,
                    ),
                    IconButton(
                      tooltip: tr('Close preview', 'Закрити прев’ю'),
                      onPressed: widget.onClose,
                      icon: const Icon(Icons.close, size: 18),
                      visualDensity: VisualDensity.compact,
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    if (tableNames.length > 1)
                      Wrap(
                        spacing: 6,
                        runSpacing: 6,
                        children: [
                          for (final name in tableNames)
                            ChoiceChip(
                              label: Text(
                                name,
                                style: const TextStyle(fontSize: 11),
                              ),
                              selected: name == activeTable,
                              visualDensity: VisualDensity.compact,
                              onSelected: (_) =>
                                  setState(() => _selectedTable = name),
                            ),
                        ],
                      )
                    else if (activeTable != null)
                      Text(
                        '$activeTable · ${rows.length} ${tr('shown', 'показано')}',
                        style: const TextStyle(fontSize: 11, color: muted),
                      )
                    else
                      const SizedBox.shrink(),
                    SegmentedButton<_PreviewView>(
                      showSelectedIcon: false,
                      style: ButtonStyle(
                        visualDensity: VisualDensity.compact,
                        padding: const WidgetStatePropertyAll(
                          EdgeInsets.symmetric(horizontal: 10, vertical: 0),
                        ),
                        textStyle: const WidgetStatePropertyAll(
                          TextStyle(fontSize: 11, fontWeight: FontWeight.w600),
                        ),
                      ),
                      segments: [
                        ButtonSegment(
                          value: _PreviewView.table,
                          label: Text(tr('Table', 'Таблиця')),
                        ),
                        ButtonSegment(
                          value: _PreviewView.raw,
                          label: Text(tr('Raw', 'Код')),
                        ),
                        ButtonSegment(
                          value: _PreviewView.stats,
                          label: Text(tr('Stats', 'Статистика')),
                        ),
                      ],
                      selected: {_view},
                      onSelectionChanged: (s) =>
                          setState(() => _view = s.first),
                    ),
                  ],
                ),
              ],
            ),
          ),
          const Divider(height: 1),

          // Body + non-blocking loading overlay
          Expanded(
            child: Stack(
              children: [
                Positioned.fill(
                  child: IgnorePointer(
                    ignoring: widget.busy,
                    child: AnimatedOpacity(
                      duration: const Duration(milliseconds: 140),
                      opacity: widget.busy ? 0.45 : 1.0,
                      child: _buildBody(activeTable, rows, isScenario),
                    ),
                  ),
                ),
                if (widget.busy)
                  Positioned.fill(
                    child: ColoredBox(
                      color: ink.withValues(alpha: 0.45),
                      child: Center(
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 20,
                            vertical: 16,
                          ),
                          decoration: BoxDecoration(
                            color: panel,
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(color: stroke),
                          ),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const SizedBox(
                                width: 22,
                                height: 22,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2.2,
                                  color: mint,
                                ),
                              ),
                              const SizedBox(height: 10),
                              Text(
                                tr('Generating preview…', 'Генерація прев’ю…'),
                                style: const TextStyle(
                                  fontSize: 12,
                                  color: muted,
                                ),
                              ),
                              if (widget.onCancel != null) ...[
                                const SizedBox(height: 10),
                                OutlinedButton.icon(
                                  onPressed: widget.onCancel,
                                  icon: const Icon(Icons.stop, size: 15),
                                  label: Text(tr('Cancel', 'Скасувати')),
                                ),
                              ],
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ),

          // Seed footer
          if (widget.effectiveSeed != null || widget.isAutoSeed) ...[
            const Divider(height: 1),
            Container(
              color: ink.withValues(alpha: 0.6),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 7),
              child: Wrap(
                spacing: 8,
                runSpacing: 6,
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const Icon(Icons.tag, size: 13, color: mint),
                      const SizedBox(width: 5),
                      Text(
                        widget.effectiveSeed != null
                            ? 'Seed: ${widget.effectiveSeed}${widget.isAutoSeed ? ' (auto)' : ''}'
                            : tr('Seed: auto', 'Seed: авто'),
                        style: const TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 11,
                          color: muted,
                        ),
                      ),
                    ],
                  ),
                  if (widget.isAutoSeed &&
                      widget.effectiveSeed != null &&
                      widget.onPinSeed != null)
                    TextButton.icon(
                      style: TextButton.styleFrom(
                        visualDensity: VisualDensity.compact,
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 2,
                        ),
                        textStyle: const TextStyle(fontSize: 11),
                      ),
                      onPressed: () => widget.onPinSeed!(widget.effectiveSeed!),
                      icon: const Icon(Icons.push_pin_outlined, size: 13),
                      label: Text(tr('Pin seed', 'Закріпити seed')),
                    ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildBody(String? tableName, List<Json> rows, bool isScenario) {
    if (widget.error != null && widget.error!.isNotEmpty) {
      return Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.error_outline, size: 32, color: Colors.amber),
              const SizedBox(height: 10),
              Text(
                tr('Preview failed', 'Помилка прев’ю'),
                style: const TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 8),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: ink,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(
                    color: Colors.amber.withValues(alpha: 0.4),
                  ),
                ),
                child: SelectableText(
                  widget.error!,
                  style: const TextStyle(
                    fontSize: 12,
                    color: muted,
                    fontFamily: 'monospace',
                  ),
                ),
              ),
              const SizedBox(height: 12),
              FilledButton.tonalIcon(
                onPressed: widget.onRefresh,
                icon: const Icon(Icons.refresh, size: 17),
                label: Text(tr('Retry', 'Повторити')),
              ),
            ],
          ),
        ),
      );
    }

    if (tableName == null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.table_view_outlined, size: 34, color: muted),
              const SizedBox(height: 10),
              Text(
                tr('No preview rows yet', 'Ще немає рядків прев’ю'),
                style: const TextStyle(color: muted, fontSize: 13),
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: widget.onRefresh,
                icon: const Icon(Icons.refresh, size: 16),
                label: Text(tr('Generate preview', 'Оновити прев’ю')),
              ),
            ],
          ),
        ),
      );
    }

    return switch (_view) {
      _PreviewView.table =>
        isScenario
            ? _buildScenarioView(tableName, rows)
            : _buildTableView(tableName, rows),
      _PreviewView.raw => _buildRawView(tableName, rows),
      _PreviewView.stats => _buildStatsView(tableName, rows, isScenario),
    };
  }

  Widget _buildTableView(String tableName, List<Json> rows) {
    if (rows.isEmpty) {
      return Center(
        child: Text(
          tr(
            'Table "$tableName" returned 0 rows.',
            'Таблиця "$tableName" порожня.',
          ),
          style: const TextStyle(color: muted, fontSize: 12),
        ),
      );
    }
    final cols = _orderedColumns(rows);
    final widths = <String, double>{};
    for (final c in cols) {
      var maxLen = c.length;
      for (final row in rows) {
        final v = row[c];
        final str = v == null
            ? 'null'
            : v is String
            ? v
            : jsonEncode(v);
        if (str.length > maxLen) maxLen = str.length;
      }
      widths[c] = math.min(260.0, math.max(92.0, maxLen * 7.2 + 16.0));
    }

    return Scrollbar(
      controller: _vScroll,
      thumbVisibility: true,
      child: SingleChildScrollView(
        controller: _vScroll,
        child: Scrollbar(
          controller: _hScroll,
          thumbVisibility: true,
          notificationPredicate: (n) => n.depth == 0,
          child: SingleChildScrollView(
            controller: _hScroll,
            scrollDirection: Axis.horizontal,
            child: DataTable(
              horizontalMargin: 12,
              columnSpacing: 16,
              dataRowMinHeight: 36,
              dataRowMaxHeight: 68,
              headingRowHeight: 40,
              headingRowColor: const WidgetStatePropertyAll(ink),
              columns: [
                for (final c in cols)
                  DataColumn(
                    label: SizedBox(
                      width: widths[c],
                      child: Text(
                        c,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: mint,
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  ),
              ],
              rows: [
                for (final row in rows)
                  DataRow(
                    cells: [
                      for (final c in cols)
                        DataCell(
                          SizedBox(
                            width: widths[c],
                            child: row[c] == null
                                ? Align(
                                    alignment: Alignment.centerLeft,
                                    child: Container(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 6,
                                        vertical: 2,
                                      ),
                                      decoration: BoxDecoration(
                                        color: muted.withValues(alpha: 0.14),
                                        borderRadius: BorderRadius.circular(5),
                                        border: Border.all(color: stroke),
                                      ),
                                      child: const Text(
                                        'null',
                                        style: TextStyle(
                                          fontFamily: 'monospace',
                                          fontStyle: FontStyle.italic,
                                          fontSize: 11,
                                          color: muted,
                                        ),
                                      ),
                                    ),
                                  )
                                : Text(
                                    row[c] is String
                                        ? row[c] as String
                                        : jsonEncode(row[c]),
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(fontSize: 12),
                                  ),
                          ),
                          onTap: () => unawaited(_inspectCell(c, row[c])),
                        ),
                    ],
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildRawView(String tableName, List<Json> rows) {
    final snippet = _rawSnippetFor(tableName, rows);
    final format = (widget.schema['format'] as String? ?? 'jsonl')
        .toUpperCase();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
          child: Row(
            children: [
              Text(
                '$format · ${snippet.length} ${tr('chars', 'симв.')}',
                style: const TextStyle(fontSize: 11, color: muted),
              ),
              const Spacer(),
              TextButton.icon(
                style: TextButton.styleFrom(
                  visualDensity: VisualDensity.compact,
                ),
                onPressed: snippet.isEmpty
                    ? null
                    : () => unawaited(_copyText(snippet)),
                icon: const Icon(Icons.copy_outlined, size: 14),
                label: Text(
                  tr('Copy raw', 'Копіювати код'),
                  style: const TextStyle(fontSize: 11),
                ),
              ),
            ],
          ),
        ),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
            child: Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: ink,
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: stroke),
              ),
              child: Scrollbar(
                controller: _rawScroll,
                thumbVisibility: true,
                child: SingleChildScrollView(
                  controller: _rawScroll,
                  child: SelectableText(
                    snippet.isEmpty
                        ? tr('No formatted output available.', 'Немає виводу.')
                        : snippet,
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 12,
                      height: 1.45,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildStatsView(String tableName, List<Json> rows, bool isScenario) {
    final serverStats = widget.stats[tableName];
    final statsMap = serverStats is Json && serverStats.isNotEmpty
        ? serverStats
        : _computeFallbackStats(rows);
    final planSummary = widget.procedural[tableName] is Json
        ? widget.procedural[tableName] as Json
        : null;

    return Scrollbar(
      controller: _statsScroll,
      thumbVisibility: true,
      child: ListView(
        controller: _statsScroll,
        padding: const EdgeInsets.all(12),
        children: [
          if (isScenario) ...[
            _buildScenarioStatsCards(statsMap, planSummary, rows),
          ] else ...[
            _buildTabularStatsCards(statsMap),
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

  Widget _buildScenarioStatsCards(
    Json statsMap,
    Json? planSummary,
    List<Json> rows,
  ) {
    final metrics = <(String, String)>[];
    if (statsMap['distinct_1'] is num) {
      metrics.add((
        'Distinct-1',
        (statsMap['distinct_1'] as num).toStringAsFixed(3),
      ));
    }
    if (statsMap['distinct_2'] is num) {
      metrics.add((
        'Distinct-2',
        (statsMap['distinct_2'] as num).toStringAsFixed(3),
      ));
    }
    if (statsMap['distinct_3'] is num) {
      metrics.add((
        'Distinct-3',
        (statsMap['distinct_3'] as num).toStringAsFixed(3),
      ));
    }
    if (statsMap['avg_chars'] is num) {
      metrics.add((
        tr('Avg chars', 'Сер. символів'),
        (statsMap['avg_chars'] as num).toStringAsFixed(1),
      ));
    }
    if (statsMap['max_chars'] is num) {
      metrics.add((
        tr('Max chars', 'Макс. символів'),
        '${(statsMap['max_chars'] as num).round()}',
      ));
    }
    if (planSummary != null) {
      if (planSummary['rows'] != null) {
        metrics.add((
          tr('Planned rows', 'Заплановано'),
          '${planSummary['rows']}',
        ));
      }
      if (planSummary['families'] != null) {
        metrics.add((tr('Families', 'Сімейств'), '${planSummary['families']}'));
      }
    }
    if (metrics.isEmpty) {
      final lengths = [
        for (final r in rows)
          if (r['text'] is String) (r['text'] as String).length,
      ];
      if (lengths.isNotEmpty) {
        final avg = lengths.reduce((a, b) => a + b) / lengths.length;
        final mx = lengths.reduce(math.max);
        metrics.add((tr('Avg chars', 'Сер. символів'), avg.toStringAsFixed(1)));
        metrics.add((tr('Max chars', 'Макс. символів'), '$mx'));
      }
    }
    final splits = statsMap['splits'] ?? planSummary?['split_rows'];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final (label, val) in metrics)
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 10,
                ),
                decoration: BoxDecoration(
                  color: ink,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: stroke),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      label,
                      style: const TextStyle(fontSize: 10, color: muted),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      val,
                      style: const TextStyle(
                        fontSize: 15,
                        fontWeight: FontWeight.w700,
                        color: mint,
                        fontFamily: 'monospace',
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
        if (splits is Map && splits.isNotEmpty) ...[
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: ink,
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: stroke),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  tr('Splits', 'Спліти'),
                  style: const TextStyle(
                    fontSize: 11,
                    color: mint,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 6),
                Wrap(
                  spacing: 12,
                  runSpacing: 6,
                  children: [
                    for (final e in splits.entries)
                      Text(
                        '${e.key}: ${e.value}',
                        style: const TextStyle(
                          fontSize: 12,
                          fontFamily: 'monospace',
                        ),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }

  Widget _buildTabularStatsCards(Json statsMap) {
    final columns = <String, Json>{};
    final rawCols = statsMap['columns'];
    if (rawCols is Json) {
      for (final e in rawCols.entries) {
        if (e.value is Json) columns[e.key] = e.value as Json;
      }
    } else if (rawCols is List) {
      for (final item in rawCols.whereType<Json>()) {
        final name = item['name'] as String? ?? '';
        if (name.isNotEmpty) columns[name] = item;
      }
    } else {
      for (final e in statsMap.entries) {
        if (e.key == 'correlations' || e.key == 'rows' || e.key == 'table') {
          continue;
        }
        if (e.value is Json) columns[e.key] = e.value as Json;
      }
    }

    final correlations = statsMap['correlations'];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final entry in columns.entries)
          Container(
            margin: const EdgeInsets.only(bottom: 10),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: ink,
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: stroke),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        entry.key,
                        style: const TextStyle(
                          color: mint,
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                        ),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    if (entry.value['null_pct'] is num)
                      _statPill(
                        'null: ${(entry.value['null_pct'] as num).toStringAsFixed(1)}%',
                      ),
                    if (entry.value['distinct'] != null) ...[
                      const SizedBox(width: 6),
                      _statPill(
                        '${tr('distinct', 'унік.')}: ${entry.value['distinct']}',
                      ),
                    ],
                  ],
                ),
                const SizedBox(height: 8),
                if (entry.value.containsKey('min') ||
                    entry.value.containsKey('median') ||
                    entry.value.containsKey('max'))
                  Wrap(
                    spacing: 12,
                    runSpacing: 4,
                    children: [
                      if (entry.value['min'] != null)
                        _kvText('min', _fmtNum(entry.value['min'])),
                      if (entry.value['median'] != null)
                        _kvText('median', _fmtNum(entry.value['median'])),
                      if (entry.value['max'] != null)
                        _kvText('max', _fmtNum(entry.value['max'])),
                    ],
                  ),
                if (entry.value['top_values'] is List &&
                    (entry.value['top_values'] as List).isNotEmpty)
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      for (final tv in entry.value['top_values'] as List)
                        _topValuePill(tv),
                    ],
                  ),
              ],
            ),
          ),
        if (correlations is List && correlations.isNotEmpty)
          _correlationsCard(correlations)
        else if (correlations is Map && correlations.isNotEmpty)
          _correlationsCard([
            for (final e in correlations.entries) {'pair': e.key, 'r': e.value},
          ]),
      ],
    );
  }

  Widget _correlationsCard(List<dynamic> items) => Container(
    margin: const EdgeInsets.only(top: 4),
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: ink,
      borderRadius: BorderRadius.circular(10),
      border: Border.all(color: mint.withValues(alpha: 0.3)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          tr('Observed sample correlations', 'Спостережені кореляції вибірки'),
          style: const TextStyle(
            color: mint,
            fontSize: 12,
            fontWeight: FontWeight.w600,
          ),
        ),
        const SizedBox(height: 6),
        for (final item in items)
          if (item is Map)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Text(
                item.containsKey('field1') && item.containsKey('field2')
                    ? '${item['field1']} ↔ ${item['field2']}: r = '
                          '${item['observed'] != null
                              ? _fmtNum(item['observed'])
                              : (item['coefficient'] ?? item['r']) != null
                              ? _fmtNum(item['coefficient'] ?? item['r'])
                              : 'n/a'}'
                          '${item['target'] != null ? ' (target ${_fmtNum(item['target'])})' : ''}'
                    : '${item['pair'] ?? ''}: ${_fmtNum(item['r'] ?? item['value'])}',
                style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
              ),
            ),
      ],
    ),
  );

  Widget _statPill(String text) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
    decoration: BoxDecoration(
      color: panel,
      borderRadius: BorderRadius.circular(6),
      border: Border.all(color: stroke),
    ),
    child: Text(
      text,
      style: const TextStyle(
        fontSize: 10,
        color: muted,
        fontFamily: 'monospace',
      ),
    ),
  );

  Widget _kvText(String k, String v) => Text(
    '$k: $v',
    style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
  );

  Widget _topValuePill(dynamic tv) {
    final label = tv is Map
        ? '${tv['value']} (${tv['count'] ?? tv['pct'] ?? ''})'
        : tv is List && tv.length >= 2
        ? '${tv[0]} (${tv[1]})'
        : '$tv';
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: panel,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: stroke),
      ),
      child: Text(
        label,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: const TextStyle(fontSize: 11),
      ),
    );
  }

  static String _fmtNum(dynamic v) {
    if (v is num) {
      if (v is int || v == v.roundToDouble()) return '${v.round()}';
      return v.toStringAsFixed(3);
    }
    return '$v';
  }

  Widget _buildScenarioView(String tableName, List<Json> rows) {
    final pack = _findRulePack(tableName);
    final profile = (pack?['profile'] as Json?) ?? const <String, dynamic>{};
    final profileKind = profile['kind'] as String? ?? 'messages';
    final fieldNames =
        (profile['field_names'] as Json?) ?? const <String, dynamic>{};
    final planSummary = widget.procedural[tableName] is Json
        ? widget.procedural[tableName] as Json
        : null;

    return Scrollbar(
      controller: _scenarioScroll,
      thumbVisibility: true,
      child: ListView(
        controller: _scenarioScroll,
        padding: const EdgeInsets.all(12),
        children: [
          if (planSummary != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: InfoNote(
                '${tr('Profile', 'Профіль')}: $profileKind · '
                '${planSummary['rows'] ?? rows.length} ${tr('planned records', 'заплановано записів')} · '
                '${planSummary['families'] ?? '—'} ${tr('families', 'сімейств')}',
              ),
            ),
          if (rows.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 24),
              child: Center(
                child: Text(
                  tr(
                    'No scenario trajectories generated.',
                    'Немає траєкторій.',
                  ),
                  style: const TextStyle(color: muted, fontSize: 12),
                ),
              ),
            ),
          for (var i = 0; i < rows.length; i++)
            _buildScenarioTile(rows[i], i, profileKind, fieldNames),
          for (final note in widget.qualityNotes)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: InfoNote('$note'),
            ),
        ],
      ),
    );
  }

  Widget _buildScenarioTile(
    Json row,
    int index,
    String profileKind,
    Json fieldNames,
  ) {
    final prov = row['provenance'] is Json
        ? row['provenance'] as Json
        : const <String, dynamic>{};
    final step = (prov['step'] as num?)?.toInt();
    final steps = (prov['steps'] as num?)?.toInt();
    final stepText = step != null && steps != null
        ? ' · step ${step + 1}/$steps'
        : '';
    final bucket = row['bucket'] ?? 'sample';
    final outcome = row['outcome'] ?? profileKind;
    final familyId = row['family_id'] ?? '';
    final split = row['split'] ?? 'all';
    final promptKey = fieldNames['prompt'] as String? ?? 'prompt';
    final completionKey = fieldNames['completion'] as String? ?? 'completion';
    final messagesKey = fieldNames['messages'] as String? ?? 'messages';

    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          key: ValueKey('scenario-row-$index-${row['id'] ?? index}'),
          initiallyExpanded: index == 0,
          tilePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 2),
          childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
          title: Text(
            '$bucket · $outcome$stepText',
            style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
          ),
          subtitle: Text(
            '${familyId.toString().isNotEmpty ? '$familyId · ' : ''}$split · $profileKind',
            style: const TextStyle(color: muted, fontSize: 11),
          ),
          children: [
            ..._renderProfileBubbles(
              row,
              profileKind,
              promptKey: promptKey,
              completionKey: completionKey,
              messagesKey: messagesKey,
            ),
            ExpansionTile(
              tilePadding: EdgeInsets.zero,
              dense: true,
              title: Text(
                tr('Provenance & raw payload', 'Походження та повний запис'),
                style: const TextStyle(fontSize: 11, color: muted),
              ),
              children: [
                for (final entry in {
                  if (row['facts'] != null) 'Visible facts': row['facts'],
                  if (prov['fact_origins'] != null)
                    'Fact origins': prov['fact_origins'],
                  if (prov['grounding'] != null)
                    'Argument grounding': prov['grounding'],
                  if (row[promptKey] != null) 'Prompt': row[promptKey],
                  if (row[completionKey] != null)
                    'Completion': row[completionKey],
                  if (row['rejected'] != null) 'Rejected': row['rejected'],
                }.entries)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Text(
                          entry.key,
                          style: const TextStyle(
                            color: mint,
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                        const SizedBox(height: 4),
                        SelectableText(
                          entry.value is String
                              ? entry.value as String
                              : prettyJson.convert(entry.value),
                          style: const TextStyle(
                            fontFamily: 'monospace',
                            fontSize: 11,
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  List<Widget> _renderProfileBubbles(
    Json row,
    String profileKind, {
    required String promptKey,
    required String completionKey,
    required String messagesKey,
  }) {
    // 1. Alpaca: instruction / input / output
    if (profileKind == 'alpaca' ||
        (row.containsKey('instruction') && row.containsKey('output'))) {
      String? instruction = row['instruction'] as String?;
      String? input = row['input'] as String?;
      final output =
          row['output'] as String? ?? row[completionKey] as String? ?? '';
      if (instruction == null && row[promptKey] is String) {
        try {
          final parsed = jsonDecode(row[promptKey] as String);
          if (parsed is Json) {
            instruction = parsed['instruction'] as String?;
            input ??= parsed['input'] as String?;
          }
        } on FormatException {
          // Ignore non-JSON prompt.
        }
      }
      return [
        if (instruction != null && instruction.isNotEmpty)
          _bubble('Instruction', instruction, accent: muted, icon: Icons.tune),
        if (input != null && input.isNotEmpty)
          _bubble(
            'Input',
            input,
            accent: Colors.lightBlueAccent,
            icon: Icons.person_outline,
          ),
        if (output.isNotEmpty)
          _bubble(
            'Output',
            output,
            accent: mint,
            icon: Icons.check_circle_outline,
          ),
      ];
    }

    // 2. ShareGPT: conversations
    if (profileKind == 'sharegpt' || row['conversations'] is List) {
      List<dynamic>? conv = row['conversations'] is List
          ? row['conversations'] as List
          : null;
      if (conv == null && row[promptKey] is String) {
        try {
          final parsed = jsonDecode(row[promptKey] as String);
          if (parsed is Json && parsed['conversations'] is List) {
            conv = [
              ...(parsed['conversations'] as List),
              if (row[completionKey] is String &&
                  (row[completionKey] as String).isNotEmpty)
                {'from': 'gpt', 'value': row[completionKey]},
            ];
          }
        } on FormatException {
          // Ignore.
        }
      }
      if (conv != null && conv.isNotEmpty) {
        return [
          for (final turn in conv.whereType<Map>())
            _bubble(
              '${turn['from'] ?? 'turn'}',
              '${turn['value'] ?? ''}',
              accent: switch (turn['from']) {
                'human' => Colors.lightBlueAccent,
                'gpt' => mint,
                'tool' => Colors.amberAccent,
                _ => muted,
              },
              icon: switch (turn['from']) {
                'human' => Icons.person_outline,
                'gpt' => Icons.smart_toy_outlined,
                'tool' => Icons.terminal,
                _ => Icons.settings_outlined,
              },
            ),
        ];
      }
    }

    // 3. DPO: prompt / chosen / rejected
    if (profileKind == 'dpo' || row.containsKey('rejected')) {
      final userReq = row['request'] as String?;
      final chosen =
          row['chosen'] as String? ?? row[completionKey] as String? ?? '';
      final rejected = row['rejected'] is String
          ? row['rejected'] as String
          : row['rejected'] != null
          ? prettyJson.convert(row['rejected'])
          : '';
      return [
        if (userReq != null && userReq.isNotEmpty)
          _bubble(
            'Prompt',
            userReq,
            accent: Colors.lightBlueAccent,
            icon: Icons.person_outline,
          )
        else if (row[promptKey] is String)
          _bubble(
            'Prompt',
            row[promptKey] as String,
            accent: Colors.lightBlueAccent,
            icon: Icons.person_outline,
          ),
        if (chosen.isNotEmpty)
          _bubble(
            'Chosen',
            chosen,
            accent: mint,
            icon: Icons.thumb_up_outlined,
          ),
        if (rejected.isNotEmpty)
          _bubble(
            'Rejected',
            rejected,
            accent: Colors.redAccent,
            icon: Icons.thumb_down_outlined,
          ),
      ];
    }

    // 4. Pretraining: plain document stream
    if (profileKind == 'pretraining') {
      final doc = row['text'] as String? ?? row[completionKey] as String? ?? '';
      return [
        _bubble(
          'Document stream',
          doc,
          accent: mint,
          icon: Icons.article_outlined,
        ),
      ];
    }

    // 5. Qwen ReAct / Tool-calling trajectories
    final bubbles = <Widget>[];
    if (profileKind == 'qwen-react' ||
        (row['history'] is List && (row['history'] as List).isNotEmpty) ||
        (row['target'] is Json && (row['target'] as Json)['tool'] != null)) {
      if (row['request'] is String && (row['request'] as String).isNotEmpty) {
        bubbles.add(
          _bubble(
            'User request',
            row['request'] as String,
            accent: Colors.lightBlueAccent,
            icon: Icons.person_outline,
          ),
        );
      }
      for (final h in (row['history'] as List? ?? const [])) {
        if (h is! Json) continue;
        final hTarget = h['target'] is Json ? h['target'] as Json : null;
        final hThought = h['thought'] as String?;
        final hTool = hTarget?['tool'] ?? h['tool'];
        final hArgs = hTarget?['args'] ?? h['args'] ?? h['arguments'];
        if (hThought != null && hThought.isNotEmpty) {
          bubbles.add(
            _bubble(
              'Thought',
              hThought,
              accent: Colors.amberAccent,
              icon: Icons.psychology_outlined,
            ),
          );
        }
        if (hTool != null) {
          bubbles.add(
            _bubble(
              'Tool call · $hTool',
              prettyJson.convert(hArgs ?? const <String, dynamic>{}),
              accent: mint,
              icon: Icons.build_outlined,
            ),
          );
        }
        if (h['observation'] != null) {
          bubbles.add(
            _bubble(
              'Observation',
              h['observation'] is String
                  ? h['observation'] as String
                  : prettyJson.convert(h['observation']),
              accent: muted,
              icon: Icons.terminal,
            ),
          );
        }
      }
      if (row['target'] is Json) {
        final target = row['target'] as Json;
        final targetThought = target['thought'] as String?;
        if (targetThought != null && targetThought.isNotEmpty) {
          bubbles.add(
            _bubble(
              'Target thought',
              targetThought,
              accent: Colors.amberAccent,
              icon: Icons.psychology_outlined,
            ),
          );
        }
        if (target['tool'] != null) {
          bubbles.add(
            _bubble(
              'Target tool · ${target['tool']}',
              prettyJson.convert(
                target['args'] ??
                    target['arguments'] ??
                    const <String, dynamic>{},
              ),
              accent: mint,
              icon: Icons.build_outlined,
            ),
          );
        }
        if (target['final_answer'] is String) {
          bubbles.add(
            _bubble(
              'Final answer',
              target['final_answer'] as String,
              accent: mint,
              icon: Icons.check_circle_outline,
            ),
          );
        }
        if (target['clarification'] is String) {
          bubbles.add(
            _bubble(
              'Clarification',
              target['clarification'] as String,
              accent: Colors.amberAccent,
              icon: Icons.help_outline,
            ),
          );
        }
      }
      if (bubbles.isNotEmpty) return bubbles;
    }

    // 6 & 7. Messages & Prompt-Completion fallback
    final msgs = row[messagesKey];
    if (msgs is List && msgs.isNotEmpty) {
      return [
        for (final m in msgs.whereType<Map>())
          _bubble(
            '${m['role'] ?? 'message'}${m['name'] != null ? ' · ${m['name']}' : ''}',
            '${m['content'] ?? ''}',
            accent: switch (m['role']) {
              'user' => Colors.lightBlueAccent,
              'assistant' => mint,
              'tool' => Colors.amberAccent,
              _ => muted,
            },
            icon: switch (m['role']) {
              'user' => Icons.person_outline,
              'assistant' => Icons.smart_toy_outlined,
              'tool' => Icons.terminal,
              _ => Icons.settings_outlined,
            },
          ),
      ];
    }

    return [
      if (row[promptKey] != null)
        _bubble(
          'Prompt',
          row[promptKey] is String
              ? row[promptKey] as String
              : prettyJson.convert(row[promptKey]),
          accent: Colors.lightBlueAccent,
          icon: Icons.person_outline,
        ),
      if (row[completionKey] != null)
        _bubble(
          'Completion',
          row[completionKey] is String
              ? row[completionKey] as String
              : prettyJson.convert(row[completionKey]),
          accent: mint,
          icon: Icons.check_circle_outline,
        ),
    ];
  }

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
            Icon(icon, size: 13, color: accent),
            const SizedBox(width: 6),
            Expanded(
              child: Text(
                role.toUpperCase(),
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  color: accent,
                  fontSize: 10,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 1.1,
                ),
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
}
