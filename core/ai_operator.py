"""
LM Transformer Operator & Natural Language Orchestrator.
Translates user instructions into validated generator configurations.

Notes:
[1] Connects to local llama.cpp server (http://localhost:8080/v1) or OpenAI-compatible LM endpoints.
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


class LMTransformerOperator:
    """Orchestrates configuration generation from natural language requests using LM Transformers."""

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
            or os.environ.get("LLAMACPP_BASE_URL")
            or os.environ.get("OPENAI_BASE_URL")
            or os.environ.get("LM_BASE_URL")
            or "http://localhost:8080/v1"
        )
        self.model = (
            model
            or os.environ.get("LM_MODEL")
            or os.environ.get("OPENAI_MODEL")
            or "qwen2.5-coder-7b-instruct"
        )
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY") or "llama.cpp"

    @staticmethod
    def _clean_json(text: str) -> dict[str, Any]:
        """Extracts JSON dictionary from raw LM output text."""
        text = text.strip()
        fenced_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if fenced_match:
            candidate = fenced_match.group(1).strip()
        else:
            json_block = re.search(r"(\{[\s\S]*\})", text)
            candidate = json_block.group(1).strip() if json_block else text

        return json.loads(candidate)

    def _call_lm(
        self, messages: list[dict[str, str]], temperature: float = 0.1
    ) -> str:
        """Sends chat completion request to configured llama.cpp or OpenAI-compatible endpoint [1]."""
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
        """Adjusts rows count, anomalies, format, and distributions on recipe when offline [3]."""
        recipe = copy.deepcopy(base_recipe)
        prompt_lower = prompt.lower()

        # Step 1: Detect requested row counts (e.g., "5000 rows" or "500 users")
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

        # Step 2: Detect requested target format (nosql, mongodb, json vs csv)
        if any(w in prompt_lower for w in ("nosql", "mongodb", "mongo", "json dump", "database")):
            recipe["format"] = "nosql"
        elif "csv" in prompt_lower:
            recipe["format"] = "csv"

        # Step 3: Detect requested anomaly probabilities (e.g., "5% outliers", "2% fraud", "10% nulls")
        pct_matches = re.findall(
            r"(\d+(?:\.\d+)?)\s*%\s*(?:fraud|outlier|extreme|null|missing|error|spike|noise|аномал|викид|пропуск|помил|шахрай)",
            prompt,
            re.I,
        )
        if pct_matches:
            prob = min(1.0, float(pct_matches[0]) / 100.0)
            for table in recipe.get("tables", []):
                for field in table.get("fields", []):
                    field_type = field.get("type", "string")
                    gen = field.get("generator", "")
                    if field_type in ("decimal", "float", "integer") and gen != "unique_id":
                        edge_cases = field.setdefault("edge_cases", {})
                        if any(w in prompt_lower for w in ("outlier", "fraud", "extreme", "spike", "аномал", "викид", "шахрай")):
                            edge_cases["outlier_probability"] = prob
                        if any(w in prompt_lower for w in ("null", "missing", "empty", "noise", "пропуск", "порожн")):
                            edge_cases["null_probability"] = prob
                    elif field_type in ("string", "text", "uuid", "boolean") and gen != "unique_id":
                        if any(w in prompt_lower for w in ("null", "missing", "empty", "noise", "пропуск", "порожн")):
                            edge_cases = field.setdefault("edge_cases", {})
                            edge_cases["null_probability"] = prob

        # Step 4: Detect clean dataset requests (e.g., "clean dataset", "0% anomalies", "no outliers")
        if any(w in prompt_lower for w in ("clean", "no anomaly", "no anomalies", "no outlier", "no null", "zero anomaly", "0%", "чистий", "без аномалій")):
            if not pct_matches:
                for table in recipe.get("tables", []):
                    for field in table.get("fields", []):
                        if "edge_cases" in field:
                            field["edge_cases"] = {"null_probability": 0.0, "outlier_probability": 0.0}

        return recipe

    
    def _build_custom_schema(self, prompt: str) -> dict[str, Any]:
        """Synthesizes a tailored schema from natural language when user specifies custom entities/fields."""
        prompt_lower = prompt.lower()

        # 1. Row count
        rows = 100
        row_matches = re.findall(r"(\d{2,7})\s*(?:рядк|запис|строк|row|record|user|item|student|клієнт)?", prompt_lower)
        if row_matches:
            rows = int(row_matches[0])

        # 2. Target format
        export_format = "csv"
        if any(w in prompt_lower for w in ("nosql", "mongodb", "mongo", "json")):
            export_format = "nosql"
        elif any(w in prompt_lower for w in ("sql", "postgres", "postgresql", "rdbms", "database")):
            export_format = "sql"

        # 3. Anomaly rates
        null_p = 0.0
        outlier_p = 0.0
        pct_matches = re.findall(
            r"(\d+(?:\.\d+)?)\s*%\s*(?:аномал|викид|пропуск|помил|шахрай|outlier|fraud|null|noise|extreme)",
            prompt_lower,
        )
        if pct_matches:
            p_val = min(1.0, float(pct_matches[0]) / 100.0)
            outlier_p = p_val
            if any(w in prompt_lower for w in ("пропуск", "null", "missing", "порожн")):
                null_p = p_val
        elif any(w in prompt_lower for w in ("аномал", "outlier", "fraud", "викид")):
            outlier_p = 0.05

        # 4. Table name detection
        table_name = "data"
        name_match = re.search(
            r"(?:таблиц[яіеь]|table|модель|entity|сутність|список|баз[ауи])\s+(?:з\s+назвою\s+|called\s+)?([a-zA-Zа-яА-ЯёЁіІїЇєЄ_0-9]+)",
            prompt_lower,
        )
        if name_match:
            candidate = name_match.group(1).strip()
            table_name = candidate
        else:
            # Fallback based on keywords
            if any(w in prompt_lower for w in ("студент", "student", "учн", "pupil")):
                table_name = "students"
            elif any(w in prompt_lower for w in ("користувач", "user", "клієнт", "client", "customer")):
                table_name = "users"
            elif any(w in prompt_lower for w in ("датчик", "sensor", "device", "пристрій", "iot")):
                table_name = "sensors"
            elif any(w in prompt_lower for w in ("замовлен", "order")):
                table_name = "orders"
            elif any(w in prompt_lower for w in ("товар", "product", "item")):
                table_name = "products"
            elif any(w in prompt_lower for w in ("транзакц", "transaction", "payment", "платіж")):
                table_name = "transactions"
            elif any(w in prompt_lower for w in ("працівник", "employee", "worker", "staff")):
                table_name = "employees"
            elif any(w in prompt_lower for w in ("автомобіл", "car", "vehicle", "машин")):
                table_name = "cars"

        translations = {
            "студентів": "students", "студенти": "students", "студент": "students",
            "користувачів": "users", "користувачі": "users", "користувач": "users",
            "клієнтів": "clients", "клієнти": "clients",
            "замовлень": "orders", "замовлення": "orders",
            "товарів": "products", "товари": "products",
            "датчиків": "sensors", "датчики": "sensors", "сенсорів": "sensors", "сенсори": "sensors", "сенсор": "sensors", "sensors": "sensors",
            "працівників": "employees", "працівники": "employees",
            "транзакцій": "transactions", "транзакції": "transactions",
            "автомобілів": "cars", "автомобілі": "cars"
        }
        table_name = translations.get(table_name, re.sub(r"[^a-zA-Z0-9_]", "_", table_name).strip("_") or "data")

        # 5. Extract fields mentioned
        field_catalog = {
            "id": ("id", "uuid", "unique_id", True, {}),
            "uuid": ("uuid", "uuid", "unique_id", True, {}),
            "name": ("name", "string", "random_name_dict", False, {}),
            "full_name": ("full_name", "string", "random_name_dict", False, {}),
            "first_name": ("first_name", "string", "random_name_dict", False, {}),
            "email": ("email", "string", "random_name_dict", False, {}),
            "phone": ("phone", "string", "random_name_dict", False, {}),
            "age": ("age", "integer", "normal_distribution", False, {"mean": 24, "std_dev": 5, "min": 18, "max": 75}),
            "gpa": ("gpa", "decimal", "uniform_distribution", False, {"min": 2.0, "max": 4.0}),
            "score": ("score", "decimal", "uniform_distribution", False, {"min": 50.0, "max": 100.0}),
            "grade": ("grade", "integer", "uniform_distribution", False, {"min": 1, "max": 12}),
            "rating": ("rating", "decimal", "uniform_distribution", False, {"min": 1.0, "max": 5.0}),
            "group": ("group", "string", "weighted_choice", False, {"Group-A": 0.4, "Group-B": 0.35, "Group-C": 0.25}),
            "balance": ("balance", "decimal", "lognormal_distribution", False, {"mean": 1000.0, "std_dev": 350.0, "min": 0.0}),
            "price": ("price", "decimal", "lognormal_distribution", False, {"mean": 150.0, "std_dev": 50.0, "min": 1.0}),
            "salary": ("salary", "decimal", "normal_distribution", False, {"mean": 2500.0, "std_dev": 800.0, "min": 800.0}),
            "amount": ("amount", "decimal", "lognormal_distribution", False, {"mean": 120.0, "std_dev": 40.0, "min": 5.0}),
            "role": ("role", "string", "weighted_choice", False, {"User": 0.8, "Admin": 0.05, "Manager": 0.15}),
            "status": ("status", "string", "weighted_choice", False, {"Active": 0.85, "Inactive": 0.15}),
            "gender": ("gender", "string", "weighted_choice", False, {"Male": 0.49, "Female": 0.51}),
            "temperature": ("temperature", "float", "normal_distribution", False, {"mean": 22.0, "std_dev": 4.5}),
            "humidity": ("humidity", "float", "uniform_distribution", False, {"min": 20.0, "max": 90.0}),
            "pressure": ("pressure", "float", "normal_distribution", False, {"mean": 1013.25, "std_dev": 15.0}),
            "battery_level": ("battery_level", "integer", "uniform_distribution", False, {"min": 5, "max": 100}),
            "is_active": ("is_active", "boolean", "weighted_choice", False, {"True": 0.85, "False": 0.15}),
            "category": ("category", "string", "weighted_choice", False, {"Category-1": 0.5, "Category-2": 0.3, "Category-3": 0.2}),
            "city": ("city", "string", "random_name_dict", False, {}),
            "country": ("country", "string", "weighted_choice", False, {"Ukraine": 0.7, "Poland": 0.15, "Germany": 0.15}),
        }

        alias_map = {
            "ім'я": "name", "іменем": "name", "піб": "full_name", "прізвище": "name", "автор": "name",
            "вік": "age", "віком": "age", "бал": "score", "оцінка": "score", "середній бал": "gpa",
            "група": "group", "групою": "group", "факультет": "group", "курс": "grade",
            "пошта": "email", "мейл": "email", "телефон": "phone",
            "баланс": "balance", "ціна": "price", "ціною": "price", "вартість": "price",
            "зарплата": "salary", "дохід": "salary", "сума": "amount",
            "роль": "role", "статус": "status", "стать": "gender",
            "температура": "temperature", "вологість": "humidity", "тиск": "pressure",
            "заряд": "battery_level", "батарея": "battery_level",
            "активний": "is_active", "активність": "is_active",
            "категорія": "category", "тип": "category", "місто": "city", "країна": "country",
            "код": "id", "айді": "id"
        }

        # Check explicit field names requested in prompt
        found_fields = []
        has_pk = False
        seen_names = set()

        text_tokens = re.findall(r"[a-zA-Zа-яА-ЯёЁіІїЇєЄ_']+", prompt_lower)
        for token in text_tokens:
            canon = alias_map.get(token, token)
            if canon in field_catalog and canon not in seen_names:
                fname, ftype, fgen, fpk, fparams = field_catalog[canon]
                fdef = {"name": fname, "type": ftype, "generator": fgen}
                if fpk:
                    fdef["primary_key"] = True
                    has_pk = True
                if fparams:
                    fdef["params"] = fparams
                if (outlier_p > 0 or null_p > 0) and not fpk and fgen != "unique_id":
                    fdef["edge_cases"] = {}
                    if outlier_p > 0 and ftype in ("integer", "decimal", "float"):
                        fdef["edge_cases"]["outlier_probability"] = outlier_p
                    if null_p > 0:
                        fdef["edge_cases"]["null_probability"] = null_p

                found_fields.append(fdef)
                seen_names.add(canon)

        if not has_pk:
            found_fields.insert(0, {
                "name": "id",
                "type": "uuid",
                "generator": "unique_id",
                "primary_key": True
            })

        # If user didn't specify any specific fields, add standard defaults
        if len(found_fields) <= 1:
            found_fields.extend([
                {"name": "name", "type": "string", "generator": "random_name_dict"},
                {"name": "value", "type": "decimal", "generator": "normal_distribution", "params": {"mean": 100.0, "std_dev": 25.0}},
                {"name": "status", "type": "string", "generator": "weighted_choice", "params": {"Active": 0.8, "Inactive": 0.2}}
            ])

        return {
            "export_format": export_format,
            "database_type": "document" if export_format == "nosql" else "relational",
            "tables": [
                {
                    "name": table_name,
                    "rows_count": rows,
                    "fields": found_fields
                }
            ]
        }

    def generate_config(self, prompt: str, max_retries: int = 3) -> dict[str, Any]:
        """Translates user prompt into a validated configuration dictionary [2]."""
        prompt_lower = prompt.lower()
        has_custom_fields = any(w in prompt_lower for w in ("полями", "поля", "fields", "field", "колонки", "колонк", "стовпчик", "columns"))
        
        matches = self.retriever.search(prompt, top_k=1)
        base_recipe = None
        if matches and matches[0][1] >= 0.15 and not has_custom_fields:
            base_recipe = matches[0][0]

        # Check domain explicit keywords
        if not base_recipe and not has_custom_fields:
            if any(w in prompt_lower for w in ("shop", "store", "ecom", "магазин", "замовлен")):
                base_recipe = self.retriever.get_recipe("ecommerce")
            elif any(w in prompt_lower for w in ("bank", "finance", "fintech", "банк", "транзакц", "грош")):
                base_recipe = self.retriever.get_recipe("fintech")
            elif any(w in prompt_lower for w in ("health", "hospital", "patient", "медицин", "лікарня", "пацієнт")):
                base_recipe = self.retriever.get_recipe("healthcare")
            elif any(w in prompt_lower for w in ("saas", "crm", "підписк", "сервіс")):
                base_recipe = self.retriever.get_recipe("saas")

        rag_context = (
            self.retriever.format_prompt_context(prompt, top_k=1)
            if base_recipe
            else "No domain template found. Build a custom schema."
        )

        system_instruction = (
            "You are the LM Transformer Orchestrator for the Zero Data Generator core engine.\n"
            "Your task is to translate the user's natural language request into a valid JSON configuration.\n\n"
            "RULES:\n"
            "1. Output valid JSON ONLY. No explanation, no conversational markdown.\n"
            "2. Available generators: 'unique_id', 'random_name_dict', 'semantic_text', 'normal_distribution', "
            "'uniform_distribution', 'lognormal_distribution', 'exponential_distribution', 'poisson_distribution', "
            "'beta_distribution', 'weighted_choice', 'boolean', 'datetime_range', 'foreign_key'.\n"
            "3. For 'foreign_key', you MUST provide 'parent_table' and 'parent_field'.\n"
            "4. For anomalies, configure 'edge_cases' with 'null_probability' (0.0 to 1.0) and 'outlier_probability' (0.0 to 1.0).\n"
            "5. To select output format, set top-level 'format': 'csv' or 'nosql'.\n\n"
            f"{rag_context}"
        )

        messages = [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": prompt},
        ]

        # Query LM Transformer if available
        try:
            for attempt in range(max_retries):
                raw_response = self._call_lm(messages)
                config = self._clean_json(raw_response)

                errors = SchemaValidator.validate(config)
                if not errors:
                    return config

                correction_prompt = (
                    "Your generated JSON had schema validation errors:\n"
                    + "\n".join(f"- {e}" for e in errors)
                    + "\nPlease correct the configuration and return the valid JSON ONLY."
                )
                messages.append({"role": "assistant", "content": raw_response})
                messages.append({"role": "user", "content": correction_prompt})

        except (urllib.error.URLError, ConnectionRefusedError, TimeoutError, OSError):
            pass

        # Robust semantic fallback
        if base_recipe and not has_custom_fields:
            adapted = self._adapt_template_heuristically(prompt, base_recipe)
            errors = SchemaValidator.validate(adapted)
            if not errors:
                return adapted

        # Custom tailored schema synthesis
        custom_config = self._build_custom_schema(prompt)
        SchemaValidator.assert_valid(custom_config)
        return custom_config


# Backward compatibility alias
AIOperator = LMTransformerOperator
