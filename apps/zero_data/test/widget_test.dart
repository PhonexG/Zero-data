import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:zero_data/api.dart';
import 'package:zero_data/editors.dart';
import 'package:zero_data/dataset_editor.dart';
import 'package:zero_data/field_editor.dart';
import 'package:zero_data/catalog.dart';
import 'package:zero_data/main.dart';
import 'package:zero_data/procedural_editor.dart';
import 'package:zero_data/design.dart';

ZeroApi mockApi({
  List<String>? calls,
  bool connected = true,
  bool llmConfigured = false,
}) => ZeroApi(
  baseUrl: 'http://127.0.0.1:8000',
  client: MockClient((request) async {
    calls?.add('${request.method} ${request.url.path}');
    if (!connected) return http.Response('{"error":"Offline"}', 503);
    final Object data = switch (request.url.path) {
      '/api/v1/health/' => {
        'version': 2,
        'llm_configured': llmConfigured,
        'cpu_capacity': 12,
        'recommended_workers': 6,
      },
      '/api/v1/ai/status/' =>
        llmConfigured
            ? {'configured': true, 'status': 'ready', 'model': 'test-model'}
            : {'configured': false, 'status': 'unconfigured'},
      '/api/v1/tasks/' || '/api/v1/sources/' => <Json>[],
      '/api/v1/schema/validate/' => {
        'config': jsonDecode(request.body),
        'execution': <String, dynamic>{},
      },
      '/api/v1/preview/' => {
        'tables': {
          'data': [
            {'id': 1},
            {'id': 2},
          ],
        },
        'source_ids': <String>[],
      },
      '/api/v1/generate/' => {
        'task_id': 'test-task',
        'project_name': 'dataset',
        'status': 'SUCCESS',
        'current': 1000,
        'total': 1000,
        'percent': 100,
        'package': 'zip',
        'format': 'csv',
        'filename': 'dataset.zip',
      },
      _ => throw StateError('Unexpected request: ${request.url.path}'),
    };
    return http.Response(jsonEncode(data), 200);
  }),
);

Future<void> render(WidgetTester tester, ZeroApi api, {Size? size}) async {
  if (size != null) {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
  }
  await tester.pumpWidget(ZeroDataApp(api: api));
  await tester.pumpAndSettle();
}

