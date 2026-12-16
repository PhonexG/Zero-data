"""Algorithmic phonotactic synthesizer for offline text, names and handles.

Zero hardcoded word lists, zero name dictionaries, zero databases, zero LLM calls.
All outputs are constructed deterministically from compact locale phoneme classes
(consonant onsets, vowel nuclei, optional codas and phonetic suffix syllables).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

_ZIPF_EXPONENT = 1.15
_TEXT_MODES = {"word", "text", "sentence", "paragraph"}

_UK_TRANSLIT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "h",
    "ґ": "g",
    "д": "d",
    "е": "e",
    "є": "ie",
    "ж": "zh",
    "з": "z",
    "и": "y",
    "і": "i",
    "ї": "i",
    "й": "i",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "kh",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "shch",
    "ь": "",
    "ю": "iu",
    "я": "ia",
    "’": "",
    "'": "",
    "`": "",
}
_UK_TRANSLIT_START = {"є": "ye", "ї": "yi", "й": "y", "ю": "yu", "я": "ya"}


def transliterate_uk(text: str) -> str:
    """Transliterate Ukrainian Cyrillic text into ASCII Latin."""
    out: list[str] = []
    at_start = True
    for ch in text:
        low = ch.lower()
        if low in _UK_TRANSLIT:
            mapped = (
                _UK_TRANSLIT_START[low]
                if (at_start and low in _UK_TRANSLIT_START)
                else _UK_TRANSLIT[low]
            )
            if ch.isupper() and mapped:
                mapped = mapped[0].upper() + mapped[1:]
            out.append(mapped)
            at_start = False
        else:
            out.append(ch)
            at_start = not ch.isalnum()
    return "".join(out)


@dataclass(frozen=True)
class _LocalePhonemes:
    # Pre-weighted phoneme arrays (common phonemes repeated) for O(N) C-speed indexing.
    onsets: np.ndarray
    medial_onsets: np.ndarray
    nuclei: np.ndarray
    name_nuclei: np.ndarray
    codas: np.ndarray
    light_codas: np.ndarray
    stem_codas: np.ndarray
    vowel_surname_suffixes: np.ndarray
    cons_surname_suffixes: np.ndarray


def _arr(items: tuple[str, ...]) -> np.ndarray:
    return np.asarray(items, dtype=f"<U{max(len(x) for x in items) or 1}")


_PROFILES: dict[str, _LocalePhonemes] = {
    "en": _LocalePhonemes(
        onsets=_arr(
            (
                "",
                "",
                "b",
                "b",
                "c",
                "c",
                "d",
                "d",
                "f",
                "f",
                "g",
                "h",
                "h",
                "j",
                "k",
                "l",
                "l",
                "m",
                "m",
                "n",
                "n",
                "p",
                "p",
                "r",
                "r",
                "s",
                "s",
                "s",
                "t",
                "t",
                "t",
                "v",
                "w",
                "w",
                "z",
                "br",
                "ch",
                "cl",
                "cr",
                "dr",
                "fl",
                "fr",
                "gr",
                "pl",
                "pr",
                "sh",
                "st",
                "th",
                "tr",
            )
        ),
        medial_onsets=_arr(
            (
                "b",
                "c",
                "d",
                "d",
                "f",
                "g",
                "k",
                "l",
                "l",
                "m",
                "m",
                "n",
                "n",
                "p",
                "r",
                "r",
                "s",
                "s",
                "t",
                "t",
                "v",
                "z",
                "ch",
                "sh",
                "th",
                "br",
                "dr",
                "gr",
                "pr",
                "st",
                "tr",
            )
        ),
        nuclei=_arr(
            (
                "a",
                "a",
                "a",
                "a",
                "e",
                "e",
                "e",
                "e",
                "i",
                "i",
                "i",
                "o",
                "o",
                "o",
                "u",
                "u",
                "ai",
                "ea",
                "ie",
                "ou",
            )
        ),
        name_nuclei=_arr(
            ("a", "a", "a", "a", "e", "e", "e", "i", "i", "i", "o", "o", "o", "u")
        ),
        codas=_arr(
            (
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "n",
                "n",
                "r",
                "r",
                "l",
                "l",
                "s",
                "s",
                "t",
                "t",
                "d",
                "m",
                "k",
                "p",
                "nd",
                "nt",
                "st",
                "rt",
                "lt",
                "rn",
                "ng",
                "th",
            )
        ),
        light_codas=_arr(("", "", "", "", "", "", "", "", "n", "r", "l", "s", "m")),
        stem_codas=_arr(("n", "r", "l", "s", "t", "d", "m", "k", "v", "p", "b", "g")),
        vowel_surname_suffixes=_arr(
            (
                "on",
                "er",
                "en",
                "in",
                "an",
                "or",
                "ar",
                "el",
                "al",
                "ey",
                "et",
                "ot",
                "is",
                "as",
                "os",
            )
        ),
        cons_surname_suffixes=_arr(
            (
                "ton",
                "son",
                "den",
                "len",
                "ren",
                "ven",
                "mer",
                "ner",
                "ter",
                "ber",
                "ker",
                "ley",
                "man",
                "lin",
                "ron",
            )
        ),
    ),
    "uk": _LocalePhonemes(
        onsets=_arr(
            (
                "",
                "",
                "б",
                "б",
                "в",
                "в",
                "г",
                "д",
                "д",
                "ж",
                "з",
                "з",
                "к",
                "к",
                "л",
                "л",
                "м",
                "м",
                "н",
                "н",
                "п",
                "п",
                "р",
                "р",
                "с",
                "с",
                "т",
                "т",
                "ф",
                "х",
                "ц",
                "ч",
                "ш",
                "бр",
                "вр",
                "гр",
                "др",
                "кр",
                "пр",
                "тр",
                "сл",
                "ст",
                "сп",
                "ск",
                "св",
                "зв",
            )
        ),
        medial_onsets=_arr(
            (
                "б",
                "в",
                "в",
                "г",
                "д",
                "д",
                "ж",
                "з",
                "к",
                "к",
                "л",
                "л",
                "м",
                "м",
                "н",
                "н",
                "п",
                "р",
                "р",
                "с",
                "с",
                "т",
                "т",
                "х",
                "ц",
                "ч",
                "ш",
                "бр",
                "гр",
                "др",
                "кр",
                "пр",
                "ст",
                "тр",
            )
        ),
        nuclei=_arr(
            (
                "а",
                "а",
                "а",
                "а",
                "о",
                "о",
                "о",
                "о",
                "е",
                "е",
                "е",
                "и",
                "и",
                "і",
                "і",
                "у",
                "у",
                "я",
                "ю",
            )
        ),
        name_nuclei=_arr(
            ("а", "а", "а", "а", "о", "о", "о", "е", "е", "и", "и", "і", "і", "у", "я")
        ),
        codas=_arr(
            (
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "н",
                "н",
                "р",
                "р",
                "л",
                "с",
                "т",
                "к",
                "м",
                "в",
                "д",
                "п",
                "х",
                "й",
                "ст",
                "нт",
                "рк",
                "ск",
            )
        ),
        light_codas=_arr(("", "", "", "", "", "", "", "", "", "н", "р", "л", "в", "м")),
        stem_codas=_arr(("н", "р", "л", "с", "т", "к", "м", "в", "д", "п", "б", "з")),
        vowel_surname_suffixes=_arr(
            (
                "енко",
                "ук",
                "юк",
                "ович",
                "евич",
                "ин",
                "ін",
                "ів",
                "ак",
                "як",
                "ик",
                "ор",
                "ар",
                "ець",
            )
        ),
        cons_surname_suffixes=_arr(
            (
                "чук",
                "ський",
                "цький",
                "ник",
                "ченко",
                "ненко",
                "ренко",
            )
        ),
    ),
}

_PUNCTUATION = (
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    ".",
    "?",
    "?",
    "!",
    "!",
)


def _profile(locale: str) -> _LocalePhonemes:
    if locale not in _PROFILES:
        raise ValueError(f"Unsupported locale: {locale!r} (expected 'en' or 'uk')")
    return _PROFILES[locale]


def _capitalize(word: str) -> str:
    return word[0].upper() + word[1:] if word else word


def _join_syllables(parts: list[str]) -> str:
    if len(parts) == 1:
        return parts[0]
    out = parts[0]
    for nxt in parts[1:]:
        if not nxt:
            continue
        if out and out[-1] == nxt[0]:
            out += nxt[1:]
        else:
            out += nxt
    return out


def build_lexicon(
    rng: np.random.Generator,
    locale: str = "en",
    size: int = 2048,
) -> tuple[np.ndarray, np.ndarray]:
    """Build a deterministic Zipf-weighted lexicon of pronounceable 1-4 syllable stems."""
    prof = _profile(locale)
    if size <= 0:
        return np.empty(0, dtype=str), np.empty(0, dtype=np.float64)

    # Zipf's law of abbreviation: high-rank (most frequent) stems skew shorter (1-2 syllables).
    n_short = max(1, int(size * 0.15))
    n_mid = max(0, int(size * 0.50))
    n_long = max(0, size - n_short - n_mid)

    syl_counts = np.empty(size, dtype=np.int8)
    syl_counts[:n_short] = rng.integers(1, 3, size=n_short, dtype=np.int8)
    if n_mid:
        syl_counts[n_short : n_short + n_mid] = rng.integers(1, 4, size=n_mid, dtype=np.int8)
    if n_long:
        syl_counts[n_short + n_mid :] = rng.integers(2, 5, size=n_long, dtype=np.int8)

    add = np.strings.add
    o0 = prof.onsets[rng.integers(0, len(prof.onsets), size=size)]
    nu0 = prof.nuclei[rng.integers(0, len(prof.nuclei), size=size)]
    lc0 = prof.light_codas[rng.integers(0, len(prof.light_codas), size=size)]
    cf = prof.codas[rng.integers(0, len(prof.codas), size=size)]

    # First syllable: for 1-syllable stems use final coda (non-empty if onset is empty).
    one_mask = syl_counts == 1
    empty_one = one_mask & (o0 == "") & (cf == "")
    if empty_one.any():
        cf = cf.copy()
        cf[empty_one] = prof.stem_codas[
            rng.integers(0, len(prof.stem_codas), size=int(empty_one.sum()))
        ]
    stems = add(add(o0, nu0), np.where(one_mask, cf, lc0))

    for step in (2, 3, 4):
        active = syl_counts >= step
        if not active.any():
            break
        n_act = int(active.sum())
        mo = prof.medial_onsets[rng.integers(0, len(prof.medial_onsets), size=n_act)]
        nu = prof.nuclei[rng.integers(0, len(prof.nuclei), size=n_act)]
        is_last = syl_counts[active] == step
        coda = np.where(
            is_last,
            cf[active],
            prof.light_codas[rng.integers(0, len(prof.light_codas), size=n_act)],
        )
        part = add(add(mo, nu), coda)
        full_part = np.zeros(size, dtype=part.dtype)
        full_part[active] = part
        stems = add(stems, full_part)

    ranks = np.arange(1, size + 1, dtype=np.float64)
    weights = np.power(ranks, -_ZIPF_EXPONENT)
    weights /= weights.sum()
    return stems, weights


def _sample_words_from_lexicon(
    rng: np.random.Generator,
    count: int,
    stems: np.ndarray,
    cdf: np.ndarray,
) -> np.ndarray:
    if count <= 0:
        return np.empty(0, dtype=str)
    idx = np.searchsorted(cdf, rng.random(count), side="right")
    return stems[np.minimum(idx, len(stems) - 1)]


def synthesize_words(
    rng: np.random.Generator,
    count: int,
    locale: str = "en",
) -> np.ndarray:
    """Synthesize vectorized Zipf-weighted pronounceable words."""
    _profile(locale)
    if count <= 0:
        return np.empty(0, dtype=str)
    stems, weights = build_lexicon(rng, locale)
    cdf = np.cumsum(weights)
    return _sample_words_from_lexicon(rng, count, stems, cdf)


def _format_sentence(
    words: list[str],
    punct: str,
    add_comma: bool,
    comma_seed: int,
) -> str:
    n = len(words)
    if n == 0:
        return ""
    tokens = list(words)
    tokens[0] = _capitalize(tokens[0])
    if n >= 5 and add_comma:
        pos = 1 + (comma_seed % (n - 3))
        tokens[pos] = tokens[pos] + ","
    return " ".join(tokens) + punct


def _split_paragraph_lengths(
    total_words: int,
    rng: np.random.Generator,
) -> list[int]:
    if total_words <= 12:
        return [total_words]
    n_sents = min(6, max(3, round(total_words / 11)))
    n_sents = min(n_sents, total_words // 3)
    if n_sents <= 1:
        return [total_words]
    base, rem = divmod(total_words, n_sents)
    lengths = [base + (1 if i < rem else 0) for i in range(n_sents)]
    if base >= 5:
        for i in range(0, n_sents - 1, 2):
            delta = int(rng.integers(-2, 3))
            if lengths[i] + delta >= 3 and lengths[i + 1] - delta >= 3:
                lengths[i] += delta
                lengths[i + 1] -= delta
    return lengths


def synthesize_text(
    rng: np.random.Generator,
    count: int,
    locale: str = "en",
    min_words: int | None = None,
    max_words: int | None = None,
    mode: str = "text",
) -> np.ndarray:
    """Synthesize words, phrases, punctuated sentences or multi-sentence paragraphs."""
    _profile(locale)
    if mode not in _TEXT_MODES:
        raise ValueError(f"Unsupported text mode: {mode!r}")
    if count <= 0:
        return np.empty(0, dtype=str)

    stems, weights = build_lexicon(rng, locale)
    cdf = np.cumsum(weights)

    if mode == "word":
        return _sample_words_from_lexicon(rng, count, stems, cdf)

    if mode == "paragraph" and min_words is None and max_words is None:
        sent_counts = rng.integers(3, 7, size=count).tolist()
        total_sents = sum(sent_counts)
        sent_lengths = rng.integers(7, 15, size=total_sents).tolist()
        total_words = sum(sent_lengths)
        all_words = _sample_words_from_lexicon(rng, total_words, stems, cdf).tolist()
        punct_idx = rng.integers(0, len(_PUNCTUATION), size=total_sents).tolist()
        comma_flags = (rng.random(total_sents) < 0.20).tolist()
        comma_seeds = rng.integers(0, 64, size=total_sents).tolist()

        sentences: list[str] = []
        w_pos = 0
        for s_i in range(total_sents):
            s_len = sent_lengths[s_i]
            sentences.append(
                _format_sentence(
                    all_words[w_pos : w_pos + s_len],
                    _PUNCTUATION[punct_idx[s_i]],
                    comma_flags[s_i],
                    comma_seeds[s_i],
                )
            )
            w_pos += s_len

        paragraphs: list[str] = []
        s_pos = 0
        for sc in sent_counts:
            paragraphs.append(" ".join(sentences[s_pos : s_pos + sc]))
            s_pos += sc
        return np.asarray(paragraphs)

    defaults = {"text": (3, 6), "sentence": (8, 14), "paragraph": (40, 70)}
    default_low, default_high = defaults[mode]
    high = max_words if max_words is not None else max(default_high, min_words or default_low)
    low = min_words if min_words is not None else min(default_low, high)
    if low > high:
        high = low

    lengths = rng.integers(low, high + 1, size=count).tolist()
    total_words = sum(lengths)
    all_words = _sample_words_from_lexicon(rng, total_words, stems, cdf).tolist()

    if mode == "text":
        out: list[str] = []
        pos = 0
        for length in lengths:
            out.append(" ".join(all_words[pos : pos + length]))
            pos += length
        return np.asarray(out)

    if mode == "sentence":
        punct_idx = rng.integers(0, len(_PUNCTUATION), size=count).tolist()
        comma_flags = (rng.random(count) < 0.20).tolist()
        comma_seeds = rng.integers(0, 64, size=count).tolist()
        out = []
        pos = 0
        for i, length in enumerate(lengths):
            out.append(
                _format_sentence(
                    all_words[pos : pos + length],
                    _PUNCTUATION[punct_idx[i]],
                    comma_flags[i],
                    comma_seeds[i],
                )
            )
            pos += length
        return np.asarray(out)

    # Bounded paragraph mode (explicit min_words and/or max_words).
    out = []
    pos = 0
    for length in lengths:
        sent_lens = _split_paragraph_lengths(length, rng)
        n_s = len(sent_lens)
        p_idx = rng.integers(0, len(_PUNCTUATION), size=n_s).tolist()
        c_flags = (rng.random(n_s) < 0.20).tolist()
        c_seeds = rng.integers(0, 64, size=n_s).tolist()
        sents: list[str] = []
        for s_i, s_len in enumerate(sent_lens):
            sents.append(
                _format_sentence(
                    all_words[pos : pos + s_len],
                    _PUNCTUATION[p_idx[s_i]],
                    c_flags[s_i],
                    c_seeds[s_i],
                )
            )
            pos += s_len
        out.append(" ".join(sents))
    return np.asarray(out)


def _synthesize_name_parts(
    rng: np.random.Generator,
    count: int,
    locale: str,
) -> tuple[list[str], list[str]]:
    prof = _profile(locale)
    if count <= 0:
        return [], []

    onsets = prof.onsets.tolist()
    m_onsets = prof.medial_onsets.tolist()
    nuclei = prof.name_nuclei.tolist()
    light_codas = prof.light_codas.tolist()
    stem_codas = prof.stem_codas.tolist()
    v_suffs = prof.vowel_surname_suffixes.tolist()
    c_suffs = prof.cons_surname_suffixes.tolist()

    # Given names: 2-3 syllables.
    g_syls = rng.integers(2, 4, size=count).tolist()
    g_o0 = rng.integers(0, len(onsets), size=count).tolist()
    g_om = rng.integers(0, len(m_onsets), size=(count, 2)).tolist()
    g_nu = rng.integers(0, len(nuclei), size=(count, 3)).tolist()
    g_lc = rng.integers(0, len(light_codas), size=(count, 3)).tolist()

    firsts: list[str] = []
    for i in range(count):
        k = g_syls[i]
        nu_row = g_nu[i]
        lc_row = g_lc[i]
        om_row = g_om[i]
        parts = [onsets[g_o0[i]] + nuclei[nu_row[0]] + light_codas[lc_row[0]]]
        parts.append(m_onsets[om_row[0]] + nuclei[nu_row[1]] + light_codas[lc_row[1]])
        if k == 3:
            parts.append(m_onsets[om_row[1]] + nuclei[nu_row[2]] + light_codas[lc_row[2]])
        firsts.append(_capitalize(_join_syllables(parts)))

    # Surnames: 1-2 stem syllables + 1 locale-appropriate phonetic suffix syllable (2-3 total).
    s_stem_syls = rng.integers(1, 3, size=count).tolist()
    s_o0 = rng.integers(0, len(onsets), size=count).tolist()
    s_om = rng.integers(0, len(m_onsets), size=count).tolist()
    s_nu = rng.integers(0, len(nuclei), size=(count, 2)).tolist()
    s_lc = rng.integers(0, len(light_codas), size=count).tolist()
    s_sc = rng.integers(0, len(stem_codas), size=count).tolist()
    use_cons_suff = (rng.random(count) < 0.35).tolist()
    vs_idx = rng.integers(0, len(v_suffs), size=count).tolist()
    cs_idx = rng.integers(0, len(c_suffs), size=count).tolist()

    lasts: list[str] = []
    for i in range(count):
        nu_row = s_nu[i]
        if s_stem_syls[i] == 1:
            stem_parts = [onsets[s_o0[i]] + nuclei[nu_row[0]]]
        else:
            stem_parts = [
                onsets[s_o0[i]] + nuclei[nu_row[0]] + light_codas[s_lc[i]],
                m_onsets[s_om[i]] + nuclei[nu_row[1]],
            ]
        if use_cons_suff[i]:
            stem_parts.append(c_suffs[cs_idx[i]])
        else:
            stem_parts[-1] = stem_parts[-1] + stem_codas[s_sc[i]]
            stem_parts.append(v_suffs[vs_idx[i]])
        lasts.append(_capitalize(_join_syllables(stem_parts)))

    return firsts, lasts


def synthesize_names(
    rng: np.random.Generator,
    count: int,
    locale: str = "en",
) -> np.ndarray:
    """Synthesize capitalized 2-3 syllable given name + 2-3 syllable surname pairs."""
    _profile(locale)
    if count <= 0:
        return np.empty(0, dtype=str)
    firsts, lasts = _synthesize_name_parts(rng, count, locale)
    return np.asarray([f"{first} {last}" for first, last in zip(firsts, lasts, strict=True)])


def synthesize_handles(
    rng: np.random.Generator,
    count: int,
    locale: str = "en",
) -> np.ndarray:
    """Synthesize clean lowercase ASCII handles (transliterated for Ukrainian)."""
    _profile(locale)
    if count <= 0:
        return np.empty(0, dtype=str)
    firsts, lasts = _synthesize_name_parts(rng, count, locale)
    styles = rng.integers(0, 5, size=count).tolist()
    nums = rng.integers(10, 100, size=count).tolist()
    handles: list[str] = []
    for first, last, style, num in zip(firsts, lasts, styles, nums, strict=True):
        f_clean = re.sub(r"[^a-z0-9]+", "", transliterate_uk(first).lower()) or "a"
        l_clean = re.sub(r"[^a-z0-9]+", "", transliterate_uk(last).lower()) or "b"
        if style == 0:
            handles.append(f"{f_clean}.{l_clean}")
        elif style == 1:
            handles.append(f"{f_clean}_{l_clean}")
        elif style == 2:
            handles.append(f"{f_clean[0]}.{l_clean}")
        elif style == 3:
            handles.append(f"{f_clean}.{l_clean}{num}")
        else:
            handles.append(f"{f_clean}_{l_clean}{num}")
    return np.asarray(handles)
