import copy
import csv
import gzip
import json
import re
import runpy
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from zero_data.engine import DataGenerator, GenerationCancelled
from zero_data.export import execution_plan
from zero_data.schema import ConfigError, normalize_config


def test_normalization_is_independent_and_idempotent(schema):
    raw = copy.deepcopy(schema)
    config = normalize_config(schema)
    assert schema == raw
    assert config == normalize_config(config)
    assert config["tables"][0]["fields"][0]["primary_key"]
    assert config["llm"]["retries"] == 1


@pytest.mark.parametrize(
    "path,value",
    [
        (("format",), []),
        (("seed",), True),
        (("seed",), 2**53),
        (("workers",), -1),
        (("workers",), 65),
        (("rows_per_file",), -1),
        (("sql_mode",), "generic"),
        (("package",), "tar"),
        (("archive_compression",), "slow"),
        (("tables", 0, "name"), "../data"),
        (("tables", 0, "name"), "schema"),
        (("tables", 0, "name"), "manifest"),
        (("tables", 0, "rows_count"), "100"),
        (("tables", 0, "fields", 0, "name"), []),
        (("tables", 0, "fields", 0, "type"), []),
        (("tables", 0, "fields", 0, "generator"), {}),
        (("tables", 0, "fields", 0, "generator"), None),
        (("tables", 0, "fields", 0, "generator"), ""),
        (("tables", 0, "fields", 1, "params", "std_dev"), 0),
        (("tables", 0, "fields", 1, "params", "mean"), float("nan")),
        (("tables", 0, "fields", 1, "params", "mean"), 10**400),
        (("tables", 0, "fields", 2, "params", "weights"), [0, 0]),
        (("tables", 0, "fields", 2, "params", "weights"), ["a", 1]),
        (("tables", 0, "fields", 2, "params", "weights"), [1e308, 1e308]),
        (("tables", 0, "fields", 2, "params", "choices"), [1, 2]),
        (("global_anomalies",), {"null_probability": 2}),
        (("global_anomalies",), {"outlier_side": []}),
        (("splits",), {"train": 0.8, "test": 0.8}),
        (("splits",), {"train": 1, "group_by": []}),
        (("llm",), {"temperature": "hot"}),
        (("llm",), {"source_ids": ["../secret"]}),
        (("unknown",), True),
        (("llm",), {"api_key": "not-a-credential"}),
    ],
)
def test_invalid_config_is_rejected_not_crashed(schema, path, value):
    target = schema
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    with pytest.raises(ConfigError):
        normalize_config(schema)


def test_duplicate_and_type_checks(schema):
    fields = schema["tables"][0]["fields"]
    fields.append(
        {"name": "id", "type": "integer", "generator": "constant", "params": {"value": "bad"}}
    )
    with pytest.raises(ConfigError) as error:
        normalize_config(schema)
    assert "duplicate" in str(error.value) and "match the field type" in str(error.value)


def test_template_only_references_previous_rule_fields(schema):
    fields = schema["tables"][0]["fields"]
    fields.append({"name": "text", "generator": "template", "params": {"template": "{later}"}})
    fields.append({"name": "later", "generator": "constant", "params": {"value": "x"}})
    with pytest.raises(ConfigError):
        normalize_config(schema)
    fields.pop()
    fields[-1]["params"]["template"] = "{id:1000000000d}"
    with pytest.raises(ConfigError):
        normalize_config(schema)
    fields[-1]["params"]["template"] = "{id}-{index}"
    generator = DataGenerator(schema)
    assert generator.preview(1)["data"][0]["text"] == "1-0"


def test_removed_llm_generator_returns_migration_error(schema):
    schema["tables"][0]["fields"].append(
        {"name": "answer", "generator": "llm", "params": {"prompt": "Answer"}}
    )
    with pytest.raises(ConfigError, match="row-level 'llm' generation was removed"):
        normalize_config(schema)


