import 'package:flutter/material.dart';

const ink = Color(0xff0d141b);
const panel = Color(0xff141e28);
const mint = Color(0xff8de9c4);
const muted = Color(0xff91a4b5);
const stroke = Color(0xff283744);

ThemeData workspaceTheme() => ThemeData(
  brightness: Brightness.dark,
  useMaterial3: true,
  colorScheme: ColorScheme.fromSeed(
    seedColor: mint,
    brightness: Brightness.dark,
    primary: mint,
    onPrimary: ink,
    surface: panel,
  ),
  scaffoldBackgroundColor: ink,
  canvasColor: panel,
  textTheme: const TextTheme(
    headlineLarge: TextStyle(
      fontSize: 34,
      fontWeight: FontWeight.w700,
      letterSpacing: -1,
    ),
    headlineMedium: TextStyle(
      fontSize: 28,
      fontWeight: FontWeight.w700,
      letterSpacing: -0.6,
    ),
    titleLarge: TextStyle(fontSize: 20, fontWeight: FontWeight.w600),
    titleMedium: TextStyle(fontSize: 15, fontWeight: FontWeight.w600),
    bodyMedium: TextStyle(fontSize: 14, height: 1.45),
    bodySmall: TextStyle(fontSize: 12, height: 1.45, color: muted),
  ),
  dividerColor: stroke,
  cardTheme: const CardThemeData(
    color: panel,
    elevation: 0,
    margin: EdgeInsets.zero,
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.all(Radius.circular(18)),
      side: BorderSide(color: stroke),
    ),
  ),
  inputDecorationTheme: InputDecorationTheme(
    filled: true,
    fillColor: ink.withValues(alpha: 0.5),
    isDense: true,
    contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 16),
    border: OutlineInputBorder(
      borderRadius: BorderRadius.circular(10),
      borderSide: const BorderSide(color: stroke),
    ),
    enabledBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(10),
      borderSide: const BorderSide(color: stroke),
    ),
    focusedBorder: OutlineInputBorder(
      borderRadius: BorderRadius.circular(10),
      borderSide: const BorderSide(color: mint, width: 1.4),
    ),
    labelStyle: const TextStyle(color: muted, fontSize: 13),
  ),
  filledButtonTheme: FilledButtonThemeData(
    style: FilledButton.styleFrom(
      padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 18),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
    ),
  ),
  outlinedButtonTheme: OutlinedButtonThemeData(
    style: OutlinedButton.styleFrom(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 17),
      side: const BorderSide(color: stroke),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
    ),
  ),
  dialogTheme: const DialogThemeData(backgroundColor: panel),
  popupMenuTheme: PopupMenuThemeData(
    color: panel,
    surfaceTintColor: Colors.transparent,
    shape: RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(12),
      side: const BorderSide(color: stroke),
    ),
  ),
  chipTheme: const ChipThemeData(side: BorderSide(color: stroke)),
  tooltipTheme: const TooltipThemeData(
    waitDuration: Duration(milliseconds: 300),
  ),
);

class SectionCard extends StatelessWidget {
  const SectionCard({super.key, required this.child, this.padding = 22});
  final Widget child;
  final double padding;
  @override
  Widget build(BuildContext context) => Card(
    child: Padding(padding: EdgeInsets.all(padding), child: child),
  );
}

class Eyebrow extends StatelessWidget {
  const Eyebrow(this.text, {super.key});
  final String text;
  @override
  Widget build(BuildContext context) => Text(
    text.toUpperCase(),
    style: const TextStyle(
      color: mint,
      fontSize: 11,
      fontWeight: FontWeight.w700,
      letterSpacing: 1.8,
    ),
  );
}

class HelpTip extends StatelessWidget {
  const HelpTip(this.message, {super.key});
  final String message;
  @override
  Widget build(BuildContext context) => Tooltip(
    message: message,
    child: const Padding(
      padding: EdgeInsets.all(2),
      child: Icon(Icons.help_outline, size: 16, color: muted),
    ),
  );
}

class InfoNote extends StatelessWidget {
  const InfoNote(this.text, {super.key, this.warning = false});
  final String text;
  final bool warning;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(
      color: (warning ? Colors.amber : mint).withValues(alpha: 0.06),
      borderRadius: BorderRadius.circular(10),
    ),
    child: Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(
          warning ? Icons.info_outline : Icons.lightbulb_outline,
          size: 17,
          color: warning ? Colors.amber : mint,
        ),
        const SizedBox(width: 9),
        Expanded(
          child: Text(
            text,
            style: const TextStyle(fontSize: 12, height: 1.5, color: muted),
          ),
        ),
      ],
    ),
  );
}

String compactNumber(num value) {
  if (value >= 1e9) {
    return '${(value / 1e9).toStringAsFixed(value % 1e9 == 0 ? 0 : 1)}B';
  }
  if (value >= 1e6) {
    return '${(value / 1e6).toStringAsFixed(value % 1e6 == 0 ? 0 : 1)}M';
  }
  if (value >= 1e3) {
    return '${(value / 1e3).toStringAsFixed(value % 1e3 == 0 ? 0 : 1)}k';
  }
  return '$value';
}

String groupedNumber(num value) => value.round().toString().replaceAllMapped(
  RegExp(r'(\d)(?=(\d{3})+$)'),
  (m) => '${m[1]},',
);

String byteSize(num bytes) {
  if (bytes >= 1024 * 1024 * 1024) {
    return '${(bytes / (1024 * 1024 * 1024)).toStringAsFixed(1)} GiB';
  }
  if (bytes >= 1024 * 1024) {
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MiB';
  }
  if (bytes >= 1024) return '${(bytes / 1024).toStringAsFixed(1)} KiB';
  return '$bytes B';
}

String durationLabel(num seconds) {
  if (seconds >= 3600) return '${(seconds / 3600).toStringAsFixed(1)} h';
  if (seconds >= 60) return '${(seconds / 60).toStringAsFixed(1)} min';
  return '${seconds.toStringAsFixed(1)} s';
}
