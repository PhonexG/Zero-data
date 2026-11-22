# Performance and large datasets

Zero-Data is a synthetic generator, not an unlimited-throughput promise. This page separates measured export performance from resource limits, download/packaging costs and billion-row extrapolation.

## What changed

The earlier compact pipeline vectorized some samples but then built a Python dictionary for every row, sent those dictionaries back from worker processes, updated statistics per cell and serialized/wrote rows through one central writer. That made extra workers slower on short CSV workloads.

Ordinary tables keep NumPy columns and native Polars flat CSV/JSON encoding. Scenario tables instead use bounded semantic document batches; they do not slow unrelated columns with a whole-record planner. Each worker generates/encodes/writes its own data and provenance; only small progress/ownership/summaries cross IPC. BSON/nested JSON/INSERT use bounded document conversion, not a false zero-copy claim.

## Procedural benchmark: generation, writing and exact audit

Author a schema with enough finite semantic capacity, then run:

```sh
nix develop .#backend --command python tests/fixtures/procedural.py --domain inventory --families 100000 --output /tmp/opencode/my-inventory.schema.json
nix develop .#backend --command python scripts/benchmark_procedural.py /tmp/opencode/my-inventory.schema.json --workers 1 --report /tmp/opencode/my-inventory-w1.json
nix develop .#backend --command python scripts/benchmark_procedural.py /tmp/opencode/my-inventory.schema.json --workers 4 --report /tmp/opencode/my-inventory-w4.json
```

The fixture is explicit artificial authoring for tests/documentation, **not a runtime
domain preset**. `benchmark_procedural.py` requires offline scenario tables, forces
JSONL and never injects a pack/vocabulary. Options: positional schema, `--families`
(drops exact quotas when explicitly overriding), `--workers` (default 1),
`--rows-per-file` (default 25,000), `--directory` (default `/tmp/opencode`), optional
`--output` (new/empty retained dataset) and `--report` (exclusive creation).

It measures compilation, a **serial generation-only** pass, and a separate full export
of the same indices, including exact replay/SQLite audit. The pure pass remains serial
even when the export uses four workers; do not present it as parallel throughput.
Worker generation, encoding/write and provenance seconds are sums across workers,
not parallel wall time. `export_seconds` is external `save()` wall time; `timings`
separates generation/write wall, summed worker phases, audit and end-to-end before
ZIP/download. Buffered writes do not certify durable `fsync` or cold-cache throughput.

### Measurement conditions

Final measurements on 2026-11-22 used 12 logical CPUs, Nix Python 3.14.7, NumPy 2.5.2,
SciPy 1.18.1, Polars 1.42.1, orjson 3.11.9 and PyMongo 4.17.0. `/tmp/opencode` is on
root ext4 `/dev/nvme0n1p2`, not tmpfs. Native Polars/BLAS threads are 1, seed 42,
uncompressed JSONL, source shards 25,000, maximum chunk 100,000. Actual scenario
batches were 83 inventory records or 130 messenger records from declared text budgets.
These are individual observed runs, not a controlled repeated median; some verification
tools/builds ran concurrently and can affect timing.

The full-range planner `seeded-full-range-affine-v1` is used in the final runs below.
Earlier pre-fix CSV/SFT measurements are not silently substituted for current results.

| Contract | Rows / families | Workers | Compile s | Serial generation-only s | Generate + write wall s | Audit s | Export wall s | Export rows/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Messenger pilot | 1,440 / 330 | 1 | 0.009604 | 0.325337 | 0.365599 | 0.672905 | 1.060203 | 1,358 |
| Inventory | 100,000 / 100,000 | 1 | 0.003093 | 26.373923 | 26.139011 | 47.065250 | 73.215365 | 1,366 |
| Inventory | 100,000 / 100,000 | 4 | 0.002782 | 23.341488 | 7.984924 | 45.339138 | 53.334710 | 1,875 |
| Messenger | 115,200 / 26,400 | 1 | 0.009391 | 24.630825 | 28.853235 | 61.917869 | 90.791691 | 1,269 |
| Messenger | 115,200 / 26,400 | 4 | 0.009139 | 24.981958 | 11.524410 | 61.649185 | 73.194732 | 1,574 |

Inventory's write phase improved about **3.27×** with four workers; end-to-end improved
about **1.37×** because exact audit remains serial. Its final 1/4-worker data digest
was identical: `d903eb4a270b71c9e59ff0a390d571c5766755dfdb099a9f8febd9ffd3c463c1`.
Worker counts differ in config/manifest metadata, not logical record bytes.