@pytest.mark.parametrize(
    "generator,kind,params",
    [
        ("sequence", "integer", {"start": -3, "step": 2}),
        ("uuid", "uuid", {}),
        ("objectid", "objectid", {}),
        ("hash", "string", {"prefix": "test_", "length": 16}),
    ],
)
def test_keys_and_foreign_keys_across_batches(schema, generator, kind, params):
    key = {"name": "id", "type": kind, "generator": generator, "params": params}
    parent = {"name": "parent", "rows_count": 251, "fields": [key]}
    child = {
        "name": "child",
        "rows_count": 251,
        "fields": [
            {
                "name": "parent_id",
                "type": kind,
                "generator": "foreign_key",
                "params": {"parent_table": "parent", "unique": True},
            }
        ],
    }
    schema["tables"] = [child, parent]
    schema["global_anomalies"] = {"null_probability": 0.01, "outlier_probability": 1}
    data = DataGenerator(schema)
    assert [t["name"] for t in data.tables] == ["parent", "child"]
    parents, children = [], []
    for offset in range(0, 251, 70):
        count = min(70, 251 - offset)
        parents += data.generate_chunk(data.tables[0], count, offset)
        children += data.generate_chunk(data.tables[1], count, offset)
    ids = {r["id"] for r in parents}
    references = [r["parent_id"] for r in children if r["parent_id"] is not None]
    assert len(ids) == 251 and len(references) == len(set(references))
    assert set(references) <= ids
    if generator == "uuid":
        assert all(uuid.UUID(v).version == 4 for v in ids)


def test_relations_reject_cycles_and_overfull_unique(schema):
    parent = {
        "name": "parent",
        "rows_count": 2,
        "fields": [{"name": "id", "type": "integer", "generator": "sequence"}],
    }
    child = {
        "name": "child",
        "rows_count": 3,
        "fields": [
            {
                "name": "parent_id",
                "type": "integer",
                "generator": "foreign_key",
                "params": {"parent_table": "parent", "unique": True},
            }
        ],
    }
    schema["tables"] = [parent, child]
    with pytest.raises(ConfigError, match="exceed"):
        normalize_config(schema)
    child["fields"][0]["params"]["unique"] = False
    child["fields"].insert(0, {"name": "id", "type": "integer", "generator": "sequence"})
    parent["fields"].append(
        {
            "name": "child_id",
            "type": "integer",
            "generator": "foreign_key",
            "params": {"parent_table": "child"},
        }
    )
    with pytest.raises(ConfigError, match="cycle"):
        normalize_config(schema)


@pytest.mark.parametrize(
    "generator,params,mean",
    [
        ("normal", {"mean": 5, "std_dev": 2}, 5),
        ("uniform", {"min": 2, "max": 8}, 5),
        ("lognormal", {"mean": 0, "std_dev": 0.3}, np.exp(0.045)),
        ("exponential", {"rate": 2}, 0.5),
        ("poisson", {"lam": 4}, 4),
        ("beta", {"alpha": 2, "beta": 3}, 0.4),
    ],
)
def test_distributions_are_statistically_reasonable(schema, generator, params, mean):
    table = schema["tables"][0]
    table["rows_count"] = 20000
    table["fields"] = [
        {"name": "value", "type": "float", "generator": generator, "params": params}
    ]
    data = DataGenerator(schema)
    values = [r["value"] for r in data.generate_chunk(data.tables[0], 20000)]
    assert abs(np.mean(values) - mean) < max(0.04 * mean, 0.02)


def test_correlation_and_invalid_matrix(schema):
    table = schema["tables"][0]
    table["fields"] = [
        {"name": n, "type": "float", "generator": "normal"} for n in ["x", "y", "z"]
    ]
    table["correlations"] = [{"field1": "x", "field2": "y", "coefficient": 0.8}]
    data = DataGenerator(schema)
    rows = data.generate_chunk(data.tables[0], 10000)
    assert 0.77 < np.corrcoef([r["x"] for r in rows], [r["y"] for r in rows])[0, 1] < 0.83
    table["correlations"] = {
        "fields": ["x", "y", "z"],
        "matrix": [[1, 0.9, 0.9], [0.9, 1, -0.9], [0.9, -0.9, 1]],
    }
    with pytest.raises(ConfigError, match="positive semidefinite"):
        normalize_config(schema)


def test_anomalies_override_clipping_and_preserve_key(schema):
    table = schema["tables"][0]
    table["fields"][1] = {
        "name": "score",
        "type": "float",
        "generator": "normal",
        "params": {"min": 0, "max": 1},
        "edge_cases": {"outlier_probability": 1, "outlier_min": 100, "outlier_max": 100},
    }
    schema["global_anomalies"] = {"null_probability": 1}
    table["fields"][1]["edge_cases"]["null_probability"] = 0
    rows = DataGenerator(schema).preview(5)["data"]
    assert [r["id"] for r in rows] == list(range(1, 6))
    assert all(r["score"] == 100 and r["label"] is None for r in rows)


