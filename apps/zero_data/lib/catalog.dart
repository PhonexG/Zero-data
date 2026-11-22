import 'package:flutter/material.dart';

/// UI vocabulary maps directly to the backend contract; it is not a dataset preset.
class GeneratorInfo {
  const GeneratorInfo(
    this.id,
    this.title,
    this.category,
    this.description,
    this.example,
    this.icon, {
    this.defaults = const {},
    this.kind = 'string',
  });
  final String id, title, category, description, example, kind;
  final IconData icon;
  final Map<String, dynamic> defaults;
}

const generators = [
  GeneratorInfo(
    'normal',
    'Around an average',
    'Numbers',
    'Most values stay near the centre; large deviations are less common. Good for measurements and scores.',
    'Normal · mean 50, spread 10',
    Icons.bubble_chart_outlined,
    defaults: {'mean': 50, 'std_dev': 10, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'uniform',
    'Every value equally likely',
    'Numbers',
    'No favourites inside your range. Use it when you need even coverage rather than a realistic average.',
    'Uniform · from 0 to 100',
    Icons.equalizer,
    defaults: {'min': 0, 'max': 100, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'lognormal',
    'Many small, a few large',
    'Numbers',
    'Positive values with a long right tail. Useful for prices, sizes and durations. Centre and spread describe the logarithm, not the raw values.',
    'Lognormal · positive and right-skewed',
    Icons.trending_up,
    defaults: {'mean': 3, 'std_dev': 0.6, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'exponential',
    'Time until the next event',
    'Numbers',
    'Short waits are common; long waits are rare. The scale is the average waiting time.',
    'Exponential · average wait 10',
    Icons.timer_outlined,
    defaults: {'scale': 10, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'poisson',
    'Count events in a period',
    'Numbers',
    'Whole-number counts around an average, such as visits per minute or failures per day. Includes zero.',
    'Poisson · average 5 events',
    Icons.tag,
    defaults: {'lam': 5},
    kind: 'integer',
  ),
  GeneratorInfo(
    'beta',
    'Fractions between 0 and 1',
    'Numbers',
    'Generate rates, proportions and confidence scores. Two shape controls decide whether values favour either end or the middle.',
    'Beta · bounded probabilities',
    Icons.percent,
    defaults: {'alpha': 2, 'beta': 5, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'triangular',
    'Low, most likely, high',
    'Numbers',
    'An intuitive estimate when you know the minimum, the most likely value and the maximum, but do not have historical data.',
    'Triangular · 0 / 40 / 100',
    Icons.change_history,
    defaults: {'min': 0, 'mode': 40, 'max': 100, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'gamma',
    'Duration of several steps',
    'Numbers',
    'Positive, right-skewed values for accumulated waiting times. Larger shape makes the result less skewed.',
    'Gamma · shape × scale is the mean',
    Icons.stacked_line_chart,
    defaults: {'shape': 2, 'scale': 10, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'weibull',
    'Time to failure',
    'Numbers',
    'Model lifetimes. Shape below 1 favours early failures; above 1 makes failure risk increase with age.',
    'Weibull · reliability / lifetimes',
    Icons.speed,
    defaults: {'shape': 1.5, 'scale': 10, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'binomial',
    'Successes in N attempts',
    'Numbers',
    'Whole-number counts from a fixed number of independent tries, each with the same chance of success.',
    'Binomial · 10 tries, 50% chance',
    Icons.checklist,
    defaults: {'n': 10, 'p': 0.5},
    kind: 'integer',
  ),
  GeneratorInfo(
    'geometric',
    'Attempts until success',
    'Numbers',
    'Count how many independent attempts it takes to get the first success. Starts at 1.',
    'Geometric · retries / attempts',
    Icons.repeat,
    defaults: {'p': 0.5},
    kind: 'integer',
  ),
  GeneratorInfo(
    'pareto',
    'Rare, very large values',
    'Numbers',
    'A heavy-tailed pattern for sizes or concentrations. Lower shape creates more extreme values; a finite average needs shape above 1.',
    'Pareto · minimum scale, heavy tail',
    Icons.show_chart,
    defaults: {'shape': 3, 'scale': 1, 'precision': 3},
    kind: 'float',
  ),
  GeneratorInfo(
    'zipf',
    'A few very popular ranks',
    'Numbers',
    'Whole-number ranks with a strongly uneven frequency. Useful for popularity and word-frequency stress tests; not a uniform category choice.',
    'Zipf · rank 1 appears most',
    Icons.bar_chart,
    defaults: {'a': 2},
    kind: 'integer',
  ),
  GeneratorInfo(
    'mixture',
    'Multi-modal mixture',
    'Numbers',
    'Combine multiple weighted sub-distributions (e.g. two normal peaks) into one realistic multi-modal column.',
    'Mixture · 2+ weighted components',
    Icons.stacked_bar_chart,
    defaults: {
      'components': [
        {
          'weight': 0.7,
          'generator': 'normal',
          'params': {'mean': 20, 'std_dev': 5},
        },
        {
          'weight': 0.3,
          'generator': 'normal',
          'params': {'mean': 70, 'std_dev': 10},
        },
      ],
      'precision': 3,
    },
    kind: 'float',
  ),
  GeneratorInfo(
    'custom_cdf',
    'Empirical / custom CDF',
    'Numbers',
    'Sample from piecewise-linear quantile points or a custom PDF grid.',
    'Custom CDF · quantile points',
    Icons.timeline,
    defaults: {
      'points': [
        [0, 0.0],
        [10, 0.5],
        [100, 1.0],
      ],
      'precision': 3,
    },
    kind: 'float',
  ),
  GeneratorInfo(
    'timeseries',
    'Time-series signal (AR/trend)',
    'Numbers',
    'Baseline + linear trend + sinusoidal seasonality + AR(1) autocorrelated noise.',
    'Time-series · trend + seasonality + AR(1)',
    Icons.ssid_chart,
    defaults: {
      'baseline': 100.0,
      'trend': 0.1,
      'amplitude': 10.0,
      'period': 24,
      'ar': 0.6,
      'noise_std': 2.0,
      'precision': 3,
    },
    kind: 'float',
  ),
  GeneratorInfo(
    'text',
    'Procedural codes & explicit values',
    'Text',
    'Generate masks, random characters, reserved contacts or your explicit values. For coherent text, use compositional grammar and scenarios.',
    'Masks / codes / explicit stress-test tokens',
    Icons.notes,
    defaults: {
      'semantic_type': 'alphanumeric',
      'min_length': 12,
      'max_length': 12,
    },
  ),
  GeneratorInfo(
    'name',
    'Person names',
    'Text',
    'Combine explicitly supplied first and last names. There is no built-in name dictionary; use authored forms for grammatical text.',
    'Only your explicit values',
    Icons.person_outline,
    defaults: {'locale': 'en'},
  ),
  GeneratorInfo(
    'grammar',
    'Compositional text grammar',
    'Text',
    'Realize coherent text from an authored rule pack and typed slots. Bind earlier columns to semantic inputs without a model or hidden word bank.',
    'Your semantics + reusable grammar rules',
    Icons.account_tree_outlined,
    defaults: {'bindings': <String, dynamic>{}},
  ),
  GeneratorInfo(
    'template',
    'Combine other fields',
    'Text',
    'Build text from fields that appear earlier in the table. Use {field_name} and the zero-based {index}.',
    'Record {id}: {product}',
    Icons.data_object,
    defaults: {'template': 'Record {index}'},
  ),
  GeneratorInfo(
    'choice',
    'Pick from your list',
    'Categories',
    'Use your own labels or values. Each is equally likely unless you add relative weights.',
    'Your categories, with optional weights',
    Icons.list_alt,
    defaults: {
      'choices': ['first', 'second', 'third'],
    },
  ),
  GeneratorInfo(
    'boolean',
    'Yes / no',
    'Categories',
    'Generate true or false with a configurable probability of true.',
    'True 50% of the time',
    Icons.toggle_on_outlined,
    defaults: {'true_probability': 0.5},
    kind: 'boolean',
  ),
  GeneratorInfo(
    'lookup',
    'Match a related value',
    'Categories',
    'Map an earlier field to a consistent value: city → country, code → category. Missing matches produce null unless a default is set.',
    'Earlier field + your mapping',
    Icons.account_tree_outlined,
    defaults: {'mapping': <String, dynamic>{}},
  ),
  GeneratorInfo(
    'sequence',
    'Counting ID',
    'Identifiers',
    'Fast, unique whole numbers with a start and step. Best choice for a simple primary key at large scale.',
    '1, 2, 3, …',
    Icons.tag,
    defaults: {'start': 1, 'step': 1},
    kind: 'integer',
  ),
  GeneratorInfo(
    'uuid',
    'UUID',
    'Identifiers',
    'Deterministic UUID-shaped keys with valid version and variant bits. More expensive than counting IDs.',
    'Portable unique identifier',
    Icons.fingerprint,
    kind: 'uuid',
  ),
  GeneratorInfo(
    'objectid',
    'MongoDB ObjectId',
    'Identifiers',
    'Deterministic 24-character IDs. BSON exports encode them as native ObjectIds, not text.',
    'Native ObjectId in BSON',
    Icons.hexagon_outlined,
    kind: 'objectid',
  ),
  GeneratorInfo(
    'hash',
    'Hash-style ID',
    'Identifiers',
    'Generate a deterministic hexadecimal hash with an optional prefix. Truncated hashes are not mathematically collision-free.',
    'Configurable prefix and length',
    Icons.password,
    defaults: {'length': 32},
  ),
  GeneratorInfo(
    'foreign_key',
    'Link to another table',
    'Other',
    'Reference an existing deterministic primary key without loading the entire parent table into memory.',
    'Many-to-one or unique one-to-one',
    Icons.link,
    defaults: {'parent_field': 'id', 'unique': false},
    kind: 'integer',
  ),
  GeneratorInfo(
    'datetime',
    'Dates & times',
    'Other',
    'Uniformly sample between two ISO dates or timestamps. Exports use UTC.',
    'Between a start and end date',
    Icons.calendar_today_outlined,
    defaults: {'start': '2020-01-01', 'end': '2030-01-01'},
    kind: 'datetime',
  ),
  GeneratorInfo(
    'constant',
    'Fixed value',
    'Other',
    'Use the same value in every row, including nested JSON. Useful for tags, metadata and structured templates.',
    'One value, every row',
    Icons.push_pin_outlined,
    defaults: {'value': ''},
  ),
  GeneratorInfo(
    'object',
    'Nested object (NoSQL)',
    'Structured',
    'Compose a nested JSON/BSON object from typed sub-fields.',
    'Nested document object',
    Icons.data_object,
    defaults: {'fields': <dynamic>[]},
    kind: 'json',
  ),
  GeneratorInfo(
    'array',
    'Nested array (NoSQL)',
    'Structured',
    'Generate variable-length arrays of items using an element generator.',
    'Array of 1–5 items',
    Icons.data_array,
    defaults: {
      'min_items': 1,
      'max_items': 4,
      'element': {
        'generator': 'normal',
        'type': 'float',
        'params': {'mean': 10, 'std_dev': 2},
      },
    },
    kind: 'json',
  ),
  GeneratorInfo(
    'one_of',
    'Polymorphic union (oneOf)',
    'Structured',
    'Pick one variant schema per row from weighted alternatives.',
    'Polymorphic JSON variants',
    Icons.alt_route,
    defaults: {'variants': <dynamic>[]},
    kind: 'json',
  ),
];

GeneratorInfo generatorInfo(String id) =>
    generators.firstWhere((g) => g.id == id);

const textPatterns = {
  'text': 'Short word groups',
  'word': 'Single words',
  'sentence': 'Sentences',
  'paragraph': 'Paragraphs',
  'email': 'Safe test emails',
  'username': 'Usernames / handles',
  'phone': 'Reserved test phones',
  'alphanumeric': 'Random characters',
  'mask': 'Custom pattern / mask',
  'regex': 'Regex pattern',
  'url': 'Test URLs (.test)',
  'ipv4': 'IPv4 (RFC 5737)',
  'ipv6': 'IPv6 (2001:db8::)',
  'mac': 'MAC addresses',
  'semver': 'Semantic versions',
  'log_line': 'Application log lines',
  'markov': 'Markov n-gram text',
  'adversarial': 'Adversarial / edge strings',
};

const typeLabels = {
  'string': 'Text',
  'integer': 'Whole number',
  'float': 'Number',
  'decimal': 'Rounded number',
  'boolean': 'True / false',
  'datetime': 'Date / time',
  'uuid': 'UUID',
  'objectid': 'ObjectId',
  'json': 'Nested JSON',
};

List<String> typesFor(String id) {
  if (generatorInfo(id).category == 'Numbers') {
    return ['integer', 'float', 'decimal'];
  }
  return switch (id) {
    'sequence' => ['integer'],
    'uuid' => ['uuid', 'string'],
    'objectid' => ['objectid', 'string'],
    'hash' || 'text' || 'name' || 'template' || 'grammar' => ['string'],
    'boolean' => ['boolean'],
    'datetime' => ['datetime', 'string'],
    'object' || 'array' || 'one_of' => ['json'],
    _ => typeLabels.keys.toList(),
  };
}

class ExportFormatInfo {
  const ExportFormatInfo(this.id, this.label, this.category, this.detail);
  final String id, label, category, detail;
}

const exportFormats = [
  ExportFormatInfo(
    'csv',
    'CSV',
    'Tables',
    'Comma-separated values for Excel, pandas and R.',
  ),
  ExportFormatInfo(
    'tsv',
    'TSV',
    'Tables',
    'Tab-separated values for Unix pipelines and spreadsheets.',
  ),
  ExportFormatInfo(
    'parquet',
    'Parquet',
    'Tables',
    'Columnar Apache Parquet with Polars compression.',
  ),
  ExportFormatInfo(
    'arrow',
    'Arrow IPC',
    'Tables',
    'Zero-copy Apache Arrow IPC / Feather files.',
  ),
  ExportFormatInfo(
    'jsonl',
    'JSONL',
    'Documents & ML',
    'Streaming JSON Lines; required for procedural SFT/DPO audits.',
  ),
  ExportFormatInfo(
    'json',
    'JSON Array',
    'Documents & ML',
    'One JSON array per file for tools requiring a single root array.',
  ),
  ExportFormatInfo(
    'bson',
    'BSON',
    'Documents & ML',
    'Binary MongoDB BSON with native ObjectId, UUID, Date and Decimal128.',
  ),
  ExportFormatInfo(
    'sql',
    'SQL Script',
    'Databases',
    'DDL + COPY/INSERT + load.sql for PostgreSQL, MySQL or SQLite.',
  ),
  ExportFormatInfo(
    'sqlite',
    'SQLite DB',
    'Databases',
    'Ready-to-query .sqlite database with indexes and foreign keys.',
  ),
  ExportFormatInfo(
    'graph_jsonl',
    'Graph JSONL',
    'Graphs & KV',
    'Nodes and edges in JSONL format for graph pipelines.',
  ),
  ExportFormatInfo(
    'cypher',
    'Cypher',
    'Graphs & KV',
    'Neo4j / Memgraph Cypher CREATE/MERGE script.',
  ),
  ExportFormatInfo(
    'redis_resp',
    'Redis RESP',
    'Graphs & KV',
    'Redis RESP protocol stream for redis-cli --pipe.',
  ),
  ExportFormatInfo(
    'custom_text',
    'Custom Text',
    'Custom',
    'Render each row with a user-supplied template.',
  ),
];

class ArchetypeInfo {
  const ArchetypeInfo(
    this.id,
    this.titleEn,
    this.titleUk,
    this.icon,
    this.build,
  );
  final String id, titleEn, titleUk;
  final IconData icon;
  final Map<String, dynamic> Function() build;
}

Map<String, dynamic> _baseScaffold({
  String format = 'csv',
  required List<Map<String, dynamic>> tables,
  Map<String, dynamic>? rulePacks,
}) => {
  'version': 2,
  'project_name': 'dataset',
  'format': format,
  'seed': 42,
  'chunk_size': 100000,
  'workers': 0,
  'rows_per_file': 0,
  'package': 'files',
  'archive_compression': 'stored',
  'sql_mode': 'copy',
  'gzip': false,
  'global_anomalies': <String, dynamic>{},
  'tables': tables,
  'rule_packs': ?rulePacks,
  'llm': {
    'temperature': 0.3,
    'max_tokens': 4096,
    'retries': 1,
    'top_k': 4,
    'use_rag': true,
    'source_ids': <String>[],
  },
};

final structuralArchetypes = [
  ArchetypeInfo(
    'one_to_many',
    '1:N Relational',
    '1:N Реляційна (Parent → Child)',
    Icons.account_tree_outlined,
    () => _baseScaffold(
      format: 'sql',
      tables: [
        {
          'name': 'parent',
          'rows_count': 1000,
          'fields': [
            {
              'name': 'id',
              'type': 'integer',
              'generator': 'sequence',
              'primary_key': true,
              'params': <String, dynamic>{},
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'value',
              'type': 'float',
              'generator': 'normal',
              'params': {'mean': 50, 'std_dev': 10, 'precision': 2},
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
        {
          'name': 'child',
          'rows_count': 5000,
          'fields': [
            {
              'name': 'id',
              'type': 'integer',
              'generator': 'sequence',
              'primary_key': true,
              'params': <String, dynamic>{},
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'parent_id',
              'type': 'integer',
              'generator': 'foreign_key',
              'params': {
                'parent_table': 'parent',
                'parent_field': 'id',
                'distribution': 'zipf',
              },
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'amount',
              'type': 'float',
              'generator': 'lognormal',
              'params': {'mean': 3, 'std_dev': 0.6, 'precision': 2},
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
      ],
    ),
  ),
  ArchetypeInfo(
    'many_to_many',
    'M:N Junction',
    'M:N Зв’язка (unique_together)',
    Icons.hub_outlined,
    () => _baseScaffold(
      format: 'sqlite',
      tables: [
        {
          'name': 'left_entity',
          'rows_count': 500,
          'fields': [
            {
              'name': 'id',
              'type': 'integer',
              'generator': 'sequence',
              'primary_key': true,
              'params': <String, dynamic>{},
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
        {
          'name': 'right_entity',
          'rows_count': 500,
          'fields': [
            {
              'name': 'id',
              'type': 'integer',
              'generator': 'sequence',
              'primary_key': true,
              'params': <String, dynamic>{},
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
        {
          'name': 'junction',
          'rows_count': 2000,
          'unique_together': [
            ['left_id', 'right_id'],
          ],
          'fields': [
            {
              'name': 'left_id',
              'type': 'integer',
              'generator': 'foreign_key',
              'primary_key': true,
              'params': {'parent_table': 'left_entity', 'parent_field': 'id'},
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'right_id',
              'type': 'integer',
              'generator': 'foreign_key',
              'primary_key': true,
              'params': {'parent_table': 'right_entity', 'parent_field': 'id'},
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
      ],
    ),
  ),
  ArchetypeInfo(
    'timeseries',
    'Time-Series & Events',
    'Часові ряди та події',
    Icons.ssid_chart,
    () => _baseScaffold(
      format: 'parquet',
      tables: [
        {
          'name': 'events',
          'rows_count': 10000,
          'fields': [
            {
              'name': 'id',
              'type': 'integer',
              'generator': 'sequence',
              'primary_key': true,
              'params': <String, dynamic>{},
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'ts',
              'type': 'datetime',
              'generator': 'datetime',
              'params': {
                'start': '2025-01-01T00:00:00',
                'end': '2025-12-31T23:59:59',
                'mode': 'poisson_monotonic',
                'rate_per_second': 0.01,
              },
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'signal',
              'type': 'float',
              'generator': 'timeseries',
              'params': {
                'baseline': 100.0,
                'trend': 0.05,
                'amplitude': 12.0,
                'period': 24,
                'ar': 0.7,
                'noise_std': 2.0,
                'precision': 3,
              },
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
      ],
    ),
  ),
  ArchetypeInfo(
    'nested_nosql',
    'Nested NoSQL Document',
    'Вкладений NoSQL документ',
    Icons.hexagon_outlined,
    () => _baseScaffold(
      format: 'jsonl',
      tables: [
        {
          'name': 'documents',
          'rows_count': 1000,
          'fields': [
            {
              'name': '_id',
              'type': 'objectid',
              'generator': 'objectid',
              'primary_key': true,
              'params': <String, dynamic>{},
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'meta',
              'type': 'json',
              'generator': 'object',
              'params': {
                'fields': [
                  {
                    'name': 'version',
                    'type': 'integer',
                    'generator': 'uniform',
                    'params': {'min': 1, 'max': 5},
                  },
                  {
                    'name': 'active',
                    'type': 'boolean',
                    'generator': 'boolean',
                    'params': {'true_probability': 0.8},
                  },
                ],
              },
              'edge_cases': <String, dynamic>{},
            },
            {
              'name': 'samples',
              'type': 'json',
              'generator': 'array',
              'params': {
                'min_items': 1,
                'max_items': 4,
                'element': {
                  'generator': 'normal',
                  'type': 'float',
                  'params': {'mean': 10, 'std_dev': 2, 'precision': 2},
                },
              },
              'edge_cases': <String, dynamic>{},
            },
          ],
        },
      ],
    ),
  ),
  ArchetypeInfo(
    'sft_react',
    'SFT / ReAct / DPO Scaffold',
    'SFT / ReAct / DPO скелет',
    Icons.psychology_outlined,
    () => _baseScaffold(
      format: 'jsonl',
      rulePacks: {
        'custom': {
          'version': 1,
          'name': 'custom',
          'slots': <String, dynamic>{},
          'rules': <String, dynamic>{},
          'paths': <dynamic>[],
          'tools': <String, dynamic>{},
          'profile': <String, dynamic>{'kind': 'qwen-react', 'system': ''},
          'quality': <String, dynamic>{'strict': true},
          'provenance': <String, dynamic>{},
        },
      },
      tables: [
        {
          'name': 'training',
          'scenario': {'pack': 'custom', 'families': 100, 'variants': 1},
        },
      ],
    ),
  ),
];

String fieldSummary(Map<String, dynamic> field) {
  final id = field['generator'] as String;
  final p = (field['params'] as Map?) ?? {};
  return switch (id) {
    'text' =>
      '${textPatterns[p['semantic_type'] ?? 'text']} · ${p['locale'] == 'uk' ? 'Ukrainian' : 'English'}',
    'normal' => 'Around ${p['mean'] ?? 0} · spread ${p['std_dev'] ?? 1}',
    'uniform' => 'Equal chance · ${p['min'] ?? 0} to ${p['max'] ?? 100}',
    'poisson' => 'Event count · average ${p['lam'] ?? 1}',
    'sequence' => 'Counting from ${p['start'] ?? 1} · step ${p['step'] ?? 1}',
    'choice' =>
      '${(p['choices'] as List?)?.length ?? 0} values · ${p.containsKey('weights') ? 'weighted' : 'equal chance'}',
    'template' => '${p['template'] ?? ''}',
    'grammar' =>
      '${p['pack'] ?? 'Your pack'}.${p['rule'] ?? 'rule'} · offline grammar',
    'foreign_key' =>
      'Links to ${p['parent_table'] ?? '…'}.${p['parent_field'] ?? 'id'}',
    'lookup' => 'Mapped from ${p['source_field'] ?? '…'}',
    _ => generatorInfo(id).title,
  };
}
