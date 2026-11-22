import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:file_selector/file_selector.dart';
import 'package:http/http.dart' as http;

const bool supportsDirectorySave = true;

void triggerBrowserDownload(String url, String filename) {}

/// Linux writes each HTTP file stream to disk instead of retaining an archive in memory.
Future<bool> saveDownload(http.StreamedResponse response, String name) async {
  final location = await getSaveLocation(suggestedName: name);
  if (location == null) {
    await response.stream.drain<void>();
    return false;
  }
  final temporary = File(
    '${location.path}.${Random.secure().nextInt(1 << 32)}.part',
  );
  try {
    await response.stream.pipe(temporary.openWrite());
    await temporary.rename(location.path);
    return true;
  } finally {
    if (await temporary.exists()) await temporary.delete();
  }
}

Future<bool> saveText(String text, String name) async {
  final location = await getSaveLocation(suggestedName: name);
  if (location == null) return false;
  await File(location.path).writeAsString(text, encoding: utf8);
  return true;
}

Future<int> saveAllToDirectory({
  required List<String> fileNames,
  required Future<http.StreamedResponse> Function(String name) openStream,
  required void Function(int done, int total, String current) onProgress,
  required bool Function() isCancelled,
}) async {
  final directory = await getDirectoryPath();
  if (directory == null) return 0;
  var saved = 0;
  for (final name in fileNames) {
    if (isCancelled()) break;
    onProgress(saved, fileNames.length, name);
    final safeName = name.split('/').last.split('\\').last;
    final targetPath = '$directory/$safeName';
    final temporary = File(
      '$targetPath.${Random.secure().nextInt(1 << 32)}.part',
    );
    try {
      final response = await openStream(name);
      if (response.statusCode != 200) {
        await response.stream.drain<void>();
        throw HttpException(
          'Failed to download $name (HTTP ${response.statusCode})',
        );
      }
      final sink = temporary.openWrite();
      await for (final chunk in response.stream) {
        if (isCancelled()) {
          await sink.close();
          throw StateError('Cancelled');
        }
        sink.add(chunk);
      }
      await sink.flush();
      await sink.close();
      await temporary.rename(targetPath);
      saved++;
      onProgress(saved, fileNames.length, name);
    } finally {
      if (await temporary.exists()) await temporary.delete();
    }
  }
  return saved;
}
