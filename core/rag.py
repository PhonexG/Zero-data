"""
RAG Domain Catalog & Semantic Search Retriever.
Indexes domain recipes and retrieves the best match for natural language requests.

Notes:
[1] In-memory TF-IDF index with cosine similarity; zero external dependencies.
[2] Formats retrieved recipe into prompt context to prevent parameter hallucination.
"""

import json
import math
from pathlib import Path
import re
from typing import Any


class RecipeRetriever:
    """Lightweight TF-IDF semantic retriever for domain synthetic data recipes."""

    def __init__(self, catalog_dir: Path | str | None = None):
        if catalog_dir:
            self.catalog_dir = Path(catalog_dir)
        else:
            self.catalog_dir = Path(__file__).resolve().parent / "catalog"

        self.recipes: dict[str, dict[str, Any]] = {}
        self._corpus_tokens: dict[str, list[str]] = {}
        self._vocabulary: list[str] = []
        self._idf: dict[str, float] = {}
        self._doc_vectors: dict[str, dict[str, float]] = {}

        self.reload()

    def reload(self) -> None:
        """Loads domain recipes from disk and rebuilds index."""
        self.recipes.clear()
        self._corpus_tokens.clear()

        if not self.catalog_dir.is_dir():
            return

        for p in self.catalog_dir.glob("*.json"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    domain = data.get("domain", p.stem)
                    self.recipes[domain] = data
            except Exception:
                continue

        self._build_index()

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        return re.findall(r"\b[a-zA-Z0-9_]{2,}\b", text.lower())

    def _extract_document_text(self, recipe: dict[str, Any]) -> str:
        parts = [
            recipe.get("domain", ""),
            recipe.get("title", ""),
            recipe.get("description", ""),
            " ".join(recipe.get("keywords", [])),
        ]
        for table in recipe.get("tables", []):
            parts.append(table.get("name", ""))
            for field in table.get("fields", []):
                parts.append(field.get("name", ""))
                parts.append(field.get("generator", ""))
        return " ".join(parts)

    def _build_index(self) -> None:
        """Precomputes unit-normalized TF-IDF document vectors [1]."""
        doc_count = len(self.recipes)
        if doc_count == 0:
            return

        # Compute document frequencies
        df_counts: dict[str, int] = {}
        for domain, recipe in self.recipes.items():
            tokens = self._tokenize(self._extract_document_text(recipe))
            self._corpus_tokens[domain] = tokens
            unique_tokens = set(tokens)
            for token in unique_tokens:
                df_counts[token] = df_counts.get(token, 0) + 1

        # Compute inverse document frequencies
        self._idf = {
            token: math.log((1 + doc_count) / (1 + count)) + 1.0
            for token, count in df_counts.items()
        }
        self._vocabulary = sorted(self._idf.keys())

        # Precompute normalized TF-IDF vector per document
        for domain, tokens in self._corpus_tokens.items():
            tf_dict: dict[str, float] = {}
            for t in tokens:
                tf_dict[t] = tf_dict.get(t, 0.0) + 1.0

            n = len(tokens) or 1
            tfidf_vec: dict[str, float] = {}
            norm_sq = 0.0

            for t, count in tf_dict.items():
                val = (count / n) * self._idf.get(t, 1.0)
                tfidf_vec[t] = val
                norm_sq += val * val

            norm = math.sqrt(norm_sq) or 1.0
            for t in tfidf_vec:
                tfidf_vec[t] /= norm

            self._doc_vectors[domain] = tfidf_vec

    def list_domains(self) -> list[dict[str, str]]:
        return [
            {
                "domain": d,
                "title": r.get("title", d),
                "description": r.get("description", ""),
                "tables_count": len(r.get("tables", [])),
            }
            for d, r in self.recipes.items()
        ]

    def get_recipe(self, domain: str) -> dict[str, Any] | None:
        return self.recipes.get(domain)

    def search(self, query: str, top_k: int = 2) -> list[tuple[dict[str, Any], float]]:
        """Ranks recipes via cosine similarity against query [1]."""
        query_tokens = self._tokenize(query)
        if not query_tokens or not self._doc_vectors:
            return []

        q_tf: dict[str, float] = {}
        for t in query_tokens:
            q_tf[t] = q_tf.get(t, 0.0) + 1.0

        q_n = len(query_tokens)
        q_vec: dict[str, float] = {}
        norm_sq = 0.0

        for t, count in q_tf.items():
            if t in self._idf:
                val = (count / q_n) * self._idf[t]
                q_vec[t] = val
                norm_sq += val * val

        norm = math.sqrt(norm_sq) or 1.0
        for t in q_vec:
            q_vec[t] /= norm

        scores: list[tuple[dict[str, Any], float]] = []
        for domain, d_vec in self._doc_vectors.items():
            sim = sum(val * d_vec.get(t, 0.0) for t, val in q_vec.items())
            if sim > 0.0:
                scores.append((self.recipes[domain], round(sim, 4)))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def format_prompt_context(self, query: str, top_k: int = 1) -> str:
        """Formats matched recipe into context for LLM prompt [2]."""
        matches = self.search(query, top_k=top_k)
        if not matches:
            return "No matching domain recipe found."

        best_recipe, score = matches[0]
        recipe_json = json.dumps(best_recipe, indent=2)
        return (
            f"### Domain Context Reference (Matched: {best_recipe.get('title')} | Score: {score})\n"
            f"```json\n{recipe_json}\n```\n"
        )
