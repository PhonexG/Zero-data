"""Separate training renderers; keep user observations inside untrusted data frames."""

from __future__ import annotations

from typing import Any

import orjson

REACT_KEYS = ("thought", "tool", "args", "final_answer", "clarification")
QWEN_PREFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def json_text(value: Any) -> str:
    return orjson.dumps(value).decode()


def completion_object(target: dict, thought: str) -> dict:
    return {
        "thought": thought,
        "tool": target.get("tool"),
        "args": target.get("args"),
        "final_answer": target.get("final_answer"),
        "clarification": target.get("clarification"),
    }


def _escape_untrusted(
    value: str, *, escape_chatml: bool = True, escape_html: bool = False
) -> str:
    """Apply configurable untrusted-data escaping for ChatML delimiters and HTML chars."""
    if escape_html:
        value = (
            value.replace("&", "\\u0026")
            .replace("+", "\\u002B")
            .replace("'", "\\u0027")
            .replace("<", "\\u003C")
            .replace(">", "\\u003E")
        )
    if escape_chatml:
        value = value.replace("<|", "\\u003c|")
    return value


def completion_content(profile: dict, target: dict, thought: str, output: Any = None) -> str:
    if profile["kind"] == "qwen-react":
        return json_text(completion_object(target, thought))
    if output is not None:
        return output if isinstance(output, str) else json_text(output)
    if "tool" in target:
        return json_text(target)
    return target.get("final_answer", target.get("clarification", ""))


def canonical_record(record: dict, profile: dict) -> dict:
    """Undo only configured output-key renames, without weakening record validation."""
    reverse = {value: key for key, value in profile.get("field_names", {}).items()}
    result = {reverse.get(key, key): value for key, value in record.items()}
    split_names = {value: key for key, value in profile.get("split_names", {}).items()}
    if "split" in result:
        result["split"] = split_names.get(result["split"], result["split"])
    return result


def export_record(record: dict, profile: dict) -> dict:
    names = profile.get("field_names", {})
    result = {names.get(key, key): value for key, value in record.items()}
    if "split" in result:
        result["split"] = profile.get("split_names", {}).get(result["split"], result["split"])
    return result


def render(
    profile: dict,
    system: str,
    request: str,
    memory: dict | list,
    history: list[dict],
    target: dict,
    thought: str,
    output: Any = None,
    *,
    rejected: Any = None,
) -> dict:
    memory_array = (
        [memory]
        if isinstance(memory, dict) and memory
        else (memory if isinstance(memory, list) else [])
    )
    system_text = system + "\nMemory: " + json_text(memory_array) if memory_array else system
    messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": request},
    ]
    for item in history:
        messages.append(
            {
                "role": "assistant",
                "content": completion_content(
                    profile, item["target"], item["thought"], item.get("output")
                ),
            }
        )
        messages.append(
            {
                "role": "tool",
                "name": item["target"]["tool"],
                "content": json_text(item["observation"]),
            }
        )

    kind = profile["kind"]
    esc_chatml = profile.get("escape_chatml", True)
    esc_html = profile.get("escape_html", False)
    suffix = "<|im_end|>\n" if kind == "qwen-react" else profile["completion_suffix"]
    content = completion_content(profile, target, thought, output)
    completion = content + suffix
    result_messages = messages + [{"role": "assistant", "content": content}]
    conversations: list[dict[str, str]] | None = None

    if kind == "qwen-react":
        frames = []
        for message in messages:
            role = message["role"]
            frame_content = message["content"]
            if role == "tool":
                frame_content = "Execution observation: " + frame_content
            escaped = _escape_untrusted(
                frame_content, escape_chatml=esc_chatml, escape_html=esc_html
            )
            frames.append(f"<|im_start|>{role}\n{escaped}")
        prompt = "<|im_end|>\n".join(frames) + QWEN_PREFIX
    elif kind == "pretraining":
        prompt = ""
        completion = f"{request}\n{content}{suffix}"
    elif kind == "alpaca":
        prompt = json_text({"instruction": system_text, "input": request})
    elif kind == "sharegpt":
        conversations = [
            {
                "from": "system"
                if m["role"] == "system"
                else "human"
                if m["role"] == "user"
                else "gpt"
                if m["role"] == "assistant"
                else "tool",
                "value": m["content"],
            }
            for m in result_messages
        ]
        prompt = json_text({"conversations": conversations})
    elif kind in {"prompt_completion", "dpo"}:
        prompt = json_text(messages) + profile["assistant_prefix"]
    else:
        prompt = json_text(messages)

    out: dict[str, Any] = {
        "prompt": prompt,
        "completion": completion,
        "text": prompt + completion,
        "assistant_prefix_end_char": len(prompt),
        "messages": result_messages,
    }
    if kind == "alpaca":
        out["instruction"] = system_text
        out["input"] = request
        out["output"] = completion
    elif kind == "sharegpt":
        out["conversations"] = conversations
    elif kind == "dpo":
        out["chosen"] = completion
        out["rejected"] = (
            rejected
            if isinstance(rejected, str)
            else json_text(rejected)
            if rejected is not None
            else ""
        )
    return out


def training_record(record: dict, profile: dict) -> dict:
    """Return ONLY framework-native fields for zero-boilerplate TRL/Unsloth/Axolotl training."""
    canon = canonical_record(record, profile)
    kind = profile.get("kind", "messages")
    if kind == "alpaca":
        return {
            "instruction": canon.get("instruction", ""),
            "input": canon.get("input", ""),
            "output": canon.get("output", canon.get("completion", "")),
        }
    if kind == "sharegpt":
        return {"conversations": canon.get("conversations", [])}
    if kind == "dpo":
        return {
            "prompt": canon.get("prompt", ""),
            "chosen": canon.get("chosen", canon.get("completion", "")),
            "rejected": canon.get("rejected", ""),
        }
    if kind == "prompt_completion":
        return {
            "prompt": canon.get("prompt", ""),
            "completion": canon.get("completion", ""),
        }
    if kind == "pretraining":
        return {"text": canon.get("text", "")}
    return {"messages": canon.get("messages", [])}
