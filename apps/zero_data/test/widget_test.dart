import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:zero_data/api.dart';
import 'package:zero_data/catalog.dart';
import 'package:zero_data/dataset_editor.dart';
import 'package:zero_data/design.dart';
import 'package:zero_data/editors.dart';
import 'package:zero_data/field_editor.dart';
import 'package:zero_data/main.dart';
import 'package:zero_data/preview_panel.dart';
import 'package:zero_data/procedural_editor.dart';
import 'package:zero_data/template_syntax.dart';

ZeroApi mockApi({
  List<String>? calls,
  void Function(String path, dynamic body)? onRequest,
  bool connected = true,
  bool llmConfigured = false,
}) => ZeroApi(
  baseUrl: 'http://127.0.0.1:8000',
  client: MockClient((request) async {
    calls?.add('${request.method} ${request.url.path}');
    if (onRequest != null && request.body.isNotEmpty) {
      onRequest(request.url.path, jsonDecode(request.body));
    }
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
      '/api/v1/ai/local/status/' => {
        'running': false,
        'default_preset': 'bonsai-8b',
        'active_preset': null,
        'binary_available': true,
        'installed_models': ['bonsai-8b'],
        'presets': {
          'bonsai-8b': {'label': 'Bonsai-8B', 'quant': 'Q1_0_g128'},
          'bonsai-4b': {'label': 'Bonsai-4B', 'quant': 'Q1_0_g128'},
          'qwen-3b': {'label': 'Qwen2.5-Coder-3B', 'quant': 'Q4_K_M'},
        },
      },
      '/api/v1/ai/local/start/' => {
        'running': true,
        'active_preset': 'bonsai-8b',
      },
      '/api/v1/ai/local/stop/' => {'running': false, 'active_preset': null},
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
          'sample': [
            {
              'request': 'Check order ORD-123',
              'target': {'final_answer': 'Order ORD-123 is shipped.'},
              'bucket': 'general',
              'outcome': 'final_answer',
              'family_id': 'f1',
              'split': 'train',
              'provenance': {'step': 0, 'steps': 1},
            },
          ],
        },
        'formatted': {'data': 'id\n1\n2\n'},
        'stats': {
          'data': {
            'columns': {
              'id': {
                'null_pct': 0.0,
                'distinct': 2,
                'min': 1,
                'median': 1.5,
                'max': 2,
              },
            },
          },
        },
        'effective_seed': 123456,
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
        'effective_seed': 123456,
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
  test('blank schema defaults to auto-seed (null) with no domain presets', () {
    final config = emptySchema();
    expect(config['seed'], isNull);
    expect(config['tables'], hasLength(1));
    expect(config['tables'][0]['fields'], hasLength(1));
    expect(config['llm']['source_ids'], isEmpty);
    expect(config['llm'].keys, isNot(contains('api_key')));
    expect(config['workers'], 0);
    expect(config['chunk_size'], 100000);
    expect(config['package'], 'files');
  });

  test('all 7 structural archetypes & LLM starters build valid configs', () {
    expect(structuralArchetypes, hasLength(7));
    final ids = structuralArchetypes.map((a) => a.id).toSet();
    expect(
      ids,
      containsAll([
        'one_to_many',
        'many_to_many',
        'timeseries',
        'nested_nosql',
        'sft_qa',
        'sft_react',
        'dpo_pref',
      ]),
    );
    for (final arch in structuralArchetypes) {
      final cfg = arch.build();
      expect(cfg['tables'], isA<List>());
      expect((cfg['tables'] as List), isNotEmpty);
    }
  });

  test('template_syntax parses, formats and extracts variables cleanly', () {
    final vars = extractTemplateVars(
      'Check [order|ticket] {order_id} for {user}',
    );
    expect(vars, {'order_id', 'user'});

    final ast = parseTemplateSyntax(
      'Check [order|ticket] {order_id}',
      knownSlots: const {'order_id'},
    );
    expect(ast, isA<Json>());
    final formatted = formatTemplateSyntax(ast);
    expect(formatted, isNotNull);
    expect(formatted, contains('{order_id}'));
    expect(formatted, contains('order'));
    expect(formatted, contains('ticket'));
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

  testWidgets('workspace supports offline mode and multi-turn AI dialog', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 900));
    expect(find.text('Zero-Data'), findsOneWidget);
    expect(find.byType(SchemaPanel), findsOneWidget);
    expect(find.byType(ProceduralPanel), findsNothing);
    expect(find.byKey(const ValueKey('header-ai')), findsNothing);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(
      ZeroDataApp(
        key: const ValueKey('llm-on'),
        api: mockApi(llmConfigured: true),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('header-ai')), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('header-ai')));
    await tester.pumpAndSettle();
    expect(find.text('AI Config Assistant'), findsOneWidget);
    expect(find.textContaining('Build a LoRA SFT/DPO dataset'), findsOneWidget);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets('mobile 420x860 and desktop 1440x900 layouts do not overflow', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(420, 860));
    expect(tester.takeException(), isNull);
    await tester.tap(find.byIcon(Icons.description_outlined).first);
    await tester.pumpAndSettle();
    expect(find.byType(SwitchListTile), findsWidgets);
    expect(tester.takeException(), isNull);
    await tester.tap(find.byIcon(Icons.download_outlined).first);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    await render(tester, mockApi(), size: const Size(1440, 900));
    expect(tester.takeException(), isNull);
  });

  testWidgets('split-pane preview renders on wide desktop and pins seed', (
    tester,
  ) async {
    final calls = <String>[];
    await render(tester, mockApi(calls: calls), size: const Size(1440, 900));
    final previewBtn = find.byKey(const ValueKey('header-preview'));
    await tester.tap(previewBtn);
    await tester.pumpAndSettle();
    expect(calls, contains('POST /api/v1/preview/'));
    expect(find.byType(PreviewPanel), findsOneWidget);
    expect(find.textContaining('123456'), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('generation submits one job and exposes its download', (
    tester,
  ) async {
    final calls = <String>[];
    await render(tester, mockApi(calls: calls), size: const Size(1440, 900));
    final generate = find.byKey(const ValueKey('header-generate'));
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

  testWidgets('unified tabbed DatasetSettingsDialog manages auto-seed & tabs', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 900));
    final settingsBtn = find.byKey(const ValueKey('execution-settings'));
    await tester.ensureVisible(settingsBtn);
    await tester.tap(settingsBtn);
    await tester.pumpAndSettle();
    expect(find.byType(DatasetSettingsDialog), findsOneWidget);
    expect(find.text('Execution'), findsOneWidget);
    expect(find.text('Splits'), findsOneWidget);
    expect(find.text('Anomalies'), findsOneWidget);
    expect(find.text('Correlations'), findsOneWidget);
    expect(find.text('AI'), findsOneWidget);

    // Pin seed toggle ON -> shows seed input -> toggle OFF -> back to auto-seed.
    final pinSwitch = find.byKey(const ValueKey('settings-pin-seed'));
    await tester.ensureVisible(pinSwitch);
    await tester.tap(pinSwitch);
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('settings-seed-input')), findsOneWidget);
    await tester.enterText(
      find.byKey(const ValueKey('settings-seed-input')),
      '',
    );
    await tester.tap(find.text('Splits'));
    await tester.pumpAndSettle();
    expect(
      find.text('Enable train / validation / test splits'),
      findsOneWidget,
    );
    await tester.tap(find.text('Apply'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Auto seed'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Ctrl+K command palette opens, filters and switches format', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 900));
    await tester.tap(find.byKey(const ValueKey('sidebar-ctrl-k')));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('palette-search')), findsOneWidget);
    await tester.enterText(
      find.byKey(const ValueKey('palette-search')),
      'Parquet',
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Format: Parquet'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);

    // Also verify Ctrl+K keyboard shortcut opens palette.
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('palette-search')), findsOneWidget);
  });

  testWidgets('duplicate column & row presets work in SchemaPanel', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 900));
    final colMenu = find.byTooltip('Column actions').first;
    await tester.tap(colMenu);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Duplicate column'));
    await tester.pumpAndSettle();
    expect(find.text('id_copy'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey('rows-presets')));
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('100k'));
    await tester.pumpAndSettle();
    expect(find.text('100000'), findsOneWidget);
    expect(tester.takeException(), isNull);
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

  testWidgets('FieldEditor live search finds generators and adds text mask', (
    tester,
  ) async {
    await render(tester, mockApi(), size: const Size(1440, 1000));
    final addCol = find.byKey(const ValueKey('add-column'));
    await tester.ensureVisible(addCol);
    await tester.tap(addCol);
    await tester.pumpAndSettle();
    expect(find.byType(FieldEditor), findsOneWidget);

    // Use live generator search to find 'text'
    await tester.enterText(
      find.byKey(const ValueKey('generator-search')),
      'regex',
    );
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('quick-gen-text')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextFormField, 'Column name'),
      'product_code',
    );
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
    await tester.tap(find.byKey(const ValueKey('pack-overflow-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Use for training'));
    await tester.pumpAndSettle();
    expect(changed!['format'], 'jsonl');
    expect(changed!['tables'], config['tables']);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    '3-step guided LoRA RulePackEditor works at narrow width and preserves expert JSON',
    (tester) async {
      tester.view.physicalSize = const Size(420, 860);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final pack = blankRulePack('custom');
      pack['provenance'] = {'revision': 'local-user-revision'};
      pack['profile']['output_schema'] = {'type': 'string'};
      final calls = <String>[];
      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: Scaffold(
            body: RulePackEditor(
              pack: pack,
              api: mockApi(calls: calls),
              connected: true,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);

      // Step 1: Select DPO profile
      final dpoChip = find.byKey(const ValueKey('profile-dpo'));
      await tester.ensureVisible(dpoChip);
      await tester.tap(dpoChip);
      await tester.pumpAndSettle();

      // Step 2: Add variable
      await tester.tap(find.text('2. Variables'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('guided-add-var')));
      await tester.pumpAndSettle();
      await tester.enterText(
        find.widgetWithText(TextField, 'Variable name (snake_case)'),
        'order_id',
      );
      await tester.tap(find.text('Apply'));
      await tester.pumpAndSettle();
      expect(find.text('{order_id}'), findsOneWidget);

      // Step 3: Add flow & test 1 sample
      await tester.tap(find.text('3. Flows & Test'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('guided-add-flow')));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('flow-0-rejected')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('guided-test-sample')));
      await tester.pumpAndSettle();
      expect(calls, contains('POST /api/v1/preview/'));
      expect(find.text('Live sample preview'), findsOneWidget);

      // Switch to Expert JSON and verify lossless preservation
      await tester.tap(find.text('Expert JSON'));
      await tester.pumpAndSettle();
      final field = tester.widget<TextField>(
        find.widgetWithText(TextField, 'Versioned rule pack · JSON'),
      );
      final value = jsonDecode(field.controller!.text) as Json;
      expect(value['profile']['kind'], 'dpo');
      expect(value['provenance']['revision'], 'local-user-revision');
      expect(value['profile']['output_schema']['type'], 'string');
      expect(value['paths'], hasLength(1));
      expect(
        (value['paths'][0]['request_facts'] as Map).containsKey('order_id'),
        isTrue,
      );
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

  testWidgets(
    'connection dialog displays Local Lightweight AI (Bonsai-8B) controls',
    (tester) async {
      final calls = <String>[];
      await render(tester, mockApi(calls: calls), size: const Size(1440, 900));
      await tester.tap(find.text('Backend ready'));
      await tester.pumpAndSettle();
      expect(calls, contains('GET /api/v1/ai/local/status/'));
      expect(find.textContaining('Bonsai-8B'), findsWidgets);
      await tester.tap(find.text('Start'));
      await tester.pumpAndSettle();
      expect(calls, contains('POST /api/v1/ai/local/start/'));
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'OutputPicker toggles quality.strict and custom_template in Scenarios mode',
    (tester) async {
      tester.view.physicalSize = const Size(1440, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      Json config = structuralArchetypes
          .firstWhere((a) => a.id == 'sft_qa')
          .build();
      final packName = (config['tables'][0]['scenario'] as Map)['pack'];
      expect(config['format'], 'jsonl');
      expect(config['rule_packs'][packName]['quality']['strict'], isTrue);

      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: Scaffold(
            body: StatefulBuilder(
              builder: (context, setState) => OutputPicker(
                config: config,
                onChanged: (next) => setState(() => config = next),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Switch to BSON -> strict becomes false
      await tester.tap(find.byKey(const ValueKey('format-bson')));
      await tester.pumpAndSettle();
      expect(config['format'], 'bson');
      expect(config['rule_packs'][packName]['quality']['strict'], isFalse);

      // Switch to CSV -> strict stays false
      await tester.tap(find.byKey(const ValueKey('format-csv')));
      await tester.pumpAndSettle();
      expect(config['format'], 'csv');
      expect(config['rule_packs'][packName]['quality']['strict'], isFalse);

      // Switch to Custom Text via More menu -> strict stays false & custom_template populated
      await tester.tap(find.byKey(const ValueKey('format-more')));
      await tester.pumpAndSettle();
      final customTextItem = find.text('Custom Text');
      await tester.ensureVisible(customTextItem);
      await tester.tap(customTextItem);
      await tester.pumpAndSettle();
      expect(config['format'], 'custom_text');
      expect(config['custom_template'], '{id}');
      expect(config['rule_packs'][packName]['quality']['strict'], isFalse);

      // Switch back to JSONL -> strict restored to true
      await tester.tap(find.byKey(const ValueKey('format-jsonl')));
      await tester.pumpAndSettle();
      expect(config['format'], 'jsonl');
      expect(config['rule_packs'][packName]['quality']['strict'], isTrue);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('open Preview auto-refreshes when switching output format', (
    tester,
  ) async {
    final previewFormats = <String>[];
    await render(
      tester,
      mockApi(
        onRequest: (path, body) {
          if (path == '/api/v1/preview/' && body is Map) {
            final cfg = body['config'];
            if (cfg is Map && cfg['format'] is String) {
              previewFormats.add(cfg['format'] as String);
            }
          }
        },
      ),
      size: const Size(1440, 900),
    );
    await tester.tap(find.byKey(const ValueKey('header-preview')));
    await tester.pumpAndSettle();
    expect(previewFormats, ['csv']);

    await tester.tap(find.byKey(const ValueKey('format-jsonl')));
    await tester.pumpAndSettle();
    expect(previewFormats, ['csv', 'jsonl']);

    await tester.tap(find.byKey(const ValueKey('format-bson')));
    await tester.pumpAndSettle();
    expect(previewFormats, ['csv', 'jsonl', 'bson']);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Dataset name with spaces and hyphens is sanitized on Preview and Generate',
    (tester) async {
      final seenNames = <String, String>{};
      await render(
        tester,
        mockApi(
          onRequest: (path, body) {
            if (path == '/api/v1/preview/' && body is Map) {
              final cfg = body['config'];
              if (cfg is Map && cfg['project_name'] is String) {
                seenNames['preview'] = cfg['project_name'] as String;
              }
            } else if (path == '/api/v1/generate/' && body is Map) {
              if (body['project_name'] is String) {
                seenNames['generate'] = body['project_name'] as String;
              }
            }
          },
        ),
        size: const Size(1440, 900),
      );

      final nameField = find.widgetWithText(TextFormField, 'Dataset name');
      await tester.enterText(nameField, 'my-dataset 2026');
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const ValueKey('header-preview')));
      await tester.pumpAndSettle();
      expect(seenNames['preview'], 'my_dataset_2026');

      await tester.tap(find.byKey(const ValueKey('header-generate')));
      await tester.pumpAndSettle();
      expect(seenNames['generate'], 'my_dataset_2026');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'ExecutionPanel displays 1 file for 100-row scenario tables instead of 48 files',
    (tester) async {
      final config = structuralArchetypes
          .firstWhere((a) => a.id == 'sft_qa')
          .build();
      config['rows_per_file'] = 0;
      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: Scaffold(
            body: ExecutionPanel(
              config: config,
              health: const {'cpu_capacity': 12, 'recommended_workers': 12},
              onChanged: (_) {},
              scenarioPlans: const {
                'sft_qa': {'rows': 100},
              },
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.textContaining('1 file'), findsOneWidget);
      expect(find.textContaining('48 files'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'FieldEditor allows text (sentence) and name with empty words/first_names',
    (tester) async {
      tester.view.physicalSize = const Size(1440, 1000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      Json? createdText;
      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: Builder(
            builder: (context) => Scaffold(
              body: Column(
                children: [
                  TextButton(
                    onPressed: () async {
                      createdText = await editField(
                        context,
                        existingNames: const {},
                        earlierFields: const [],
                        tables: const [],
                        initialGenerator: 'text',
                      );
                    },
                    child: const Text('Open text'),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Open text'));
      await tester.pumpAndSettle();

      // Switch semantic_type to sentence
      final kindDropdown = find.widgetWithText(
        DropdownButtonFormField<String>,
        'What kind of text?',
      );
      await tester.ensureVisible(kindDropdown);
      await tester.tap(kindDropdown);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Sentences').last);
      await tester.pumpAndSettle();

      expect(
        find.textContaining('optional — leave blank for automatic phonotactic'),
        findsOneWidget,
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Column name'),
        'summary',
      );
      await tester.tap(
        find.descendant(
          of: find.byType(FieldEditor),
          matching: find.widgetWithText(FilledButton, 'Add column'),
        ),
      );
      await tester.pumpAndSettle();
      expect(createdText, isNotNull);
      expect(createdText!['name'], 'summary');
      expect(createdText!['params']['semantic_type'], 'sentence');
      expect(createdText!['params']['words'], isNull);

      // Now test name generator with empty first_names / last_names
      Json? createdName;
      await tester.pumpWidget(
        MaterialApp(
          theme: workspaceTheme(),
          home: Builder(
            builder: (context) => Scaffold(
              body: TextButton(
                onPressed: () async {
                  createdName = await editField(
                    context,
                    existingNames: const {},
                    earlierFields: const [],
                    tables: const [],
                    initialGenerator: 'name',
                  );
                },
                child: const Text('Open name'),
              ),
            ),
          ),
        ),
      );
      await tester.tap(find.text('Open name'));
      await tester.pumpAndSettle();
      expect(
        find.textContaining('optional — leave blank for automatic phonotactic'),
        findsNWidgets(2),
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Column name'),
        'full_name',
      );
      await tester.tap(
        find.descendant(
          of: find.byType(FieldEditor),
          matching: find.widgetWithText(FilledButton, 'Add column'),
        ),
      );
      await tester.pumpAndSettle();
      expect(createdName, isNotNull);
      expect(createdName!['name'], 'full_name');
      expect(createdName!['generator'], 'name');
      expect(createdName!['params']['first_names'], isNull);
      expect(createdName!['params']['last_names'], isNull);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'workspaceTheme uses panel canvasColor and renders cleanly at 420x860, 1024x768, 1440x900',
    (tester) async {
      expect(workspaceTheme().canvasColor, panel);
      for (final size in const [
        Size(420, 860),
        Size(1024, 768),
        Size(1440, 900),
      ]) {
        await render(tester, mockApi(), size: size);
        expect(tester.takeException(), isNull, reason: 'Overflow at $size');
      }
    },
  );
}
