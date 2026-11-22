import 'dart:js_interop';

import 'package:web/web.dart' as web;

const bool isWebPlatform = true;
const _draftKey = 'zero_data_draft_schema_v2';
const _langKey = 'zero_data_lang_v1';

String? loadDraft() {
  try {
    return web.window.localStorage.getItem(_draftKey);
  } catch (_) {
    return null;
  }
}

void saveDraft(String json) {
  try {
    web.window.localStorage.setItem(_draftKey, json);
  } catch (_) {}
}

String? loadLang() {
  try {
    return web.window.localStorage.getItem(_langKey);
  } catch (_) {
    return null;
  }
}

void saveLang(String code) {
  try {
    web.window.localStorage.setItem(_langKey, code);
  } catch (_) {}
}

JSFunction? _beforeUnloadHandler;

void setDirtyWarning(bool dirty) {
  if (!dirty) {
    if (_beforeUnloadHandler != null) {
      web.window.removeEventListener('beforeunload', _beforeUnloadHandler);
      _beforeUnloadHandler = null;
    }
    return;
  }
  if (_beforeUnloadHandler != null) return;
  _beforeUnloadHandler = ((web.BeforeUnloadEvent event) {
    event.preventDefault();
  }).toJS;
  web.window.addEventListener('beforeunload', _beforeUnloadHandler);
}

String currentRoute() => web.window.location.hash;

void pushRoute(String route) {
  if (web.window.location.hash != route) {
    web.window.location.hash = route;
  }
}

void Function() listenRoute(void Function(String) onRoute) {
  final handler = ((web.Event _) {
    onRoute(web.window.location.hash);
  }).toJS;
  web.window.addEventListener('hashchange', handler);
  return () => web.window.removeEventListener('hashchange', handler);
}