@pytest.mark.parametrize("fmt", ["csv", "jsonl", "json", "sql", "bson"])
@pytest.mark.parametrize("compressed", [False, True])
def test_streaming_exports_and_manifest(schema, tmp_path, fmt, compressed):
    schema.update(format=fmt, gzip=compressed)
    schema["tables"][0]["fields"].append(
        {
            "name": "payload",
            "type": "json",
            "generator": "constant",
            "params": {"value": {"text": "quote ' and \\ slash", "messages": [1, 2]}},
        }
    )
    progress = []
    files = DataGenerator(schema).save(tmp_path, progress=lambda n, t: progress.append((n, t)))
    assert progress[-1] == (250, 250)
    path = tmp_path / (f"data.{fmt}" + (".gz" if compressed else ""))
    raw = gzip.open(path, "rb").read() if compressed else path.read_bytes()
    text = raw.decode() if fmt != "bson" else ""
    if fmt == "csv":
        rows = list(csv.DictReader(text.splitlines()))
        assert len(rows) == 250 and json.loads(rows[0]["payload"])["messages"] == [1, 2]
    elif fmt in {"json", "jsonl"}:
        rows = (
            json.loads(text)
            if fmt == "json"
            else [json.loads(line) for line in text.splitlines()]
        )
        assert len(rows) == 250 and rows[0]["id"] == 1
    elif fmt == "bson":
        from bson import decode_all

        rows = decode_all(raw)
        assert len(rows) == 250 and rows[0]["payload"]["messages"] == [1, 2]
    else:
        assert text.startswith('COPY "data"') and text.endswith("\\.\n")
        rows = [line.split("\t") for line in text.splitlines()[1:-1]]
        assert len(rows) == 250
        assert json.loads(rows[0][-1].replace("\\\\", "\\"))["messages"] == [1, 2]
        loader = (tmp_path / "load.sql").read_text()
        assert "BEGIN;" in loader and loader.endswith("COMMIT;\n")
        assert 'CREATE TABLE "data"' in loader
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["tables"]["data"]["rows"] == 250
    assert "llm" not in manifest and len(files) == (4 if fmt == "sql" else 3)
    assert (
        normalize_config(json.loads((tmp_path / "schema.json").read_text()))
        == DataGenerator(schema).config
    )


@pytest.mark.parametrize("mode", ["copy", "insert"])
def test_sql_json_primitives_are_json_encoded(schema, tmp_path, mode):
    schema.update(format="sql", sql_mode=mode)
    schema["tables"][0]["fields"] = [
        {
            "name": "payload",
            "type": "json",
            "generator": "choice",
            "params": {"choices": ["text", True, 7]},
        }
    ]
    DataGenerator(schema).save(tmp_path)
    text = (tmp_path / "data.sql").read_text()
    if mode == "insert":
        assert "('\"text\"')" in text and "('true')" in text and "('7')" in text
        assert 1 <= text.count("INSERT INTO") <= 3
    else:
        values = [[line] for line in text.splitlines()[1:-1]]
        assert {json.loads(row[0]) for row in values} == {"text", True, 7}


def test_group_splits_are_disjoint_and_deterministic(schema, tmp_path):
    schema["splits"] = {"train": 0.8, "validation": 0.1, "test": 0.1, "group_by": "label"}
    schema["tables"][0]["fields"][2]["params"] = {"choices": [f"group_{i}" for i in range(30)]}
    DataGenerator(schema).save(tmp_path / "first")
    DataGenerator(schema).save(tmp_path / "second")
    groups = []
    for split in ("train", "validation", "test"):
        name = f"data.{split}.jsonl"
        assert (tmp_path / "first" / name).read_bytes() == (
            tmp_path / "second" / name
        ).read_bytes()
        groups.append(
            {
                json.loads(line)["label"]
                for line in (tmp_path / "first" / name).read_text().splitlines()
            }
        )
    assert not (groups[0] & groups[1] or groups[1] & groups[2] or groups[0] & groups[2])


