#!/usr/bin/env python3
"""Optional post-generation phrasing/CoT distillation with strict grounding re-verification."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))

from zero_data.ai import ConfigAssistant, ModelError  # noqa: E402
from zero_data.procedural.runtime import contains_fact  # noqa: E402

RewriteFn = Callable[[dict[str, Any]], dict[str, Any]]


def verify_row_grounding(record: dict[str, Any], rewritten: dict[str, Any]) -> bool:
    """Verify rewritten request/thought/answer preserve every grounded fact verbatim."""
    facts = record.get("facts")
    if not isinstance(facts, dict):
        return False

    orig_user = _extract_user_text(record)
    new_user = rewritten.get("user")
    if not isinstance(new_user, str) or not new_user.strip():
        return False
    # Any fact that was present in the original user prompt must remain in the rewritten prompt.
    for val in facts.values():
        if orig_user and contains_fact(orig_user, val) and not contains_fact(new_user, val):
            return False

    target = record.get("target") if isinstance(record.get("target"), dict) else {}
    orig_answer = target.get("final_answer")
    if isinstance(orig_answer, str) and orig_answer:
        new_answer = rewritten.get("final_answer")
        if not isinstance(new_answer, str) or not new_answer.strip():
            return False
        for val in facts.values():
            if contains_fact(orig_answer, val) and not contains_fact(new_answer, val):
                return False

    orig_thought = record.get("thought")
    if isinstance(orig_thought, str) and orig_thought:
        new_thought = rewritten.get("thought")
        if not isinstance(new_thought, str) or not new_thought.strip():
            return False
        for val in facts.values():
            if contains_fact(orig_thought, val) and not contains_fact(new_thought, val):
                return False

    return True


def _extract_user_text(record: dict[str, Any]) -> str:
    messages = record.get("messages")
    if isinstance(messages, list):
        for msg in messages:
            if isinstance(msg, dict) and msg.get("role") == "user":
                return str(msg.get("content", ""))
    return str(record.get("request", ""))


def _apply_rewrite(record: dict[str, Any], rewritten: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(record)
    new_user = rewritten["user"].strip()
    messages = out.get("messages")
    if isinstance(messages, list):
        for msg in messages:
            if isinstance(msg, dict) and msg.get("role") == "user":
                msg["content"] = new_user
                break
        if isinstance(rewritten.get("final_answer"), str) and messages:
            last = messages[-1]
            if isinstance(last, dict) and last.get("role") == "assistant":
                target = out.get("target")
                if isinstance(target, dict) and "final_answer" in target:
                    last["content"] = rewritten["final_answer"].strip()
    if isinstance(out.get("target"), dict) and "final_answer" in out["target"]:
        if isinstance(rewritten.get("final_answer"), str):
            out["target"]["final_answer"] = rewritten["final_answer"].strip()
    if isinstance(rewritten.get("thought"), str) and "thought" in out:
        out["thought"] = rewritten["thought"].strip()
    out["distilled"] = True
    return out


def _make_llm_rewriter(
    base_url: str,
    model: str,
    *,
    api_key: str = "",
    temperature: float = 0.6,
    timeout: float = 60.0,
) -> RewriteFn:
    assistant = ConfigAssistant(
        base_url=base_url, model=model, api_key=api_key, timeout=timeout
    )
    rewrite_schema = {
        "type": "object",
        "properties": {
            "user": {"type": "string", "minLength": 1},
            "thought": {"type": "string"},
            "final_answer": {"type": "string"},
        },
        "required": ["user"],
        "additionalProperties": False,
    }

    def rewrite(record: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "facts": record.get("facts", {}),
            "user": _extract_user_text(record),
            "thought": record.get("thought", ""),
            "final_answer": (record.get("target") or {}).get("final_answer", ""),
        }
        messages = [
            {
                "role": "system",
                "content": (
                    "Paraphrase the user request, optional thought, and optional final_answer "
                    "into natural human wording. Output ONLY JSON with keys 'user', 'thought', "
                    "'final_answer'. NEVER alter, round, or drop any value from 'facts'."
                ),
            },
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        result = assistant._complete(
            messages,
            {
                "temperature": temperature,
                "max_tokens": 1024,
                "_json_schema": rewrite_schema,
                "_json_schema_name": "verified_distill",
            },
        )
        if not isinstance(result, dict):
            raise ModelError("Teacher did not return a JSON object")
        return result

    return rewrite


def distill_jsonl(
    input_path: Path,
    output_path: Path,
    *,
    rewrite_fn: RewriteFn,
    keep_original_on_reject: bool = False,
    limit: int | None = None,
) -> dict[str, int]:
    """Distill phrasing/CoT on a JSONL export and reject any row failing fact grounding."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    processed = 0
    accepted = 0
    rejected = 0
    errors = 0

    with (
        input_path.open("r", encoding="utf-8") as inp,
        output_path.open("w", encoding="utf-8") as out,
    ):
        for line in inp:
            if limit is not None and processed >= limit:
                break
            line = line.strip()
            if not line:
                continue
            processed += 1
            record = json.loads(line)
            try:
                rewritten = rewrite_fn(record)
            except (ModelError, ValueError):
                errors += 1
                rejected += 1
                if keep_original_on_reject:
                    out.write(json.dumps(record, ensure_ascii=False) + "\n")
                continue

            if verify_row_grounding(record, rewritten):
                updated = _apply_rewrite(record, rewritten)
                out.write(json.dumps(updated, ensure_ascii=False) + "\n")
                accepted += 1
            else:
                rejected += 1
                if keep_original_on_reject:
                    out.write(json.dumps(record, ensure_ascii=False) + "\n")

    return {
        "processed": processed,
        "accepted": accepted,
        "rejected": rejected,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Distill phrasing/CoT via a teacher LLM and re-verify fact grounding."
    )
    parser.add_argument("--input", type=Path, required=True, help="Input procedural JSONL file")
    parser.add_argument("--output", type=Path, required=True, help="Output verified JSONL file")
    parser.add_argument(
        "--base-url", default="http://127.0.0.1:8080/v1", help="Teacher LLM URL"
    )
    parser.add_argument("--model", default="bonsai-8b", help="Teacher model name")
    parser.add_argument("--api-key", default="", help="Optional Bearer token")
    parser.add_argument("--temperature", type=float, default=0.6)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--keep-original-on-reject",
        action="store_true",
        help="Keep original deterministic row when teacher rewrite fails grounding check",
    )
    args = parser.parse_args(argv)

    rewriter = _make_llm_rewriter(
        args.base_url,
        args.model,
        api_key=args.api_key,
        temperature=args.temperature,
    )
    stats = distill_jsonl(
        args.input,
        args.output,
        rewrite_fn=rewriter,
        keep_original_on_reject=args.keep_original_on_reject,
        limit=args.limit,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