void main() {
  test('blank schema has no domain presets or provider credentials', () {
    final config = emptySchema();
    expect(config['tables'], hasLength(1));
    expect(config['tables'][0]['fields'], hasLength(1));
    expect(config['llm']['source_ids'], isEmpty);
    expect(config['llm'].keys, isNot(contains('api_key')));
  });

  test('visual renames retain foreign keys, templates and correlations', () {
    final config = emptySchema();
    config['tables'][0]['fields'].addAll([
      {
        'name': 'value',
        'type': 'float',
        'generator': 'normal',
        'params': <String, dynamic>{},
      },
      {
        'name': 'label',
        'generator': 'template',
        'params': {'template': '{id:03d}-{value:.2f}-{{id}}-{{{id}}}'},
      },
    ]);
    config['tables'][0]['correlations'] = [
      {'field1': 'value', 'field2': 'other', 'coefficient': 0.5},
    ];
    config['tables'].add({
      'name': 'child',
      'fields': [
        {
          'name': 'parent_id',
          'generator': 'foreign_key',
          'params': {'parent_table': 'data'},
        },
      ],
    });
    renameTable(config, 0, 'parent');
    final key = cloneJson(config['tables'][0]['fields'][0] as Json)
      ..['name'] = 'record_id';
    replaceField(config, 0, 0, key);
    final reference = config['tables'][1]['fields'][0]['params'];
    expect(reference['parent_table'], 'parent');
    expect(reference['parent_field'], 'record_id');
    expect(
      config['tables'][0]['fields'][2]['params']['template'],
      '{record_id:03d}-{value:.2f}-{{id}}-{{{record_id}}}',
    );
    final value = cloneJson(config['tables'][0]['fields'][1] as Json)
      ..['name'] = 'score';
    replaceField(config, 0, 1, value);
    expect(config['tables'][0]['correlations'][0]['field1'], 'score');
  });

  testWidgets('workspace supports rules without a configured model', (
    tester,
  ) async {
    await render(tester, mockApi());
    expect(find.text('Zero-Data'), findsOneWidget);
    expect(find.byType(SchemaPanel), findsOneWidget);
    expect(find.byType(ProceduralPanel), findsNothing);
    expect(find.text('AI'), findsNothing);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(
      ZeroDataApp(
        key: const ValueKey('llm-on'),
        api: mockApi(llmConfigured: true),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('AI'), findsOneWidget);
    await tester.tap(find.text('AI'));
    await tester.pumpAndSettle();
    expect(find.text('AI Config Assistant'), findsOneWidget);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('small web layout and document tab do not overflow', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(420, 860));
    expect(tester.takeException(), isNull);
    await tester.tap(find.byIcon(Icons.description_outlined).first);
    await tester.pumpAndSettle();
    expect(find.byType(SwitchListTile), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('preview uses the current schema and renders rows', (
    tester,
  ) async {
    final calls = <String>[];
    await render(tester, mockApi(calls: calls), size: const Size(1280, 960));
    final preview = find.widgetWithIcon(
      OutlinedButton,
      Icons.visibility_outlined,
    );
    await tester.ensureVisible(preview);
    await tester.tap(preview);
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/v1/preview/'));
    expect(find.byType(DataTable), findsOneWidget);
    expect(find.text('2'), findsWidgets);
  });

  testWidgets('generation submits one job and exposes its download', (
    tester,
  ) async {
    final calls = <String>[];
    await render(tester, mockApi(calls: calls), size: const Size(1280, 960));
    final generate = find.widgetWithIcon(FilledButton, Icons.play_arrow);
    await tester.ensureVisible(generate);
    await tester.tap(generate);
    await tester.pumpAndSettle();
    expect(
      calls.where((item) => item == 'POST /api/v1/generate/'),
      hasLength(1),
    );
    expect(find.textContaining('1,000 / 1,000'), findsOneWidget);
    expect(find.widgetWithIcon(FilledButton, Icons.download), findsOneWidget);
  });

  testWidgets('advanced settings remain accessible', (tester) async {
    await render(tester, mockApi());
    final schemaMenu = find.byTooltip('Schema menu');
    await tester.ensureVisible(schemaMenu);
    await tester.tap(schemaMenu);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Dataset options'));
    await tester.pump(const Duration(milliseconds: 400));
    expect(
      find.text('Enable train / validation / test splits'),
      findsOneWidget,
    );
    expect(find.byType(AlertDialog), findsOneWidget);
    final dialog = tester.widget<AlertDialog>(find.byType(AlertDialog));
    await tester.tap(find.byWidget(dialog.actions!.last));
    await tester.pumpAndSettle();
  });

  test(
    'API reports validation paths and never persists access tokens',
    () async {
      final requests = <http.Request>[];
      final api = ZeroApi(
        baseUrl: 'http://127.0.0.1:8000',
        client: MockClient((request) async {
          requests.add(request);
          return http.Response(
            jsonEncode({
              'error': 'Invalid schema',
              'details': ['tables[0]: bad rows'],
            }),
            400,
          );
        }),
      );
      api.configure('https://example.invalid', 'test-only-token');
      await expectLater(
        api.validate(emptySchema()),
        throwsA(
          isA<ApiException>().having(
            (e) => e.message,
            'message',
            'tables[0]: bad rows',
          ),
        ),
      );
      expect(
        requests.single.headers['Authorization'],
        'Bearer test-only-token',
      );
      expect(requests.single.body, isNot(contains('test-only-token')));
      expect(
        () => api.configure('ftp://example.invalid', ''),
        throwsA(isA<ApiException>()),
      );
      api.close();
    },
  );

  testWidgets('compact format chips and More menu expose all 13 formats', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 1000));
    expect(find.byKey(const ValueKey('format-csv')), findsOneWidget);
    expect(find.byKey(const ValueKey('format-jsonl')), findsOneWidget);
    expect(find.byKey(const ValueKey('format-parquet')), findsOneWidget);
    expect(find.byKey(const ValueKey('format-sql')), findsOneWidget);
    expect(find.byKey(const ValueKey('format-bson')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('format-bson')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('format-more')));
    await tester.pumpAndSettle();
    expect(find.textContaining('SQLite DB'), findsOneWidget);
    await tester.tap(find.textContaining('SQLite DB'));
    await tester.pumpAndSettle();
    expect(find.text('SQLite DB'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('workers and sharding expand from compact execution summary', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 1000));
    final panel = find.byType(ExecutionPanel);
    await tester.ensureVisible(panel);
    expect(find.text('Run sample'), findsOneWidget);
    expect(find.text('Parallel workers'), findsNothing);
    await tester.tap(find.text('Configure'));
    await tester.pumpAndSettle();
    expect(find.text('Parallel workers'), findsOneWidget);
    expect(find.text('Source rows per file'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('guided text mask can be added without JSON', (tester) async {
    await render(tester, mockApi(), size: const Size(1440, 1000));
    final presets = find.byTooltip('Quick presets');
    await tester.ensureVisible(presets);
    await tester.tap(presets);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Text / pattern'));
    await tester.pumpAndSettle();
    expect(find.byType(FieldEditor), findsOneWidget);
    await tester.enterText(
      find.widgetWithText(TextFormField, 'Column name'),
      'product_code',
    );
    final selector = find.widgetWithText(
      DropdownButtonFormField<String>,
      'What kind of text?',
    );
    await tester.ensureVisible(selector);
    await tester.tap(selector);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Custom pattern / mask').last);
    await tester.pumpAndSettle();
    expect(find.widgetWithText(TextFormField, 'Your pattern'), findsOneWidget);
    await tester.tap(
      find.descendant(
        of: find.byType(FieldEditor),
        matching: find.widgetWithText(FilledButton, 'Add column'),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('product_code'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  test('all distributions have plain-language guidance', () {
    expect(generators.where((g) => g.category == 'Numbers'), hasLength(16));
    for (final g in generators) {
      expect(g.description, isNotEmpty);
      expect(g.title, isNotEmpty);
    }
    final config = emptySchema();
    expect(config['workers'], 0);
    expect(config['chunk_size'], 100000);
    expect(config['package'], 'files');
  });

  test('rule pack scaffold has no domain vocabulary or model settings', () {
    final pack = blankRulePack('custom');
    expect(pack['slots'], isEmpty);
    expect(pack['rules'], isEmpty);
    expect(pack['paths'], isEmpty);
    expect(pack['tools'], isEmpty);
    expect(pack.containsKey('llm'), false);
  });

  testWidgets('scenario activation preserves existing quotas and metadata', (
    tester,
  ) async {
    final config = emptySchema();
    final pack = blankRulePack('custom');
    pack['paths'] = [
      {
        'id': 'answer',
        'family': 'task',
        'steps': [
          {
            'id': 'finish',
            'target': {'final_answer': 'Authored answer'},
          },
        ],
      },
    ];
    config['rule_packs'] = {'custom': pack};
    config['tables'] = [
      {
        'name': 'authored_training',
        'description': 'Keep user metadata',
        'scenario': {
          'pack': 'custom',
          'families': 20,
          'family_counts': {'task': 20},
          'train_multiple': 2,
        },
      },
    ];
    Json? changed;
    await tester.pumpWidget(
      MaterialApp(
        theme: workspaceTheme(),
        home: Scaffold(
          body: SingleChildScrollView(
            child: ProceduralPanel(
              config: config,
              api: mockApi(),
              connected: false,
              onChanged: (value) => changed = value,
            ),
          ),
        ),
      ),
    );
    await tester.ensureVisible(find.text('Use for training records'));
    await tester.tap(find.text('Use for training records'));
    await tester.pumpAndSettle();
    expect(changed!['format'], 'jsonl');
    expect(changed!['tables'], config['tables']);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'guided rule pack works at narrow width and preserves expert parameters',
    (tester) async {
      tester.view.physicalSize = const Size(420, 860);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final pack = blankRulePack('custom');
      pack['provenance'] = {'revision': 'local-user-revision'};
      pack['profile']['output_schema'] = {'type': 'string'};
      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: Scaffold(
            body: RulePackEditor(pack: pack, api: mockApi(), connected: false),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.tap(find.text('Slots'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(find.text('Add typed slot'));
      await tester.tap(find.text('Add typed slot'));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextField, 'Identifier'),
        'quantity',
      );
      await tester.tap(find.text('Apply'));
      await tester.pumpAndSettle();
      expect(find.text('quantity'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.tap(find.text('Expert JSON'));
      await tester.pumpAndSettle();
      final field = tester.widget<TextField>(
        find.widgetWithText(TextField, 'Versioned rule pack · JSON'),
      );
      final value = jsonDecode(field.controller!.text) as Json;
      expect(value['slots']['quantity']['identifier']['length'], 8);
      expect(value['provenance']['revision'], 'local-user-revision');
      expect(value['profile']['output_schema']['type'], 'string');
    },
  );

  testWidgets('weighted alternatives editor preserves structured values', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: workspaceTheme(),
        home: Scaffold(
          body: ExpressionEditor(
            value: {
              'choose': ['First wording', 'Second wording'],
              'weights': [1, 2],
              'bind': 'wording',
            },
            slots: const [],
            rules: const [],
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Weighted alternatives'), findsOneWidget);
    expect(find.text('Shared decision name (optional)'), findsOneWidget);
    await tester.tap(find.text('Expert expression JSON'));
    await tester.pumpAndSettle();
    final field = tester.widget<TextField>(find.byType(TextField).last);
    expect(jsonDecode(field.controller!.text)['weights'], [1, 2]);
    expect(tester.takeException(), isNull);
  });

  testWidgets('quality view shows not-checked metrics honestly', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: workspaceTheme(),
        home: const Scaffold(
          body: SingleChildScrollView(
            child: QualityView(
              report: {
                'status': 'passed',
                'rows': 20,
                'checks': {
                  'token_budgets': {
                    'status': 'not_checked',
                    'reason': 'No local tokenizer',
                  },
                  'duplicates_leakage': {
                    'status': 'passed',
                    'method': 'Exact disk indexes',
                  },
                },
                'metrics': {'rows': 20},
                'errors': [],
              },
            ),
          ),
        ),
      ),
    );
    expect(find.text('token_budgets · not_checked'), findsOneWidget);
    expect(find.text('No local tokenizer'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  test('column renames update grammar bindings alongside scenario tables', () {
    final config = emptySchema();
    config['tables'][0]['fields'].add({
      'name': 'text',
      'generator': 'grammar',
      'params': {
        'pack': 'custom',
        'rule': 'request',
        'bindings': {'quantity': 'id'},
      },
    });
    config['tables'].add({
      'name': 'training',
      'scenario': {'pack': 'custom', 'families': 100},
    });
    replaceField(
      config,
      0,
      0,
      cloneJson(config['tables'][0]['fields'][0] as Json)
        ..['name'] = 'quantity',
    );
    expect(
      config['tables'][0]['fields'][1]['params']['bindings']['quantity'],
      'quantity',
    );
    renameTable(config, 0, 'measurements');
    expect(config['tables'][0]['name'], 'measurements');
  });

  testWidgets('EN / UK language toggle switches UI text', (tester) async {
    await render(tester, mockApi(), size: const Size(1280, 900));
    expect(find.text('EN'), findsOneWidget);
    await tester.tap(find.text('EN'));
    await tester.pumpAndSettle();
    expect(find.text('UK'), findsOneWidget);
    expect(find.text('Бекенд готовий'), findsOneWidget);
    // Reset back to EN so subsequent tests see default language.
    await tester.tap(find.text('UK'));
    await tester.pumpAndSettle();
    expect(find.text('EN'), findsOneWidget);
  });

  testWidgets(
    'ExpressionEditor distinguishes visible fact and simulation state',
    (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: const Scaffold(
            body: ExpressionEditor(
              value: {
                'concat': [
                  {'fact': 'contact'},
                  {'state': 'retry_count'},
                ],
              },
              slots: [],
              rules: [],
              facts: ['contact'],
              states: ['retry_count'],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Visible fact'), findsOneWidget);
      expect(find.text('Simulation state'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'structural archetypes populate empty scaffolds and mode switches',
    (tester) async {
      await render(tester, mockApi(), size: const Size(1440, 1000));
      final chip = find.text('1:N Relational');
      await tester.ensureVisible(chip);
      await tester.tap(chip);
      await tester.pumpAndSettle();
      expect(find.text('parent'), findsWidgets);
      expect(find.text('child'), findsWidgets);
      expect(find.text('SCHEMA RELATIONS (ER)'), findsOneWidget);
      await tester.tap(find.text('Scenarios (DSL)'));
      await tester.pumpAndSettle();
      expect(find.byType(ProceduralPanel), findsOneWidget);
      expect(find.byType(SchemaPanel), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('foreign_key syncs parent_field and type from parent PK', (
    tester,
  ) async {
    final tables = [
      {
        'name': 'users',
        'rows_count': 100,
        'fields': [
          {
            'name': 'user_uuid',
            'type': 'uuid',
            'generator': 'uuid',
            'primary_key': true,
          },
        ],
      },
    ];
    await tester.pumpWidget(
      MaterialApp(
        theme: workspaceTheme(),
        home: Scaffold(
          body: FieldEditor(
            existingNames: const {},
            earlierFields: const [],
            tables: tables,
            initialGenerator: 'foreign_key',
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final parentDropdown = find.widgetWithText(
      DropdownButtonFormField<String>,
      'Parent table',
    );
    await tester.ensureVisible(parentDropdown);
    await tester.tap(parentDropdown);
    await tester.pumpAndSettle();
    await tester.tap(find.text('users').last);
    await tester.pumpAndSettle();
    expect(find.text('user_uuid'), findsOneWidget);
    expect(find.text('UUID'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
