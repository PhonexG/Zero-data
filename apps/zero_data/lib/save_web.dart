import 'dart:convert';
import 'dart:typed_data';

import 'package:cross_file/cross_file.dart';
import 'package:http/http.dart' as http;
import 'package:web/web.dart' as web;

const bool supportsDirectorySave = false;

void triggerBrowserDownload(String url, String filename) {
  final anchor = web.HTMLAnchorElement()
    ..href = url
    ..download = filename
    ..style.display = 'none';
  final body = web.document.body;
  if (body == null) return;
  body.append(anchor);
  anchor.click();
  anchor.remove();
}

Future<bool> saveDownload(http.StreamedResponse response, String name) async {
  final bytes = BytesBuilder(copy: false);
  await for (final chunk in response.stream) {
    bytes.add(chunk);
  }
  await XFile.fromData(
    bytes.takeBytes(),
    mimeType: name.endsWith('.zip')
        ? 'application/zip'
        : 'application/octet-stream',
    name: name,
  ).saveTo(name);
  return true;
}

Future<bool> saveText(String text, String name) async {
  await XFile.fromData(
    Uint8List.fromList(utf8.encode(text)),
    mimeType: 'application/json',
    name: name,
  ).saveTo(name);
  return true;
}

Future<int> saveAllToDirectory({
  required List<String> fileNames,
  required Future<http.StreamedResponse> Function(String name) openStream,
  required void Function(int done, int total, String current) onProgress,
  required bool Function() isCancelled,
}) async {
  throw UnsupportedError('Directory save is only available on Linux desktop.');
}
