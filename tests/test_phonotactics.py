"""Tests for the algorithmic phonotactic text, name and handle synthesizer."""

from __future__ import annotations

import re
import time
from collections import Counter

import numpy as np
import pytest

from zero_data.ai import build_system_prompt
from zero_data.engine import DataGenerator
from zero_data.phonotactics import (
    build_lexicon,
    synthesize_handles,
    synthesize_names,
    synthesize_text,
    synthesize_words,
)
from zero_data.schema import ConfigError, normalize_config

_EN_WORD_RE = re.compile(r"\A[a-z]+\Z")
_UK_WORD_RE = re.compile(r"\A[а-яіїєґ]+\Z")
_EN_NAME_RE = re.compile(r"\A[A-Z][a-z]+ [A-Z][a-z]+\Z")
_UK_NAME_RE = re.compile(r"\A[А-ЯІЇЄҐ][а-яіїєґ]+ [А-ЯІЇЄҐ][а-яіїєґ]+\Z")
_HANDLE_RE = re.compile(r"\A[a-z][a-z0-9._]*[a-z0-9]\Z")


def _schema(fields: list[dict], rows: int = 20, seed: int = 42) -> dict:
    return {
        "version": 2,
        "project_name": "phonotactics_test",
        "format": "jsonl",
        "seed": seed,
        "tables": [{"name": "items", "rows_count": rows, "fields": fields}],
    }


@pytest.mark.parametrize("locale,word_re", [("en", _EN_WORD_RE), ("uk", _UK_WORD_RE)])
def test_build_lexicon_alphabet_zipf_and_speed(locale, word_re):
    rng = np.random.default_rng(123)
    t0 = time.perf_counter()
    stems, weights = build_lexicon(rng, locale, size=2048)
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert len(stems) == 2048
    assert len(weights) == 2048
    assert elapsed_ms < 25.0  # Generous CI ceiling; typically <2 ms
    assert np.isclose(weights.sum(), 1.0)
    # Zipf exponent s ~= 1.15: w[0] / w[9] == 10 ** 1.15
    assert np.isclose(weights[0] / weights[9], 10**1.15, rtol=1e-6)
    assert all(word_re.fullmatch(str(w)) for w in stems)


def test_build_lexicon_zero_and_invalid_locale():
    rng = np.random.default_rng(1)
    stems, weights = build_lexicon(rng, "en", size=0)
    assert len(stems) == 0
    assert len(weights) == 0
    with pytest.raises(ValueError, match="Unsupported locale"):
        build_lexicon(rng, "fr")


@pytest.mark.parametrize("locale", ["en", "uk"])
def test_determinism_across_all_synthesizers(locale):
    a_words = synthesize_words(np.random.default_rng(77), 50, locale)
    b_words = synthesize_words(np.random.default_rng(77), 50, locale)
    assert np.array_equal(a_words, b_words)

    for mode in ("word", "text", "sentence", "paragraph"):
        a_txt = synthesize_text(np.random.default_rng(77), 15, locale, None, None, mode)
        b_txt = synthesize_text(np.random.default_rng(77), 15, locale, None, None, mode)
        assert np.array_equal(a_txt, b_txt)

    a_names = synthesize_names(np.random.default_rng(77), 50, locale)
    b_names = synthesize_names(np.random.default_rng(77), 50, locale)
    assert np.array_equal(a_names, b_names)

    a_handles = synthesize_handles(np.random.default_rng(77), 50, locale)
    b_handles = synthesize_handles(np.random.default_rng(77), 50, locale)
    assert np.array_equal(a_handles, b_handles)


@pytest.mark.parametrize("count", [0, 1, 10_000])
def test_counts_zero_one_and_ten_thousand(count):
    words = synthesize_words(np.random.default_rng(11), count, "en")
    names = synthesize_names(np.random.default_rng(11), count, "uk")
    handles = synthesize_handles(np.random.default_rng(11), count, "uk")
    texts = synthesize_text(np.random.default_rng(11), count, "en", 2, 4, "sentence")

    assert len(words) == count
    assert len(names) == count
    assert len(handles) == count
    assert len(texts) == count


