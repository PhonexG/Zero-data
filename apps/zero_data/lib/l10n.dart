import 'package:flutter/foundation.dart';

enum AppLang { en, uk }

final appLang = ValueNotifier<AppLang>(AppLang.en);

String tr(String en, String uk) => appLang.value == AppLang.uk ? uk : en;

void setAppLang(String code) {
  appLang.value = code == 'uk' ? AppLang.uk : AppLang.en;
}