Messenger's generation/write phase improved **2.50×** with four workers; end-to-end
improved **1.24×**. The five source shards do not divide evenly across four workers,
and serial replay/index audit still took about 62 seconds. Both final exports passed
with identical quality metrics and data digest:
`052dc8d8b5352822c9cd2d9295adcbc34c239961a77a86e0394f90e3e4f8e956`.

| Contract / workers | Summed worker generation s | Summed encode/write s | Summed provenance s | JSONL data bytes | All retained bytes | Temporary audit-index bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pilot / 1 | 0.325746 | 0.032026 | 0.004866 | 8,773,837 | 9,857,293 | 12,550,144 |
| Inventory / 1 | 24.974988 | 0.832120 | 0.240051 | 219,945,946 | 268,208,327 | 166,297,600 |
| Inventory / 4 | 26.718434 | 0.884575 | 0.256100 | 219,945,946 | 268,208,319 | 166,297,600 |
| Messenger / 1 | 25.757596 | 2.545128 | 0.381507 | 702,304,213 | 780,744,272 | 1,005,928,448 |
| Messenger / 4 | 28.444945 | 2.441579 | 0.433046 | 702,304,213 | 780,744,269 | 1,005,928,448 |

`audit_index_bytes` is the final SQLite file size before automatic removal, **not** a
peak of every filesystem allocation. Metadata/provenance are real costs; audit indexes
store original prompts/pairs alongside hashes and can be wider than the data. Use
`ZDG_AUDIT_TMP_DIR` for another suitable local scratch disk if necessary.

### Reproduce the large messenger contract

Start with the authored pilot and multiply **both** its family total and every exact
group quota by 80. Do not use the benchmark's `--families` override here: it deliberately
drops exact group quotas rather than silently preserving incompatible counts.
All paths below must be unused:

```sh
nix develop .#backend --command python tests/fixtures/procedural.py --domain messenger --pilot --output /tmp/opencode/my-messenger-pilot.schema.json
nix develop .#backend --command python -c '
import json
from pathlib import Path

schema = json.loads(Path("/tmp/opencode/my-messenger-pilot.schema.json").read_text())
scenario = schema["tables"][0]["scenario"]
scenario["families"] *= 80
scenario["family_counts"] = {
    name: count * 80 for name, count in scenario["family_counts"].items()
}
with Path("/tmp/opencode/my-messenger-large.schema.json").open("x", encoding="utf-8") as target:
    json.dump(schema, target, ensure_ascii=False, indent=2)
    target.write("\n")
'
nix develop .#backend --command python scripts/benchmark_procedural.py /tmp/opencode/my-messenger-large.schema.json --workers 1 --report /tmp/opencode/my-messenger-large-w1.json
nix develop .#backend --command python scripts/benchmark_procedural.py /tmp/opencode/my-messenger-large.schema.json --workers 4 --report /tmp/opencode/my-messenger-large-w4.json
```

The final pack SHA-256 was
`1f1234e58360e9ab343bbaa5834ced97ebc704b240d20f507a4cc59cfee62571`.
The large set contains **92,160 / 11,520 / 11,520** train/validation/test records in
**21,120 / 2,640 / 2,640** disjoint families. Its 40,800 action payloads were all distinct;
empty memory was 41.67%, nonliteral grounded identities 82.35%, and the three search
positions occurred 1,600 times each. Mean/max text was **1,130.27 / 1,711 Unicode
characters**. These are the same authored semantic rules as the pilot, not new language
knowledge or 115,200 manually reviewed examples. Exact token and LoRA checks remain
`not_checked`.

### Semantic pilot and reviewed scope

The final pilot (`tests/fixtures/procedural.py --domain messenger --pilot`) contains
1,152 train / 144 validation / 144 test rows; 264 / 33 / 33 families. Every family stays
in one split. Total buckets: direct 180, memory 240, search 300, ambiguity 180,
runtime 480, negative 60. Outcomes: tool 690, final answer 570, clarification 180.

- Empty memory: 600/1,440 = **41.67%**.
- Nonliteral grounded identities: 420/510 action rows = **82.35%**; direct identities
  90/510 = 17.65%. Search-query rows/terminal turns are not that denominator.
- Distinct action payloads: **510/510**, with authored differing intents and actual
  quantity/date/time content, not counter-only suffixes.
- Three search positions: **20 each**. All 12 paths exist in each split.
- Mean/full maximum text: **1,130.32 / 1,711 Unicode characters**, not tokens.
- Mandatory replay/structural/grounding/trajectory/snapshot/duplicate/leakage/coverage
  checks passed; exact tokenizer and LoRA checks remain `not_checked`.

