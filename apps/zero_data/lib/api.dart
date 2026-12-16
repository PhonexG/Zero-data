import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import 'l10n.dart';
import 'save_web.dart' if (dart.library.io) 'save_io.dart' as files;

typedef Json = Map<String, dynamic>;
const prettyJson = JsonEncoder.withIndent('  ');

class ApiException implements Exception {
  const ApiException(this.message);
  final String message;
  @override
  String toString() => message;
}

class CancelledException implements Exception {
  const CancelledException();
  @override
  String toString() => tr('Request cancelled.', 'Запит скасовано.');
}

class CancelToken {
  bool _cancelled = false;
  void Function()? _onCancel;

  bool get isCancelled => _cancelled;

  void attach(void Function() onCancel) {
    _onCancel = onCancel;
    if (_cancelled) onCancel();
  }

  void cancel() {
    if (_cancelled) return;
    _cancelled = true;
    _onCancel?.call();
  }
}

/// One API contract; tokens stay in memory and never enter dataset schemas.
class ZeroApi {
  ZeroApi({http.Client? client, String? baseUrl})
    : _customClient = client != null,
      _client = client ?? http.Client() {
    configure(baseUrl ?? defaultBaseUrl, '');
  }

  static String get defaultBaseUrl {
    const defined = String.fromEnvironment('API_BASE_URL');
    if (defined.isNotEmpty) return defined;
    return kIsWeb ? Uri.base.origin : 'http://127.0.0.1:8000';
  }

  final bool _customClient;
  final http.Client _client;
  late String baseUrl;
  String _token = '';

  void configure(String address, String token) {
    final uri = Uri.tryParse(address.trim());
    if (uri == null ||
        !['http', 'https'].contains(uri.scheme) ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment) {
      throw ApiException(
        tr(
          'Enter an HTTP(S) server URL without embedded credentials.',
          'Укажіть HTTP(S)-адресу сервера без облікових даних.',
        ),
      );
    }
    baseUrl = address.trim().replaceFirst(RegExp(r'/+$'), '');
    _token = token.trim();
  }