def test_zipf_frequency_skew():
    words = synthesize_words(np.random.default_rng(99), 10_000, "en").tolist()
    counts = Counter(words)
    ranked = [c for _, c in counts.most_common()]
    # Top-10 most frequent words should carry a substantial Zipf share.
    assert sum(ranked[:10]) > sum(ranked[-100:])
    assert ranked[0] > ranked[min(50, len(ranked) - 1)] * 3


@pytest.mark.parametrize("locale", ["en", "uk"])
def test_sentence_and_paragraph_formatting(locale):
    sentences = synthesize_text(
        np.random.default_rng(42), 400, locale, 8, 14, "sentence"
    ).tolist()
    comma_count = 0
    end_puncts = set()
    for s in sentences:
        assert s[0].isupper()
        assert s[-1] in ".?!"
        end_puncts.add(s[-1])
        tokens = s[:-1].split(" ")
        assert 8 <= len(tokens) <= 14
        if "," in s:
            comma_count += 1
            # Comma never at first or last word.
            assert not tokens[0].endswith(",")
            assert not tokens[-1].endswith(",")
    assert end_puncts == {".", "?", "!"}
    # ~20% comma rate across 400 sentences (expected ~80).
    assert 40 <= comma_count <= 130

    paragraphs = synthesize_text(
        np.random.default_rng(42), 50, locale, None, None, "paragraph"
    ).tolist()
    for p in paragraphs:
        assert p[0].isupper()
        assert p[-1] in ".?!"
        sent_count = sum(p.count(ch) for ch in ".?!")
        assert 3 <= sent_count <= 6


@pytest.mark.parametrize("mode", ["word", "text", "sentence", "paragraph"])
def test_min_words_equals_max_words_and_one_word(mode):
    one = synthesize_text(np.random.default_rng(5), 25, "en", 1, 1, mode).tolist()
    assert len(one) == 25
    for item in one:
        words = item.rstrip(".?!").split()
        assert len(words) == 1
        assert "," not in item

    exact = synthesize_text(np.random.default_rng(5), 25, "uk", 4, 4, mode).tolist()
    expected = 1 if mode == "word" else 4
    for item in exact:
        words = item.rstrip(".?!").split()
        assert len(words) == expected
        assert "," not in item  # <5 words -> no mid-sentence comma


@pytest.mark.parametrize("locale,name_re", [("en", _EN_NAME_RE), ("uk", _UK_NAME_RE)])
def test_names_and_handles_quality(locale, name_re):
    names = synthesize_names(np.random.default_rng(7), 200, locale).tolist()
    assert all(name_re.fullmatch(n) for n in names)
    assert len(set(names)) > 180

    handles = synthesize_handles(np.random.default_rng(7), 200, locale).tolist()
    assert all(h.isascii() and _HANDLE_RE.fullmatch(h) for h in handles)
    assert all(".." not in h for h in handles)


