import 'dart:convert';

import 'package:flutter/material.dart';

import 'api.dart';
import 'design.dart';
import 'visual_editors.dart';

Json cloneJson(Json value) => jsonDecode(jsonEncode(value)) as Json;

/// A blank structural scaffold, not a domain preset or generated dataset.
Json emptySchema() => {
  'version': 2,
  'project_name': 'dataset',
  'format': 'csv',
  'seed': 42,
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
        title: const Text('Confirm change'),
        content: Text(message),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Confirm'),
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
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: () => Navigator.pop(context, _text.text.trim()),
        child: const Text('Apply'),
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
  @override
  void dispose() {
    _text.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.title),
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
        child: Text(widget.readOnly ? 'Close' : 'Cancel'),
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
          child: const Text('Apply'),
        ),
    ],
  );
}

Future<Json?> editSettings(BuildContext context, Json config) =>
    showDialog<Json>(
      context: context,
      builder: (_) => _SettingsDialog(config: config),
    );

class _SettingsDialog extends StatefulWidget {
  const _SettingsDialog({required this.config});
  final Json config;
  @override
  State<_SettingsDialog> createState() => _SettingsDialogState();
}

class _SettingsDialogState extends State<_SettingsDialog> {
  late final _config = cloneJson(widget.config);
  String? _error;

  Widget _number(Json object, String key, String label) => Padding(
    padding: const EdgeInsets.only(bottom: 14),
    child: TextFormField(
      initialValue: '${object[key]}',
      decoration: InputDecoration(labelText: label),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      onChanged: (v) => object[key] = num.tryParse(v) ?? v,
    ),
  );
  @override
  Widget build(BuildContext context) {
    final llm = _config['llm'] as Json;
    final availableFields = <String>[
      for (final t in _config['tables'] as List? ?? const [])
        for (final f in (t as Json)['fields'] as List? ?? const [])
          if (f is Json && f['name'] is String) f['name'] as String,
    ];
    return AlertDialog(
      title: const Text('Dataset options'),
      content: SizedBox(
        width: 580,
        height: MediaQuery.sizeOf(context).height * 0.65,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const InfoNote(
                'Workers, file sizes, seed and compression are visible in the main Scale & delivery section.',
              ),
              const SizedBox(height: 18),
              const Eyebrow('Missing values & stress tests'),
              const SizedBox(height: 8),
              AnomaliesEditor(
                value: (_config['global_anomalies'] as Json?) ?? {},
                onChanged: (v) => _config['global_anomalies'] = v,
                title: 'Global anomaly rules · Expert JSON',
              ),
              const SizedBox(height: 20),
              const Eyebrow('Training / validation / test'),
              const SizedBox(height: 8),
              SplitsEditor(
                splits: _config['splits'] as Json?,
                availableFields: availableFields,
                onChanged: (v) {
                  if (v == null) {
                    _config.remove('splits');
                  } else {
                    _config['splits'] = v;
                  }
                },
              ),
              const SizedBox(height: 10),
              const InfoNote(
                'Fractions must sum to 1. Add group_by to keep matching groups together. PostgreSQL export does not support splits.',
              ),
              const SizedBox(height: 18),
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                title: const Text('Config assistant & retrieval controls'),
                children: [
                  _number(llm, 'temperature', 'Temperature'),
                  _number(llm, 'max_tokens', 'Maximum response tokens'),
                  _number(
                    llm,
                    'retries',
                    'Extra attempts after an invalid response',
                  ),
                  _number(llm, 'top_k', 'Retrieved fragments'),
                  const InfoNote(
                    'Choose documents and enable retrieval in the Documents section. Provider settings and credentials stay on the server.',
                  ),
                ],
              ),
              if (_error != null)
                Text(
                  _error!,
                  style: TextStyle(color: Theme.of(context).colorScheme.error),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: () => Navigator.pop(context, _config),
          child: const Text('Apply'),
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
    title: const Text('Reference document'),
    content: SizedBox(
      width: 640,
      height: MediaQuery.sizeOf(context).height * 0.6,
      child: Column(
        children: [
          TextField(
            controller: _name,
            maxLength: 120,
            decoration: const InputDecoration(labelText: 'Document name'),
          ),
          const SizedBox(height: 12),
          Expanded(
            child: TextField(
              controller: _text,
              expands: true,
              minLines: null,
              maxLines: null,
              decoration: InputDecoration(
                labelText: 'Text · up to 500,000 characters',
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
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: () {
          if (_name.text.trim().isEmpty ||
              _text.text.trim().isEmpty ||
              _text.text.length > 500000) {
            setState(
              () => _error = 'Enter a name and text within the document limit.',
            );
            return;
          }
          Navigator.pop(context, {
            'name': _name.text.trim(),
            'text': _text.text.trim(),
          });
        },
        child: const Text('Save document'),
      ),
    ],
  );
}

Future<bool?> editConnection(
  BuildContext context,
  ZeroApi api, {
  bool llmConfigured = false,
  Json aiStatus = const {},
}) => showDialog<bool>(
  context: context,
  builder: (_) => _ConnectionDialog(
    api: api,
    llmConfigured: llmConfigured,
    aiStatus: aiStatus,
  ),
);

class _ConnectionDialog extends StatefulWidget {
  const _ConnectionDialog({
    required this.api,
    this.llmConfigured = false,
    this.aiStatus = const {},
  });
  final ZeroApi api;
  final bool llmConfigured;
  final Json aiStatus;
  @override
  State<_ConnectionDialog> createState() => _ConnectionDialogState();
}

class _ConnectionDialogState extends State<_ConnectionDialog> {
  late final _address = TextEditingController(text: widget.api.baseUrl);
  final _token = TextEditingController();
  String? _error;
  @override
  void dispose() {
    _address.dispose();
    _token.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Connect to the backend'),
    content: SizedBox(
      width: 460,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          TextField(
            controller: _address,
            decoration: const InputDecoration(labelText: 'Backend URL'),
          ),
          const SizedBox(height: 14),
          TextField(
            controller: _token,
            obscureText: true,
            enableSuggestions: false,
            autocorrect: false,
            decoration: const InputDecoration(
              labelText: 'API access token (optional)',
            ),
          ),
          const SizedBox(height: 14),
          const InfoNote(
            'Tokens stay in memory and never enter your schema. Configure the model separately with server-side ZDG_LLM_* variables.',
          ),
          const SizedBox(height: 10),
          Align(
            alignment: Alignment.centerLeft,
            child: Text(
              widget.llmConfigured
                  ? 'Config assistant: ${widget.aiStatus['model'] ?? 'LLM'} (${widget.aiStatus['status'] ?? 'ready'})'
                  : 'Config assistant: not configured · Data generation is 100% offline on CPU.',
              style: const TextStyle(color: muted, fontSize: 12),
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
            widget.api.configure(_address.text, _token.text);
            Navigator.pop(context, true);
          } on ApiException catch (e) {
            setState(() => _error = e.message);
          }
        },
        child: const Text('Connect'),
      ),
    ],
  );
}
