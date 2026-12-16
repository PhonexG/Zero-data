# Zero-Data Assistant Training, Evaluation & Local Deployment Kit

Offline toolkit for training, evaluating, and deploying lightweight local LLMs (`Bonsai-8B`, `Bonsai-4B`, `Qwen2.5-Coder-3B`, `Qwen3-4B`) for Zero-Data's `ConfigAssistant`.

## 1. Local On-Demand Deployment (Bonsai-8B Default)

Zero-Data ships with an on-demand, zero-idle local `llama-server` manager (`zero_data.local_llm`).
It caps CPU threads (`min(4, physical_cores // 2)`), lowers scheduling priority (`nice +15`), uses a 4096 context with quantized KV cache (`q4_0` for Bonsai, `q8_0` for Qwen), auto-unloads after `ZDG_LOCAL_LLM_IDLE_SEC` (default `300s`), and immediately unloads when a heavy dataset export starts.

Download and configure a local preset:

```bash
# Default: Bonsai-8B 1-bit Q1_0_g128 (~1.1 GB, requires PrismML llama.cpp fork)
./zero-data ai-setup bonsai-8b

# Ultra-compact 1-bit (~560 MB, PrismML llama.cpp fork)
./zero-data ai-setup bonsai-4b

# Standard upstream llama.cpp compatible presets:
./zero-data ai-setup qwen-3b
./zero-data ai-setup qwen3-4b
```

For Bonsai 1-bit presets (`Q1_0_g128`), build the PrismML `llama.cpp` fork if your system `llama-server` does not include `Q1_0_g128`:

```bash
git clone https://github.com/PrismML-Eng/llama.cpp prism-llama.cpp
cmake -S prism-llama.cpp -B prism-llama.cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build prism-llama.cpp/build --target llama-server -j
export ZDG_LLAMA_SERVER=$PWD/prism-llama.cpp/build/bin/llama-server
```

Optional environment variables:
- `ZDG_LOCAL_LLM_IDLE_SEC=300` — auto-unload idle timeout in seconds
- `ZDG_LOCAL_LLM_GPU_LAYERS=0` — set `>0` (e.g. `99`) to offload layers to GPU
- `ZDG_LOG_ASSISTANT_FEEDBACK=1` — opt-in sanitized `(prompt, config)` feedback logging to `.zero-data/assistant_feedback.jsonl`

## 2. Generate 100% Oracle-Verified EN + UK Corpus

Every generated SFT sample is verified through both `normalize_config()` and `DataGenerator(config).preview(2)`. Every DPO rejected sample is verified to fail validation.

```bash
# Quick smoke test (20 examples)
python scripts/assistant_training/generate_corpus.py --count 20

# Full training corpus (e.g. 2,000 EN + UK SFT & DPO examples)
python scripts/assistant_training/generate_corpus.py --count 2000 --out-dir .zero-data/assistant_corpus
```

## 3. Evaluate Any OpenAI-Compatible Endpoint (40 EN + UK Prompts)

Measures JSON parse rate, `normalize_config()` pass@1 and pass@repair, `preview(2)` pass rate, and requirement coverage across 20 English + 20 Ukrainian prompts:

```bash
# Verify benchmark suite structure offline
python scripts/assistant_training/eval_assistant.py --dry-run

# Benchmark local Bonsai-8B or Qwen server
python scripts/assistant_training/eval_assistant.py \
  --base-url http://127.0.0.1:8080/v1 \
  --model bonsai-8b \
  --out .zero-data/eval_bonsai8b.json
```

## 4. QLoRA SFT -> DPO Fine-Tuning & GGUF Export

Requires GPU training dependencies (`pip install torch transformers peft trl datasets bitsandbytes accelerate`):

```bash
python scripts/assistant_training/train_lora.py \
  --base-model Qwen/Qwen2.5-Coder-3B-Instruct \
  --sft-data .zero-data/assistant_corpus/sft.jsonl \
  --dpo-data .zero-data/assistant_corpus/dpo.jsonl \
  --output-dir .zero-data/assistant_lora \
  --merge --quant Q4_K_M

# Or print llama.cpp GGUF conversion/quantization commands without training:
python scripts/assistant_training/train_lora.py --print-gguf-commands --quant Q4_K_M
```

## 5. Optional Grounding-Verified Post-Distillation

Rewrite deterministic procedural JSONL records for richer phrasing/CoT using a teacher LLM while rejecting any hallucinated row that drops or alters a grounded fact (`contains_fact`):

```bash
python scripts/assistant_training/distill_verified.py \
  --input path/to/training.train.jsonl \
  --output path/to/training.train.distilled.jsonl \
  --base-url http://127.0.0.1:8080/v1 \
  --model bonsai-8b
```