Manually inspected one complete actual-file trajectory for every path/split:
**36 trajectories / 69 records**. Found/fixed: Qwen structured assistant content reused
the previous request/observation; number agreement such as “63 одиниць”; partial dates,
extra quoted-payload punctuation/trailing spaces; an intent change mislabelled as only
politeness; and leading `@aaaa…` handles from a 64-bit shift in a much larger Cartesian
space. Added independent message/target checks, explicit authored noun/date/time rules,
correct intent labels and full-range finite permutation; regenerated and reaudited.
This scoped review is not universal linguistic certification or downstream LoRA proof.
The fixtures use artificial local tools, not a verified live MCP contract.

### RSS definition

`rss_parent_process_mib` is Linux `/proc/self/status` `VmHWM` for the actual benchmark
executable. Final pilot: **144.23 MiB**; inventory 1/4 workers: **142.50 / 142.71 MiB**.
Largest-child `ru_maxrss` at four inventory workers: **130.95 MiB**, not their sum.
Large messenger parent 1/4 workers: **144.06 / 143.76 MiB**; largest child at four
workers: **139.43 MiB**, again not total concurrent memory.

The legacy `rss_parent_mib`/`rss_largest_child_mib` fields use `getrusage.ru_maxrss`.
This can retain a pre-exec launcher's high water: observed an otherwise empty Python
process reporting 43.06 MiB via rusage but 13.69 MiB via its own `VmHWM`; one Nix-launched
run inherited about 345 MiB while the benchmark executable itself peaked near 144 MiB.
Serial child values can describe helper/resource-tracker processes, not a shard worker.
None of these numbers is total concurrent/cgroup memory. Imports/native buffers and
each worker's bounded data add up; use cgroup/process sampling for an actual total.

## Ordinary column benchmark

From the repository root:

```sh
nix develop .#backend --command python scripts/benchmark.py --rows 10000000 --workers 1 --format csv --rows-per-file 1000000
nix develop .#backend --command python scripts/benchmark.py --rows 10000000 --workers 4 --format csv --rows-per-file 1000000
nix develop .#backend --command python scripts/benchmark.py --rows 10000000 --workers 4 --format jsonl --rows-per-file 1000000
nix develop .#backend --command python scripts/benchmark.py --rows 10000000 --workers 4 --format bson --rows-per-file 1000000
nix develop .#backend --command python scripts/benchmark.py --rows 10000000 --workers 4 --format sql --rows-per-file 1000000
```

Options: `--rows`, `--workers` (0 auto), `--format`, `--chunk-size`, `--rows-per-file`, `--text choice|words|sentence|template`, `--gzip`, `--directory`. The default temporary parent is `/tmp/opencode` on the development machine; use `--directory` for a representative filesystem elsewhere.

The script's five-column schema is a counting ID, normal score, uniform count, three
explicit artificial labels and configurable text. `words`/`sentence` supply three
explicit stress-test tokens, not a hidden vocabulary. `template` is a counter label,
not coherent SFT material. Default shard size is 250,000; commands above override it.

The script reports wall time, rows/s, encoded bytes, MiB/s, effective workers/batch rows, Python version, logical CPUs and **separate** parent/largest-child maximum RSS. It creates temporary output and removes its own dataset afterward. It does not package ZIP, download files, import into a database or call a model.

### Measurement conditions

Observed locally on 2026-11-22:

- 12 logical CPUs visible; four shard workers used for the parallel samples.
- Nix Python 3.14.7; NumPy 2.5.2, SciPy 1.18.1, Polars 1.42.1, orjson 3.11.9, PyMongo 4.17.0.
- `/tmp/opencode` was on the root ext4 filesystem backed by `/dev/nvme0n1p2`, **not tmpfs**.
- `POLARS_MAX_THREADS=1`, `OPENBLAS_NUM_THREADS=1`; shard processes own parallelism.
- Uncompressed file export, 1-million source rows/file, maximum batch 100,000. Soft memory estimates can reduce actual batches; the benchmark reports this.
- Buffered writes; **no durable `fsync` guarantee**, cold-cache guarantee or statistically rigorous repeated-run median. Other system load can affect individual runs.

### Historical pre-procedural runs — not current SFT performance

The following older fast-path results used the **removed** built-in vocabulary.
Their schemas/content are no longer the default workload, and they predate final
procedural/validation changes. They are historical context only, not post-edit checks
or claims of useful training data. The supported script now uses explicit inputs.