def test_engine_phonotactics_without_words_or_names():
    cfg = _schema(
        [
            {"name": "id", "type": "integer", "generator": "sequence", "primary_key": True},
            {"name": "w_en", "generator": "text", "params": {"semantic_type": "word"}},
            {"name": "t_uk", "generator": "text", "params": {"locale": "uk"}},
            {"name": "s_en", "generator": "text", "params": {"semantic_type": "sentence"}},
            {
                "name": "p_uk",
                "generator": "text",
                "params": {"semantic_type": "paragraph", "locale": "uk"},
            },
            {"name": "name_en", "generator": "name"},
            {"name": "name_uk", "generator": "name", "params": {"locale": "uk"}},
            {
                "name": "email_en",
                "generator": "text",
                "params": {"semantic_type": "email", "domain": "acme.test"},
            },
            {
                "name": "email_uk",
                "generator": "text",
                "params": {"semantic_type": "email", "locale": "uk", "domain": "demo.invalid"},
            },
            {
                "name": "user_en",
                "generator": "text",
                "params": {"semantic_type": "username"},
            },
            {
                "name": "user_uk",
                "generator": "text",
                "params": {"semantic_type": "username", "locale": "uk"},
            },
        ],
        rows=25,
    )
    rows = DataGenerator(cfg).preview(25)["items"]
    assert len(rows) == 25
    for r in rows:
        assert _EN_WORD_RE.fullmatch(r["w_en"])
        assert all(_UK_WORD_RE.fullmatch(w) for w in r["t_uk"].split())
        assert r["s_en"][0].isupper() and r["s_en"][-1] in ".?!"
        assert r["p_uk"][0].isupper() and r["p_uk"][-1] in ".?!"
        assert _EN_NAME_RE.fullmatch(r["name_en"])
        assert _UK_NAME_RE.fullmatch(r["name_uk"])
        local_en, dom_en = r["email_en"].split("@")
        assert dom_en == "acme.test" and _HANDLE_RE.fullmatch(local_en)
        local_uk, dom_uk = r["email_uk"].split("@")
        assert dom_uk == "demo.invalid" and _HANDLE_RE.fullmatch(local_uk)
        assert _HANDLE_RE.fullmatch(r["user_en"])
        assert _HANDLE_RE.fullmatch(r["user_uk"])


def test_explicit_override_precedence_and_strict_validation():
    cfg = _schema(
        [
            {
                "name": "custom_text",
                "generator": "text",
                "params": {"words": ["alpha", "beta"], "min_words": 2, "max_words": 2},
            },
            {
                "name": "custom_choices",
                "generator": "text",
                "params": {"choices": ["fixed_a", "fixed_b"]},
            },
            {
                "name": "custom_name",
                "generator": "name",
                "params": {"first_names": ["Ada"], "last_names": ["Lovelace"]},
            },
            {
                "name": "partial_first",
                "generator": "name",
                "params": {"first_names": ["Taras"], "locale": "en"},
            },
            {
                "name": "partial_last",
                "generator": "name",
                "params": {"last_names": ["Koval"], "locale": "en"},
            },
            {
                "name": "choice_name",
                "generator": "name",
                "params": {"choices": ["Only One"]},
            },
        ],
        rows=10,
    )
    rows = DataGenerator(cfg).preview(10)["items"]
    for r in rows:
        assert set(r["custom_text"].split()) <= {"alpha", "beta"}
        assert r["custom_choices"] in {"fixed_a", "fixed_b"}
        assert r["custom_name"] == "Ada Lovelace"
        assert r["partial_first"].startswith("Taras ")
        assert _EN_NAME_RE.fullmatch(r["partial_first"])
        assert r["partial_last"].endswith(" Koval")
        assert _EN_NAME_RE.fullmatch(r["partial_last"])
        assert r["choice_name"] == "Only One"

    # Empty explicit lists are still strictly rejected.
    for field in (
        {"name": "bad_w", "generator": "text", "params": {"words": []}},
        {"name": "bad_f", "generator": "name", "params": {"first_names": []}},
        {"name": "bad_l", "generator": "name", "params": {"last_names": []}},
        {"name": "bad_c", "generator": "name", "params": {"choices": []}},
        {
            "name": "bad_dom",
            "generator": "text",
            "params": {"semantic_type": "email", "domain": "gmail.com"},
        },
    ):
        with pytest.raises(ConfigError):
            normalize_config(_schema([field]))


def test_ai_system_prompt_documents_phonotactic_synthesis():
    prompt = build_system_prompt()
    assert "phonotactic" in prompt.lower()
    assert "without requiring manual word or name lists" in prompt
