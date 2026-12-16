/// Pure-Dart parser and formatter for inline Zero-Data procedural template syntax.
///
/// Converts human-friendly templates such as:
///   `Check [order|ticket] {order_id}`
/// into Zero-Data DSL AST expressions (`concat` / `choose` / `slot` / `fact` / `ref`)
/// and formats simple AST nodes back to readable inline template text.
library;

final _identifierRe = RegExp(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$');
final _prefixedVarRe = RegExp(
  r'^(fact|slot|ref|rule):([A-Za-z_][A-Za-z0-9_]{0,63})$',
);

/// Parses inline template syntax into a Zero-Data DSL AST node.
///
/// Supported constructs:
/// - `{name}` -> `{'fact': name}`, `{'slot': name}`, or `{'ref': name}`
///   according to [knownFacts], [knownSlots], [knownRules], and [preferFacts].
/// - `{fact:name}`, `{slot:name}`, `{ref:name}` -> explicit node kind.
/// - `[opt1|opt2|...]` -> `{'choose': [...]}` (recursive; requires at least one `|`).
/// - Backslash escapes `\{`, `\}`, `\[`, `\]`, `\|`, `\\` -> literal characters.
Object parseTemplateSyntax(
  String text, {
  Set<String> knownSlots = const {},
  Set<String> knownFacts = const {},
  Set<String> knownRules = const {},
  bool preferFacts = false,
}) {
  if (text.isEmpty) return '';
  final parts = _parseSequence(
    text,
    knownSlots: knownSlots,
    knownFacts: knownFacts,
    knownRules: knownRules,
    preferFacts: preferFacts,
  );
  if (parts.isEmpty) return '';
  if (parts.length == 1) return parts.first;
  return <String, dynamic>{'concat': parts};
}

List<Object> _parseSequence(
  String text, {
  required Set<String> knownSlots,
  required Set<String> knownFacts,
  required Set<String> knownRules,
  required bool preferFacts,
}) {
  final parts = <Object>[];
  final buffer = StringBuffer();

  void flushLiteral() {
    if (buffer.isEmpty) return;
    final literal = buffer.toString();
    buffer.clear();
    if (parts.isNotEmpty && parts.last is String) {
      parts[parts.length - 1] = '${parts.last}$literal';
    } else {
      parts.add(literal);
    }
  }

  var i = 0;
  while (i < text.length) {
    final ch = text[i];

    // Backslash escape for special syntax characters.
    if (ch == r'\' && i + 1 < text.length) {
      final next = text[i + 1];
      if (next == '{' ||
          next == '}' ||
          next == '[' ||
          next == ']' ||
          next == '|' ||
          next == r'\') {
        buffer.write(next);
        i += 2;
        continue;
      }
    }

    // Variable placeholder: {name} or {kind:name}.
    if (ch == '{') {
      final close = _findUnescaped(text, '}', i + 1);
      if (close != -1) {
        final inner = text.substring(i + 1, close).trim();
        final resolved = _resolveVariable(
          inner,
          knownSlots: knownSlots,
          knownFacts: knownFacts,
          knownRules: knownRules,
          preferFacts: preferFacts,
        );
        if (resolved != null) {
          flushLiteral();
          parts.add(resolved);
          i = close + 1;
          continue;
        }
      }
      buffer.write(ch);
      i++;
      continue;
    }

    // Inline alternatives: [opt1|opt2|...].
    if (ch == '[') {
      final close = _findMatchingBracket(text, i);
      if (close != -1) {
        final inner = text.substring(i + 1, close);
        final rawOptions = _splitTopLevelPipes(inner);
        if (rawOptions.length >= 2) {
          flushLiteral();
          final compiledOptions = <Object>[
            for (final opt in rawOptions)
              parseTemplateSyntax(
                opt.trim(),
                knownSlots: knownSlots,
                knownFacts: knownFacts,
                knownRules: knownRules,
                preferFacts: preferFacts,
              ),
          ];
          parts.add(<String, dynamic>{'choose': compiledOptions});
          i = close + 1;
          continue;
        }
      }
      buffer.write(ch);
      i++;
      continue;
    }

    buffer.write(ch);
    i++;
  }

  flushLiteral();
  return parts;
}

Map<String, dynamic>? _resolveVariable(
  String token, {
  required Set<String> knownSlots,
  required Set<String> knownFacts,
  required Set<String> knownRules,
  required bool preferFacts,
}) {
  final prefixed = _prefixedVarRe.firstMatch(token);
  if (prefixed != null) {
    final kind = prefixed.group(1)!;
    final name = prefixed.group(2)!;
    return <String, dynamic>{kind == 'rule' ? 'ref' : kind: name};
  }
  if (!_identifierRe.hasMatch(token)) return null;

  if (preferFacts) {
    if (knownFacts.contains(token)) return <String, dynamic>{'fact': token};
    if (knownRules.contains(token) && !knownSlots.contains(token)) {
      return <String, dynamic>{'ref': token};
    }
    return <String, dynamic>{'fact': token};
  }

  if (knownFacts.contains(token)) return <String, dynamic>{'fact': token};
  if (knownSlots.contains(token)) return <String, dynamic>{'slot': token};
  if (knownRules.contains(token)) return <String, dynamic>{'ref': token};
  return <String, dynamic>{'slot': token};
}

int _findUnescaped(String text, String target, int start) {
  for (var i = start; i < text.length; i++) {
    if (text[i] == r'\') {
      i++;
      continue;
    }
    if (text[i] == target) return i;
    if (text[i] == '{' || text[i] == '\n') return -1;
  }
  return -1;
}

int _findMatchingBracket(String text, int openIndex) {
  var depth = 0;
  for (var i = openIndex; i < text.length; i++) {
    if (text[i] == r'\') {
      i++;
      continue;
    }
    if (text[i] == '[') {
      depth++;
    } else if (text[i] == ']') {
      depth--;
      if (depth == 0) return i;
    }
  }
  return -1;
}

List<String> _splitTopLevelPipes(String inner) {
  final result = <String>[];
  final current = StringBuffer();
  var bracketDepth = 0;
  var braceDepth = 0;
  for (var i = 0; i < inner.length; i++) {
    final ch = inner[i];
    if (ch == r'\' && i + 1 < inner.length) {
      current.write(ch);
      current.write(inner[i + 1]);
      i++;
      continue;
    }
    if (ch == '[') {
      bracketDepth++;
    } else if (ch == ']') {
      if (bracketDepth > 0) bracketDepth--;
    } else if (ch == '{') {
      braceDepth++;
    } else if (ch == '}') {
      if (braceDepth > 0) braceDepth--;
    } else if (ch == '|' && bracketDepth == 0 && braceDepth == 0) {
      result.add(current.toString());
      current.clear();
      continue;
    }
    current.write(ch);
  }
  result.add(current.toString());
  return result;
}

/// Formats a simple Zero-Data DSL AST node (`String`, `concat`, `choose`, `slot`,
/// `fact`, `ref`) back into readable inline template syntax.
///
/// Returns `null` if [node] is `null` or uses advanced AST features (such as
/// weighted/bound `choose`, `if`, `optional`, `transform`, `op`, `markov`, etc.)
/// that require Expert mode.
String? formatTemplateSyntax(Object? node) {
  return _formatNode(node, insideChoose: false);
}

String? _formatNode(Object? node, {required bool insideChoose}) {
  if (node == null) return null;
  if (node is String) {
    if (insideChoose &&
        (node.contains('|') || node.contains('[') || node.contains(']'))) {
      return null;
    }
    return node;
  }
  if (node is! Map) return null;
  if (node.length != 1) return null;

  final key = node.keys.first;
  final value = node[key];

  if (key == 'slot' || key == 'fact' || key == 'ref') {
    if (value is String && _identifierRe.hasMatch(value)) {
      return '{$value}';
    }
    return null;
  }

  if (key == 'choose') {
    if (insideChoose) return null;
    if (value is! List || value.length < 2) return null;
    final rendered = <String>[];
    for (final item in value) {
      final formatted = _formatNode(item, insideChoose: true);
      if (formatted == null) return null;
      rendered.add(formatted);
    }
    return '[${rendered.join('|')}]';
  }

  if (key == 'concat') {
    if (value is! List) return null;
    final out = StringBuffer();
    for (final item in value) {
      final formatted = _formatNode(item, insideChoose: insideChoose);
      if (formatted == null) return null;
      out.write(formatted);
    }
    return out.toString();
  }

  return null;
}

/// Extracts all `{var_name}` identifiers referenced anywhere in [text].
///
/// Respects backslash escapes (`\{`) and explicit prefixes (`{fact:x}`,
/// `{slot:x}`, `{ref:x}`, `{rule:x}`). Preserves first-seen order.
Set<String> extractTemplateVars(String text) {
  final vars = <String>{};
  var i = 0;
  while (i < text.length) {
    final ch = text[i];
    if (ch == r'\' && i + 1 < text.length) {
      i += 2;
      continue;
    }
    if (ch == '{') {
      final close = _findUnescaped(text, '}', i + 1);
      if (close != -1) {
        final inner = text.substring(i + 1, close).trim();
        final prefixed = _prefixedVarRe.firstMatch(inner);
        if (prefixed != null) {
          vars.add(prefixed.group(2)!);
        } else if (_identifierRe.hasMatch(inner)) {
          vars.add(inner);
        }
        i = close + 1;
        continue;
      }
    }
    i++;
  }
  return vars;
}