  http.Request _request(String method, String path, [Object? body]) {
    final request = http.Request(method, Uri.parse('$baseUrl/api/v1/$path'))
      ..followRedirects = false
      ..headers['Accept'] = 'application/json';
    if (_token.isNotEmpty) request.headers['Authorization'] = 'Bearer $_token';
    if (body != null) {
      request.headers['Content-Type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    return request;
  }

  static String _error(Object? data, int status) {
    if (data is Map) {
      final details = data['details'];
      if (details is List) return details.join('\n');
      final detail = data['error'] ?? data['detail'];
      if (detail is String) return detail;
      if (detail is List) {
        return detail
            .whereType<Map>()
            .map((v) => '${v['loc']}: ${v['msg']}')
            .join('\n');
      }
    }
    return tr(
      'Server error (HTTP $status).',
      'Помилка сервера (HTTP $status).',
    );
  }

  Future<dynamic> call(
    String method,
    String path, [
    Object? body,
    CancelToken? cancelToken,
    Duration timeout = const Duration(seconds: 180),
  ]) async {
    if (cancelToken?.isCancelled == true) throw const CancelledException();
    final useEphemeral = cancelToken != null && !_customClient;
    final client = useEphemeral ? http.Client() : _client;
    if (useEphemeral) {
      cancelToken.attach(client.close);
    }
    try {
      final response = await client
          .send(_request(method, path, body))
          .timeout(timeout);
      final text = await response.stream.bytesToString().timeout(timeout);
      if (cancelToken?.isCancelled == true) throw const CancelledException();
      Object? data;
      try {
        data = jsonDecode(text);
      } on FormatException {
        data = null;
      }
      if (response.statusCode < 200 || response.statusCode >= 300) {
        throw ApiException(_error(data, response.statusCode));
      }
      if (data == null) {
        throw ApiException(
          tr(
            'The server returned non-JSON data. Check the API URL.',
            'Сервер повернув не JSON. Перевірте адресу API.',
          ),
        );
      }
      return data;
    } on http.ClientException {
      if (cancelToken?.isCancelled == true) throw const CancelledException();
      throw ApiException(
        tr(
          'Cannot reach the API. Check the URL, server status and CORS.',
          'Немає зв’язку з API. Перевірте адресу, запуск сервера та CORS.',
        ),
      );
    } on TimeoutException {
      throw ApiException(
        tr(
          'API request timed out. Check the server and model.',
          'Час очікування API вичерпано. Перевірте сервер і модель.',
        ),
      );
    } finally {
      if (useEphemeral) client.close();
    }
  }

  Future<Json> validate(Json config) async =>
      (await call('POST', 'schema/validate/', config))['config'] as Json;
  Future<Json> health() async => (await call('GET', 'health/')) as Json;
  Future<Json> aiStatus() async => (await call('GET', 'ai/status/')) as Json;
  Future<List<Json>> jobs() async =>
      List<Json>.from(await call('GET', 'tasks/'));
  Future<List<Json>> sources() async =>
      List<Json>.from(await call('GET', 'sources/'));

  Future<Json> preview(
    Json config,
    int rows, [
    CancelToken? cancelToken,
  ]) async =>
      (await call(
            'POST',
            'preview/',
            {'config': config, 'rows': rows},
            cancelToken,
            const Duration(seconds: 25),
          ))
          as Json;

  Future<Json> inferSchema({
    required String filename,
    String? content,
    String? contentBase64,
    String? projectName,
  }) async {
    final body = <String, dynamic>{
      'filename': filename,
      'content': ?content,
      'content_base64': ?contentBase64,
      if (projectName != null && projectName.isNotEmpty)
        'project_name': projectName,
    };
    return (await call(
          'POST',
          'schema/infer/',
          body,
          null,
          const Duration(seconds: 60),
        ))
        as Json;
  }

  Future<Json> localAiStatus() async =>
      (await call(
            'GET',
            'ai/local/status/',
            null,
            null,
            const Duration(seconds: 15),
          ))
          as Json;

  Future<Json> startLocalAi(String preset) async =>
      (await call(
            'POST',
            'ai/local/start/',
            {'preset': preset},
            null,
            const Duration(seconds: 120),
          ))
          as Json;

  Future<Json> stopLocalAi() async =>
      (await call(
            'POST',
            'ai/local/stop/',
            null,
            null,
            const Duration(seconds: 20),
          ))
          as Json;

  Future<List<String>> expandPhrasings({
    required String intent,
    required List<String> examples,
    String language = 'en',
    int count = 20,
  }) async {
    final dynamic res = await call(
      'POST',
      'ai/expand-phrasings/',
      {
        'intent': intent,
        'examples': examples,
        'language': language,
        'count': count,
      },
      null,
      const Duration(seconds: 90),
    );
    final raw = res is List
        ? res
        : res is Json
        ? (res['phrasings'] ?? res['variants'] ?? res['items'] ?? const [])
        : const [];
    return [
      for (final item in (raw is List ? raw : const []))
        if (item != null && '$item'.trim().isNotEmpty) '$item'.trim(),
    ];
  }

  Stream<Json> taskEvents(String taskId) async* {
    final client = _customClient ? _client : http.Client();
    try {
      final req = http.Request(
        'GET',
        Uri.parse('$baseUrl/api/v1/tasks/$taskId/events/'),
      )..followRedirects = false;
      req.headers['Accept'] = 'text/event-stream';
      if (_token.isNotEmpty) req.headers['Authorization'] = 'Bearer $_token';
      final response = await client
          .send(req)
          .timeout(const Duration(seconds: 20));
      if (response.statusCode != 200) return;
      String? eventName;
      await for (final line
          in response.stream
              .transform(utf8.decoder)
              .transform(const LineSplitter())) {
        if (line.startsWith('event:')) {
          eventName = line.substring(6).trim();
        } else if (line.startsWith('data:')) {
          final raw = line.substring(5).trim();
          if (raw.isEmpty) continue;
          try {
            final decoded = jsonDecode(raw);
            if (decoded is Json) {
              yield decoded;
              if (eventName == 'done') break;
            }
          } on FormatException {
            // Ignore malformed SSE frame.
          }
          eventName = null;
        }
      }
    } finally {
      if (!_customClient) client.close();
    }
  }

  Future<bool> download(Json job) async {
    return downloadFile(
      job['task_id'] as String,
      job['filename'] as String,
      archive: true,
    );
  }

  Future<bool> downloadFile(
    String taskId,
    String name, {
    bool archive = false,
  }) async {
    if (kIsWeb) {
      final ticketPath = archive
          ? 'download-ticket/$taskId/'
          : 'download-ticket/$taskId/?name=${Uri.encodeQueryComponent(name)}';
      final ticket = await call('POST', ticketPath) as Json;
      final url = '$baseUrl${ticket['url']}';
      files.triggerBrowserDownload(url, name);
      return true;
    }
    try {
      final response = await _client
          .send(
            _request(
              'GET',
              archive
                  ? 'download/$taskId/'
                  : 'files/$taskId/${Uri.encodeComponent(name)}/',
            ),
          )
          .timeout(const Duration(seconds: 30));
      if (response.statusCode != 200) {
        Object? data;
        try {
          data = jsonDecode(await response.stream.bytesToString());
        } on FormatException {
          data = null;
        }
        throw ApiException(_error(data, response.statusCode));
      }
      return await files.saveDownload(response, name);
    } on http.ClientException {
      throw ApiException(
        tr(
          'Download interrupted. Please try again.',
          'Завантаження перервано. Спробуйте ще раз.',
        ),
      );
    } on TimeoutException {
      throw ApiException(
        tr('Download timed out.', 'Час очікування завантаження вичерпано.'),
      );
    }
  }

  Future<int> downloadAllToDirectory(
    String taskId,
    List<String> fileNames, {
    required void Function(int done, int total, String current) onProgress,
    required bool Function() isCancelled,
  }) {
    return files.saveAllToDirectory(
      fileNames: fileNames,
      openStream: (name) => _client
          .send(_request('GET', 'files/$taskId/${Uri.encodeComponent(name)}/'))
          .timeout(const Duration(seconds: 60)),
      onProgress: onProgress,
      isCancelled: isCancelled,
    );
  }

  Future<bool> saveSchema(Json config) => files.saveText(
    '${prettyJson.convert(config)}\n',
    '${config['project_name']}.schema.json',
  );

  Future<bool> saveRulePack(Json pack) => files.saveText(
    '${prettyJson.convert(pack)}\n',
    '${pack['name']}.rules.json',
  );

  void close() => _client.close();
}