def test_empty_splits_still_have_valid_files(schema, tmp_path):
    schema["tables"][0]["rows_count"] = 1
    schema.update(format="json", splits={"train": 0.8, "validation": 0.1, "test": 0.1})
    DataGenerator(schema).save(tmp_path)
    assert sum(len(json.loads(p.read_text())) for p in tmp_path.glob("data.*.json")) == 1
    assert len(list(tmp_path.glob("data.*.json"))) == 3


def test_parallel_export_matches_serial(schema, tmp_path):
    schema["rows_per_file"] = 100
    schema["workers"] = 1
    DataGenerator(schema).save(tmp_path / "serial")
    schema["workers"] = 2
    DataGenerator(schema).save(tmp_path / "parallel")
    for path in (tmp_path / "serial").glob("data.*.jsonl"):
        assert path.read_bytes() == (tmp_path / "parallel" / path.name).read_bytes()
    manifest = json.loads((tmp_path / "parallel/manifest.json").read_text())
    assert manifest["execution"]["effective_workers"] == 2
    assert manifest["tables"]["data"]["rows"] == 250
    assert len(manifest["tables"]["data"]["parts"]) == 3


def test_existing_outputs_are_never_overwritten(schema, tmp_path):
    existing = tmp_path / "keep.txt"
    existing.write_text("user data")
    with pytest.raises(ValueError, match="empty"):
        DataGenerator(schema).save(tmp_path)
    assert existing.read_text() == "user data"


def test_cancellation_and_sequence_overflow(schema, tmp_path):
    with pytest.raises(GenerationCancelled):
        DataGenerator(schema).save(tmp_path, cancelled=lambda: True)
    assert not list(tmp_path.iterdir())
    schema["tables"][0]["rows_count"] = 1_000_000_000
    schema["tables"][0]["fields"][0]["params"] = {"start": 2**62, "step": 2**31}
    generator = DataGenerator(schema, max_rows=1_000_000_000)
    assert len(generator.generate_chunk(generator.tables[0], 2, 999_999_998)) == 2
    with pytest.raises(ValueError, match="sequence exceeds"):
        generator.generate_chunk(generator.tables[0], 2, 2**31)


def test_failed_export_removes_only_its_files(schema, tmp_path):
    generator = DataGenerator(schema)

    def progress(_current, _total):
        (tmp_path / "unrelated.txt").write_text("user data")
        raise ValueError("simulated failure")

    with pytest.raises(ValueError, match="simulated failure"):
        generator.save(tmp_path, progress=progress)
    assert [path.name for path in tmp_path.iterdir()] == ["unrelated.txt"]
    assert (tmp_path / "unrelated.txt").read_text() == "user data"


def test_export_preserves_files_created_concurrently(schema, tmp_path):
    def progress(_current, _total):
        (tmp_path / "schema.json").write_text("concurrent user file")

    with pytest.raises(FileExistsError):
        DataGenerator(schema).save(tmp_path, progress=progress)
    assert [path.name for path in tmp_path.iterdir()] == ["schema.json"]
    assert (tmp_path / "schema.json").read_text() == "concurrent user file"


