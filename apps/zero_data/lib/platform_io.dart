import 'dart:convert';
import 'dart:io';

const bool isWebPlatform = false;

String? loadDraft() => null;

void saveDraft(String json) {}

File? _prefsFile() {
  try {
    final home = Platform.environment['HOME'];
    if (home == null || home.isEmpty) return null;
    final xdg = Platform.environment['XDG_CONFIG_HOME'];
    final dir = xdg != null && xdg.isNotEmpty
        ? '$xdg/zero-data'
        : '$home/.config/zero-data';
    return File('$dir/prefs.json');
  } catch (_) {
    return null;
  }
}

String? loadLang() {
  try {
    final file = _prefsFile();
    if (file == null || !file.existsSync()) return null;
    final data = jsonDecode(file.readAsStringSync());
    return data is Map ? data['lang'] as String? : null;
  } catch (_) {
    return null;
  }
}

void saveLang(String code) {
  try {
    final file = _prefsFile();
    if (file == null) return;
    file.parent.createSync(recursive: true);
    file.writeAsStringSync(jsonEncode({'lang': code}));
  } catch (_) {}
}

void setDirtyWarning(bool dirty) {}

String currentRoute() => '';

void pushRoute(String route) {}

void Function() listenRoute(void Function(String) onRoute) => () {};