| Rows | Format | Text | Workers | Seconds | Rows/s | Data bytes |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 10,000,000 | CSV | Vocabulary words | 1 | 14.273 | 700,636 | 541,129,131 |
| 10,000,000 | CSV | Vocabulary words | 4 | 5.630 | 1,776,159 | 541,129,131 |
| 10,000,000 | JSONL | Vocabulary words | 4 | 6.034 | 1,657,248 | 961,128,871 |
| 10,000,000 | BSON | Vocabulary words | 4 | 14.275 | 700,519 | 954,431,380 |
| 10,000,000 | PostgreSQL text COPY | Vocabulary words | 4 | 6.535 | 1,530,182 | 541,129,751 |
| **100,000,000** | **CSV** | **Vocabulary words** | **4** | **43.904** | **2,277,712** | **5,511,251,034** |

The SQL historical measurement used escaped text COPY. CSV/JSONL/BSON preceded later
validation/memory hardening. None of this table certifies current procedural performance.

At 100 million CSV rows, parent maximum RSS was 126.1 MiB and the largest child's was 223.8 MiB. **Do not interpret 223.8 MiB as the total memory for all workers.** Worker imports/native runtimes and data buffers add up. Ten times more total rows did not create ten times more resident dataset memory.

### Earlier baseline

The pre-refactor five-column writer measured:

| Rows | Format | Workers | Seconds | Rows/s |
| ---: | --- | ---: | ---: | ---: |
| 200,000 | CSV | 1 | 1.384 | 144,559 |
| 200,000 | JSONL | 1 | 1.756 | 113,884 |
| 200,000 | CSV | 4 | 1.562 | 128,002 |
| 1,000,000 | CSV | 1 | 6.005 | 166,517 |

These old placeholder/vocabulary workloads explain the column-writer refactor only.
Do not compare their millions of rows/s to verified semantic trajectories with replay
audit, or infer LoRA quality from them.

## Workers, batches and shards are different

| Control | What it changes | Tradeoff |
| --- | --- | --- |
| `workers` | Processes generating/encoding/writing separate source shards | More CPU parallelism, more resident memory and disk contention |
| `chunk_size` | Maximum rows in an offline generation batch | Larger batches amortize overhead but allocate more working data |
| Effective `batch_rows` | Memory-guarded batch size for the schema | Long text/nested JSON reduces it; inspect the execution plan |
| `rows_per_file` | Maximum source rows in each independent file partition | More partitions enable workers; too many tiny files increase overhead |
| `ZDG_JOB_WORKERS` | Simultaneous API jobs | Multiplies per-job processes/memory/I/O; not a speed control for one dataset |

Auto chooses a conservative half-logical-CPU recommendation, capped at 8 and at source-shard count; affinity/common cgroup quota constrain CPU capacity. A single-shard table runs on one writer even with `workers=16`. Model tables use one worker. The UI shows effective writers and explains these limitations.

For a 1-billion-row table at 1 million rows/file, there are 1,000 source parts. With three active splits there are up to 3,000 data files—still beneath the 10,000-file guard. Pick shard sizes compatible with consumer/download limits. A billion rows at 1,000 rows/file would be needlessly unmanageable and is rejected by the file-count guard.

Workers are spawned once per table and process multiple parts. Work submission is bounded to twice the worker count. A part produces several batches; progress is available before the entire part finishes.

## Memory model

Rough operational model:

```text
total RSS ≈ parent runtime
          + active workers × (worker runtime + bounded generated columns + encoder buffers)
          + small pending task/summary overhead
```

Total row count primarily affects **disk space and time**, not retention of the full dataset in RAM. That does not make memory constant independent of schema: hundreds of long-text columns, huge constants, nested JSON and model output still allocate more.

Procedural plans keep group/split segments, runtime caches retain at most eight recent
trajectories/surface groups, and audit identities/trajectory indexes live on disk with
an 8 MiB SQLite page cache. Exact audit is not an unbounded Python set or Bloom-filter
certificate. Finite grammar/semantic capacity and per-realization work bounds still
limit possible records; bounded RAM is not unlimited meaningful diversity.

The exporter estimates working bytes/row and caps batches around a 64 MiB soft target, plus the configured maximum. This is a heuristic, **not a hard process memory limit**. It does not reserve memory across simultaneous jobs or account perfectly for every native/temporary allocation. The actual RSS includes imports/NumPy/SciPy/native libraries too.

Custom text up to thousands of characters may multiply memory during Unicode sampling and serialization. A template can expand earlier fields beyond its own literal length. Benchmark representative content, not only a short numeric schema. For tight environments use fewer workers/smaller batches and an OS/container memory limit, accepting that allocation failure will cancel/fail the export.