def test_cli_preview_and_validation(schema, tmp_path):
    config = tmp_path / "input.json"
    config.write_text(json.dumps(schema))
    result = subprocess.run(
        [sys.executable, "-m", "zero_data", str(config), "--preview", "2"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert len(json.loads(result.stdout)["data"]) == 2
    result = subprocess.run(
        [sys.executable, "-m", "zero_data", str(config), "--validate"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout)["version"] == 2


def test_auto_workers_billion_rows_and_file_guard(schema):
    schema["tables"][0]["rows_count"] = 1_000_000_000
    config = normalize_config(schema)
    plan = execution_plan(config)
    assert config["workers"] == 0 and plan["tables"][0]["parts"] == 1000
    assert plan["effective_workers"] >= 1
    schema["rows_per_file"] = 1
    with pytest.raises(ConfigError, match="10000 data files"):
        normalize_config(schema)


@pytest.mark.parametrize(
    "generator,params,mean",
    [
        ("triangular", {"min": 0, "mode": 2, "max": 10}, 4),
        ("gamma", {"shape": 2, "scale": 3}, 6),
        ("weibull", {"shape": 2, "scale": 2}, np.sqrt(np.pi)),
        ("binomial", {"n": 10, "p": 0.3}, 3),
        ("geometric", {"p": 0.5}, 2),
        ("pareto", {"shape": 4, "scale": 3}, 4),
    ],
)
def test_additional_distributions(schema, generator, params, mean):
    schema["tables"][0]["fields"] = [
        {"name": "value", "type": "float", "generator": generator, "params": params}
    ]
    data = DataGenerator(schema)
    values = data.generate_columns(data.tables[0], 30000)["value"]
    assert abs(values.mean() - mean) < mean * 0.04


@pytest.mark.parametrize(
    "generator,params",
    [
        ("triangular", {"min": 2, "max": 1}),
        ("triangular", {"min": 1, "max": 1}),
        ("triangular", {"mode": 3}),
        ("gamma", {"shape": 0}),
        ("weibull", {"scale": -1}),
        ("binomial", {"n": 1.5}),
        ("binomial", {"p": 2}),
        ("geometric", {"p": 0}),
        ("zipf", {"a": 1}),
        ("zipf", {"a": "heavy"}),
        ("text", {"semantic_type": []}),
        ("text", {"locale": []}),
        ("text", {"min_words": 20, "max_words": 10}),
        ("text", {"alphabet": ""}),
        ("text", {"semantic_type": "mask"}),
        ("text", {"domain": "real.example.com"}),
    ],
)
def test_new_generator_validation(schema, generator, params):
    schema["tables"][0]["fields"] = [
        {
            "name": "value",
            "type": "string" if generator == "text" else "float",
            "generator": generator,
            "params": params,
        }
    ]
    with pytest.raises(ConfigError):
        normalize_config(schema)


@pytest.mark.parametrize(
    "pattern",
    [
        "text",
        "word",
        "sentence",
        "paragraph",
        "email",
        "username",
        "phone",
        "url",
        "ipv4",
        "ipv6",
        "mac",
        "semver",
        "log_line",
        "alphanumeric",
        "mask",
    ],
)
@pytest.mark.parametrize("locale", ["en", "uk"])
def test_text_patterns_are_configurable_and_reproducible(schema, pattern, locale):
    params = {"semantic_type": pattern, "locale": locale}
    if pattern in {"text", "word", "sentence", "paragraph"}:
        params["words"] = ["authored", "test", "tokens", "only"]
    if pattern == "mask":
        params["mask"] = "SKU-###-??"
    schema["tables"][0]["fields"] = [{"name": "value", "generator": "text", "params": params}]
    generator = DataGenerator(schema)
    rows = generator.preview(20)["data"]
    assert rows == generator.preview(20)["data"]
    assert all(isinstance(row["value"], str) and row["value"] for row in rows)
    assert len({row["value"] for row in rows}) > 1
    if pattern == "email":
        assert all(row["value"].endswith("@example.test") for row in rows)
    if pattern == "mask":
        assert all(re.fullmatch(r"SKU-\d{3}-[a-z]{2}", row["value"]) for row in rows)


def test_custom_words_names_lengths_and_lookups(schema):
    schema["tables"][0]["fields"] = [
        {"name": "city", "generator": "text", "params": {"choices": ["Kyiv", "Toronto"]}},
        {
            "name": "country",
            "generator": "lookup",
            "params": {
                "source_field": "city",
                "mapping": {"Kyiv": "Ukraine", "Toronto": "Canada"},
            },
        },
        {
            "name": "name",
            "generator": "name",
            "params": {"first_names": ["Ada"], "last_names": ["Lovelace"]},
        },
        {
            "name": "words",
            "generator": "text",
            "params": {
                "words": ["red", "blue"],
                "min_words": 3,
                "max_words": 3,
                "prefix": "[",
                "suffix": "]",
                "casing": "upper",
            },
        },
        {
            "name": "code",
            "generator": "text",
            "params": {
                "semantic_type": "alphanumeric",
                "alphabet": "ab",
                "min_length": 5,
                "max_length": 7,
            },
        },
    ]
    for row in DataGenerator(schema).preview(20)["data"]:
        assert row["country"] == {"Kyiv": "Ukraine", "Toronto": "Canada"}[row["city"]]
        assert row["name"] == "Ada Lovelace"
        assert all(token in {"RED", "BLUE"} for token in row["words"][1:-1].split())
        assert len(row["words"][1:-1].split()) == 3
        assert 5 <= len(row["code"]) <= 7 and set(row["code"]) <= {"a", "b"}


def test_bson_native_types(schema, tmp_path):
    from bson import Binary, ObjectId, decode_all

    schema["format"] = "bson"
    schema["tables"][0]["fields"] = [
        {"name": "_id", "type": "objectid", "generator": "objectid"},
        {"name": "uuid", "type": "uuid", "generator": "uuid"},
        {"name": "date", "type": "datetime", "generator": "datetime"},
        {"name": "number", "type": "integer", "generator": "sequence"},
    ]
    DataGenerator(schema).save(tmp_path)
    row = decode_all((tmp_path / "data.bson").read_bytes())[0]
    assert isinstance(row["_id"], ObjectId) and isinstance(row["uuid"], Binary)
    assert row["uuid"].subtype == 4
    assert isinstance(row["date"], datetime) and row["number"] == 1


def test_sharding_does_not_change_generated_rows(schema, tmp_path):
    schema["workers"] = 1
    DataGenerator(schema).save(tmp_path / "single")
    schema["rows_per_file"] = 73
    DataGenerator(schema).save(tmp_path / "sharded")
    combined = b"".join(
        p.read_bytes() for p in sorted((tmp_path / "sharded").glob("data.*.jsonl"))
    )
    assert combined == (tmp_path / "single/data.jsonl").read_bytes()


def test_parallel_progress_cancellation_rolls_back_owned_shards(schema, tmp_path):
    schema.update(workers=2, rows_per_file=100)
    progress = []

    def report(current, _total):
        progress.append(current)

    with pytest.raises(GenerationCancelled):
        DataGenerator(schema).save(tmp_path, progress=report, cancelled=lambda: bool(progress))
    assert not list(tmp_path.iterdir())


def test_group_splits_support_nested_json_groups(schema, tmp_path):
    schema["tables"][0]["fields"] = [
        {
            "name": "group",
            "type": "json",
            "generator": "choice",
            "params": {"choices": [{"key": 1}, {"key": 2}]},
        }
    ]
    schema["splits"] = {"train": 0.5, "test": 0.5, "group_by": "group"}
    DataGenerator(schema).save(tmp_path)
    groups = [
        set(json.dumps(json.loads(line)["group"]) for line in p.read_text().splitlines())
        for p in tmp_path.glob("data.*.jsonl")
    ]
    assert len(groups) == 2 and not groups[0] & groups[1]


def test_copy_escapes_nulls_newlines_tabs_and_end_marker(schema, tmp_path):
    schema["format"] = "sql"
    schema["tables"][0]["fields"] = [
        {
            "name": "text",
            "generator": "choice",
            "params": {"choices": ["", "\\N", "\\.", "tab\tline\n\\.\nend\r"]},
        },
        {
            "name": "missing",
            "generator": "constant",
            "params": {"value": ""},
            "edge_cases": {"null_probability": 1},
        },
    ]
    DataGenerator(schema).save(tmp_path)
    lines = (tmp_path / "data.sql").read_text().splitlines()
    assert lines[0].endswith("WITH (FORMAT text);") and lines[-1] == "\\."
    assert len(lines) == 252
    assert all(line.endswith("\t\\N") for line in lines[1:-1])
    assert any("tab\\tline\\n\\\\.\\nend\\r" in line for line in lines)
    assert any(line.startswith("\\\\N\t") for line in lines)


def test_parallel_callback_failure_rolls_back_without_deadlock(schema, tmp_path):
    schema.update(workers=2, rows_per_file=500, chunk_size=1)
    schema["tables"][0]["rows_count"] = 10000

    def fail(_current, _total):
        (tmp_path / "keep.txt").write_text("user data")
        raise ValueError("callback failed")

    with pytest.raises(ValueError, match="callback failed"):
        DataGenerator(schema).save(tmp_path, progress=fail)
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"]


def test_json_constants_do_not_share_mutable_preview_objects(schema):
    schema["tables"][0]["fields"] = [
        {
            "name": "payload",
            "type": "json",
            "generator": "constant",
            "params": {"value": {"items": [1]}},
        }
    ]
    generator = DataGenerator(schema)
    rows = generator.preview(2)["data"]
    rows[0]["payload"]["items"].append(2)
    assert generator.preview(1)["data"][0]["payload"] == {"items": [1]}


def test_triangular_integer_defaults_match_float_support(schema):
    schema["tables"][0]["fields"] = [
        {"name": "value", "type": "integer", "generator": "triangular"}
    ]
    generator = DataGenerator(schema)
    assert set(generator.generate_columns(generator.tables[0], 1000)["value"]) <= {0, 1}


def test_text_max_words_is_an_upper_bound_not_a_fixed_count(schema):
    schema["tables"][0]["fields"] = [
        {
            "name": "value",
            "generator": "text",
            "params": {"max_words": 6, "words": ["explicit", "vocabulary"]},
        }
    ]
    generator = DataGenerator(schema)
    lengths = {len(row["value"].split()) for row in generator.preview(100)["data"]}
    assert lengths == {3, 4, 5, 6}


def test_parallel_progress_finishes_exactly(schema, tmp_path):
    schema.update(workers=2, rows_per_file=73)
    progress = []
    DataGenerator(schema).save(tmp_path, progress=lambda n, _t: progress.append(n))
    assert progress[-1] == 250 and progress == sorted(progress)


def test_postgres_nul_is_rejected_without_partial_export(schema, tmp_path):
    schema.update(format="sql")
    schema["tables"][0]["fields"] = [
        {"name": "text", "generator": "constant", "params": {"value": "nul\x00value"}}
    ]
    with pytest.raises(ValueError, match="NUL"):
        DataGenerator(schema).save(tmp_path)
    assert not list(tmp_path.iterdir())


def test_postgres_all_numeric_copy_has_no_text_column_requirement(schema, tmp_path):
    schema["format"] = "sql"
    schema["tables"][0]["fields"] = [{"name": "id", "type": "integer", "generator": "sequence"}]
    DataGenerator(schema).save(tmp_path)
    lines = (tmp_path / "data.sql").read_text().splitlines()
    assert lines[1] == "1" and lines[-2] == "250"


def test_workspace_build_redirect_invalidates_only_migration_metadata(tmp_path, monkeypatch):
    build_directory = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "scripts/workspace.py")
    )["build_directory"]
    monkeypatch.setitem(build_directory.__globals__, "ROOT", tmp_path)
    frontend = tmp_path / "apps/zero_data"
    for directory in ["build/web", "build/linux", ".dart_tool/flutter_build"]:
        (frontend / directory).mkdir(parents=True)
    (frontend / "build/web/index.html").write_text("existing Web build")
    (frontend / "build/linux/CMakeCache.txt").write_text("stale paths")
    (frontend / ".dart_tool/flutter_build/output.stamp").write_text("stale aliases")
    (frontend / ".dart_tool/package_config.json").write_text("keep package metadata")
    destination = build_directory()
    assert (frontend / "build").is_symlink()
    assert (frontend / "build").resolve() == destination
    assert (destination / "web/index.html").read_text() == "existing Web build"
    assert not (destination / "linux").exists()
    assert not (frontend / ".dart_tool/flutter_build").exists()
    assert (frontend / ".dart_tool/package_config.json").is_file()
    (destination / "linux").mkdir()
    assert build_directory() == destination
    assert (destination / "linux").is_dir()


@pytest.mark.parametrize("conflict", ["unrelated_symlink", "two_build_directories"])
def test_workspace_build_redirect_refuses_unrelated_paths(tmp_path, monkeypatch, conflict):
    build_directory = runpy.run_path(
        str(Path(__file__).resolve().parents[1] / "scripts/workspace.py")
    )["build_directory"]
    monkeypatch.setitem(build_directory.__globals__, "ROOT", tmp_path)
    frontend = tmp_path / "apps/zero_data"
    frontend.mkdir(parents=True)
    if conflict == "unrelated_symlink":
        elsewhere = tmp_path / "other-build"
        elsewhere.mkdir()
        (elsewhere / "keep.txt").write_text("user configuration")
        (frontend / "build").symlink_to(elsewhere, target_is_directory=True)
    else:
        (frontend / "build").mkdir()
        (tmp_path / ".cache/flutter-build").mkdir(parents=True)
        (frontend / "build/keep.txt").write_text("existing build")
    with pytest.raises(ValueError):
        build_directory()
    assert (frontend / "build/keep.txt").is_file()
