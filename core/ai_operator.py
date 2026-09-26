"""
AI Operator & Natural Language Orchestrator.
Translates user instructions into validated generator configurations.

Notes:
[1] Connects to local SLM (Ollama) or OpenAI-compatible endpoint.
[2] Retries automatically if generated JSON fails schema validation.
[3] Heuristic adaptation fallback when model server is offline.
"""

import copy
import json
import os
import re
from typing import Any
import urllib.error
import urllib.request

try:
    from core.rag import RecipeRetriever
    from core.schema import SchemaValidator
except ImportError:
    from rag import RecipeRetriever
    from schema import SchemaValidator


class AIOperator:
    """Orchestrates configuration generation from natural language requests."""

    def __init__(
        self,
        retriever: RecipeRetriever | None = None,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
    ):
        self.retriever = retriever or RecipeRetriever()
        self.base_url = (
            base_url
            or os.environ.get("OPENAI_BASE_URL")
            or os.environ.get("OLLAMA_BASE_URL")
            or "http://localhost:11434/v1"
        )
        self.model = (
            model
            or os.environ.get("SLM_MODEL")
            or os.environ.get("OPENAI_MODEL")
            or "qwen2.5-coder:7b"
        )
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or "ollama"

    @staticmethod
    def _clean_json(text: str) -> dict[str, Any]:
        """Extracts JSON dictionary from raw LLM output text."""
        text = text.strip()
        fenced_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if fenced_match:
            candidate = fenced_match.group(1).strip()
        else:
            json_block = re.search(r"(\{[\s\S]*\})", text)
            candidate = json_block.group(1).strip() if json_block else text

        return json.loads(candidate)

    def _call_llm(
        self, messages: list[dict[str, str]], temperature: float = 0.1
    ) -> str:
        """Sends chat completion request to configured LLM endpoint [1]."""
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )

        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"]

    def _adapt_template_heuristically(
        self, prompt: str, base_recipe: dict[str, Any]
    ) -> dict[str, Any]:
        """Adjusts rows count and anomaly probabilities on recipe when offline [3]."""
        recipe = copy.deepcopy(base_recipe)

        # Detect row counts (e.g., "5000 rows" or "500 users")
        numbers = re.findall(r"\b(\d{2,7})\b", prompt)
        if numbers:
            target_rows = int(numbers[0])
            for i, table in enumerate(recipe.get("tables", [])):
                if i == 0:
                    table["rows_count"] = target_rows
                else:
                    ratio = table.get("rows_count", 1000) / max(
                        1, recipe["tables"][0].get("rows_count", 1000)
                    )
                    table["rows_count"] = max(10, int(target_rows * ratio))

        # Detect anomaly probabilities (e.g., "5% outliers", "2% fraud")
        pct_matches = re.findall(
            r"(\d+(?:\.\d+)?)\s*%\s*(?:fraud|outlier|extreme|null|missing|error)",
            prompt,
            re.I,
        )
        if pct_matches:
            prob = min(1.0, float(pct_matches[0]) / 100.0)
            for table in recipe.get("tables", []):
                for field in table.get("fields", []):
                    if (
                        field.get("type") in ("decimal", "float", "integer")
                        and field.get("generator") != "unique_id"
                    ):
                        edge_cases = field.setdefault("edge_cases", {})
                        if "outlier" in prompt.lower() or "fraud" in prompt.lower():
                            edge_cases["outlier_probability"] = prob
                        if "null" in prompt.lower() or "missing" in prompt.lower():
                            edge_cases["null_probability"] = prob

        return recipe

    def generate_config(self, prompt: str, max_retries: int = 3) -> dict[str, Any]:
        """Translates user prompt into a validated configuration dictionary [2]."""
        matches = self.retriever.search(prompt, top_k=1)
        base_recipe = matches[0][0] if matches else None

        rag_context = (
            self.retriever.format_prompt_context(prompt, top_k=1)
            if base_recipe
            else "No domain template found. Build a custom schema."
        )

        system_instruction = (
            "You are the AI Orchestrator for the Zero Data Generator core engine.\n"
            "Your task is to translate the user's natural language request into a valid JSON configuration.\n\n"
            "RULES:\n"
            "1. Output valid JSON ONLY. No explanation, no conversational markdown.\n"
            "2. Available generators: 'unique_id', 'random_name_dict', 'normal_distribution', 'uniform_distribution', "
            "'lognormal_distribution', 'exponential_distribution', 'poisson_distribution', 'beta_distribution', "
            "'weighted_choice', 'foreign_key'.\n"
            "3. For 'foreign_key', you MUST provide 'parent_table' and 'parent_field'.\n"
            "4. For anomalies, configure 'edge_cases' with 'null_probability' (0.0 to 1.0) and 'outlier_probability' (0.0 to 1.0).\n\n"
            f"{rag_context}"
        )

        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": prompt},
        ]

        # Query LLM with automated self-correction loop [2]
        try:
            for attempt in range(max_retries):
                raw_response = self._call_llm(messages)
                config = self._clean_json(raw_response)

                errors = SchemaValidator.validate(config)
                if not errors:
                    return config

                # Feedback schema errors to model for revision
                correction_prompt = (
                    "Your generated JSON had schema validation errors:\n"
                    + "\n".join(f"- {e}" for e in errors)
                    + "\nPlease correct the configuration and return the valid JSON ONLY."
                )
                messages.append({"role": "assistant", "content": raw_response})
                messages.append({"role": "user", "content": correction_prompt})

        except (urllib.error.URLError, ConnectionRefusedError, TimeoutError, OSError):
            # Graceful offline fallback [3]
            if base_recipe:
                return self._adapt_template_heuristically(prompt, base_recipe)
            raise RuntimeError(
                f"Cannot reach LLM endpoint at {self.base_url} and no matching domain template was found."
            )

        if base_recipe:
            return self._adapt_template_heuristically(prompt, base_recipe)

        raise RuntimeError(
            "Failed to generate a valid configuration within retry budget."
        )
