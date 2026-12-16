#!/usr/bin/env python3
"""PEFT + TRL (SFTTrainer -> DPOTrainer) QLoRA training & GGUF export helper."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def gguf_export_commands(
    merged_dir: Path,
    gguf_out_dir: Path,
    *,
    quant: str = "Q4_K_M",
    llama_cpp_dir: Path = Path("llama.cpp"),
) -> list[str]:
    """Return reproducible llama.cpp conversion & quantization commands."""
    f16_path = gguf_out_dir / f"{merged_dir.name}-f16.gguf"
    quant_path = gguf_out_dir / f"{merged_dir.name}-{quant}.gguf"
    return [
        f"mkdir -p {gguf_out_dir}",
        f"python {llama_cpp_dir}/convert_hf_to_gguf.py {merged_dir} "
        f"--outfile {f16_path} --outtype f16",
        f"{llama_cpp_dir}/build/bin/llama-quantize {f16_path} {quant_path} {quant}",
    ]


def run_training(args: argparse.Namespace) -> None:
    try:
        import torch
        from datasets import load_dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        from trl import DPOConfig, DPOTrainer, SFTConfig, SFTTrainer
    except ImportError as exc:
        raise SystemExit(
            f"Missing training dependency ({exc}). Install with:\n"
            "  pip install torch transformers peft trl datasets bitsandbytes accelerate"
        ) from None

    out_dir = Path(args.output_dir)
    sft_dir = out_dir / "sft_adapter"
    dpo_dir = out_dir / "dpo_adapter"
    merged_dir = out_dir / "merged_hf"
    out_dir.mkdir(parents=True, exist_ok=True)

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16
        if torch.cuda.is_bf16_supported()
        else torch.float16,
    )
    tokenizer = AutoTokenizer.from_pretrained(args.base_model, use_fast=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        args.base_model,
        quantization_config=bnb_config,
        device_map="auto",
    )
    model = prepare_model_for_kbit_training(model)

    lora_config = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )
    model = get_peft_model(model, lora_config)

    # Stage 1: SFT on Oracle-verified JSON schemas
    sft_ds = load_dataset("json", data_files=str(args.sft_data), split="train")
    sft_cfg = SFTConfig(
        output_dir=str(sft_dir),
        num_train_epochs=args.sft_epochs,
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.sft_lr,
        max_length=args.max_seq_len,
        logging_steps=10,
        save_strategy="epoch",
        bf16=torch.cuda.is_bf16_supported(),
        fp16=not torch.cuda.is_bf16_supported(),
        report_to="none",
    )
    sft_trainer = SFTTrainer(
        model=model,
        args=sft_cfg,
        train_dataset=sft_ds,
        processing_class=tokenizer,
    )
    sft_trainer.train()
    sft_trainer.save_model(str(sft_dir))
    tokenizer.save_pretrained(str(sft_dir))

    # Stage 2: Optional DPO on Oracle-verified chosen vs rejected pairs
    final_adapter = sft_dir
    if args.dpo_data and Path(args.dpo_data).is_file():
        dpo_ds = load_dataset("json", data_files=str(args.dpo_data), split="train")
        dpo_cfg = DPOConfig(
            output_dir=str(dpo_dir),
            num_train_epochs=args.dpo_epochs,
            per_device_train_batch_size=max(1, args.batch_size // 2),
            gradient_accumulation_steps=args.grad_accum * 2,
            learning_rate=args.dpo_lr,
            beta=0.1,
            max_length=args.max_seq_len,
            logging_steps=10,
            save_strategy="epoch",
            bf16=torch.cuda.is_bf16_supported(),
            fp16=not torch.cuda.is_bf16_supported(),
            report_to="none",
        )
        dpo_trainer = DPOTrainer(
            model=sft_trainer.model,
            args=dpo_cfg,
            train_dataset=dpo_ds,
            processing_class=tokenizer,
        )
        dpo_trainer.train()
        dpo_trainer.save_model(str(dpo_dir))
        tokenizer.save_pretrained(str(dpo_dir))
        final_adapter = dpo_dir

    if args.merge:
        from peft import PeftModel

        base_fp16 = AutoModelForCausalLM.from_pretrained(
            args.base_model,
            torch_dtype=torch.float16,
            device_map="auto",
        )
        merged = PeftModel.from_pretrained(base_fp16, str(final_adapter)).merge_and_unload()
        merged.save_pretrained(str(merged_dir), safe_serialization=True)
        tokenizer.save_pretrained(str(merged_dir))
        print("\nMerged model saved. Export to GGUF with:")
        for cmd in gguf_export_commands(merged_dir, out_dir / "gguf", quant=args.quant):
            print(f"  {cmd}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fine-tune a compact Zero-Data ConfigAssistant via QLoRA (SFT -> DPO)."
    )
    parser.add_argument(
        "--base-model",
        default="Qwen/Qwen2.5-Coder-3B-Instruct",
        help="HuggingFace base model ID (e.g. Qwen/Qwen2.5-Coder-3B-Instruct or Qwen/Qwen3-4B)",
    )
    parser.add_argument(
        "--sft-data", type=Path, default=Path(".zero-data/assistant_corpus/sft.jsonl")
    )
    parser.add_argument(
        "--dpo-data", type=Path, default=Path(".zero-data/assistant_corpus/dpo.jsonl")
    )
    parser.add_argument("--output-dir", type=Path, default=Path(".zero-data/assistant_lora"))
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--sft-epochs", type=int, default=3)
    parser.add_argument("--dpo-epochs", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--sft-lr", type=float, default=2e-4)
    parser.add_argument("--dpo-lr", type=float, default=5e-5)
    parser.add_argument("--max-seq-len", type=int, default=4096)
    parser.add_argument(
        "--merge", action="store_true", help="Merge LoRA adapter into FP16 HF weights"
    )
    parser.add_argument(
        "--quant", default="Q4_K_M", help="Target GGUF quant (Q4_K_M, IQ4_XS, Q8_0)"
    )
    parser.add_argument(
        "--print-gguf-commands",
        action="store_true",
        help="Print llama-quantize GGUF export commands and exit without training",
    )
    args = parser.parse_args(argv)

    if args.print_gguf_commands:
        cmds = gguf_export_commands(
            args.output_dir / "merged_hf", args.output_dir / "gguf", quant=args.quant
        )
        print(json.dumps({"commands": cmds}, indent=2))
        return 0

    run_training(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
