import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(PROJECT_ROOT / "core") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "core"))

import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "api.settings")
django.setup()

from django.test import TestCase, Client


class ApiEndpointsTestCase(TestCase):
    def setUp(self):
        self.client = Client()

    def test_catalog_list(self):
        resp = self.client.get("/api/v1/catalog/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIsInstance(data, list)
        self.assertGreater(len(data), 0)

    def test_catalog_detail(self):
        resp = self.client.get("/api/v1/catalog/ecommerce/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("tables", data)

    def test_ai_prompt_endpoint(self):
        resp = self.client.post(
            "/api/v1/ai/prompt/",
            data=json.dumps({"prompt": "Створи базу сенсорів з полями id, temperature, humidity, 50 записів"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "success")
        self.assertIn("config", data)
        self.assertEqual(data["config"]["tables"][0]["name"], "sensors")

    def test_generate_data_validation_error(self):
        resp = self.client.post(
            "/api/v1/generate/",
            data=json.dumps({"tables": []}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)