Ordinary random columns use an absolute batch grid; changed chunk size can change
samples. Procedural semantics depend on absolute family/path/variant/step, not chunk
size. Source boundaries can regenerate overlapping batches before slicing their own
range; avoid extremely tiny shards relative to effective batch size.

## Disk sizing and delivery

Measure encoded bytes per row, then estimate:

```text
data size ≈ measured bytes / sampled rows × requested rows
minimum generation time ≥ data size / sustained writer bandwidth
download time ≥ data size / sustained network bandwidth
```

The observed 100-million CSV vocabulary run averaged about **55.1 bytes/row**. Scaling only that size gives roughly **55.1 GB (51.3 GiB)** for a billion rows. JSONL/BSON are wider because they retain keys/types. Longer messages can increase this by orders of magnitude.

**Files delivery** keeps one set of data shards and small metadata. **ZIP delivery** temporarily keeps original files plus the growing archive; stored ZIP can approach twice the encoded data footprint. Compression adds CPU time; deflate can dominate packaging after generation finishes. Gzip level 1 trades some compression ratio for speed and is not compressed again inside ZIP.

The Web saver caps one buffered file at 256 MiB. This permits a huge total dataset composed of smaller shards, but does not make a huge single ZIP downloadable through the portable browser path. Linux/CLI/direct streaming HTTP avoid whole-file browser buffering. Per-file clicks for thousands of shards are less convenient than consuming retained files directly on the backend filesystem; the project does not implement an automatic distributed transfer manager.

## Billion-row guidance: what is and is not verified

The schema/API allow up to one billion total rows, but **billion-row procedural
generation/audit and useful unique training diversity have not been verified**. The
historical 100-million ordinary CSV measurement is not procedural evidence. Do not
project a short CSV runtime or ID capacity into a billion quality SFT examples. Author
meaningful finite keys/grammar, measure replay/index disk cost, and scale carefully.

Before a very large run:

1. Validate the schema and inspect `--plan` for real workers/parts/batch rows.
2. Preview semantics/nulls/nested values; choose sequence keys where a counting ID is sufficient.
3. Benchmark on the intended filesystem with representative text/column count.
4. Estimate encoded size and reserve margin. Use separate files to avoid duplicate ZIP storage.
5. Scale a pilot from 100,000 → 1 million → 10 million → 100 million if practical; compare throughput/memory, not only one tiny sample.
6. Choose enough source parts for workers, without exceeding the file guard/consumer limits.
7. Avoid model-filled billions of rows. Provider cost/token throughput is a separate bottleneck.
8. Plan database load/network time separately; PostgreSQL import does WAL/index work, and MongoDB BSON insertion is not free.
9. Be aware there is no resume. A cancellation/failure removes owned partial output; retained successful shards are published only after completion.

## UI sample benchmark

“Run sample” calls `POST /api/v1/benchmark/` with a 200,000-row target (request bounds
1,000…1 million). It never enlarges a smaller dataset to hit that number. Scenario
samples proportionally allocate authored family quotas, preserving full paths; only
reduced sample train multiples/split tolerance are relaxed. Quality ranges remain
enforced. It writes temporary files, includes scenario audit and returns phase timings,
quality, actual shard `payload_bytes`, plus legacy `data_bytes` including procedural
provenance/snapshots and `total_bytes`. Samples are removed, not retained jobs.

Small samples may have fewer shards/workers than the requested full dataset, and spawn overhead can dominate. Unique-reference parent/child rounding or extremely many small parts can make a sample contract invalid; the error should be corrected rather than ignoring relational constraints. Running a sample during another large job competes for CPU/disk; it is not a dedicated machine reservation.

The estimator labels its uncertainty and excludes ZIP/download. It must not be treated as a capacity planner for a remote provider or a hard memory/disk limit.

## More threads are not always faster

- On tiny exports, process spawn/native imports dominate; serial mode is often faster.
- On fast numeric CSV, disk throughput can cap additional workers.
- BSON has document encoding/conversion costs that flat CSV avoids.
- Heavy correlation inverse CDFs, UUID/hash construction and long random text can become compute-bound.
- Too many native threads inside too many processes oversubscribe cores. Nix/Docker set Polars/BLAS threads to one; keep that policy when measuring process scaling elsewhere.
- Multiple active jobs multiply these effects; start with one concurrent job and tune measured worker count.

Report benchmark row count, schema/text complexity, encoder, compression, shard/batch sizes, effective workers, filesystem, dependency versions and inclusion/exclusion of packaging/transfer. A single “rows per second” value without that context is not a useful performance claim.
