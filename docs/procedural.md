# Authored procedural text and training scenarios

**Version:** dataset schema `2`, rule pack `1`. JSON is the canonical extension format.
The core does not contain language dictionaries, domain presets or ready-made answers.
It compiles your semantic rules and renders deterministic examples offline on CPU.
There is no LLM, inference, embeddings, model download, network lookup, arbitrary code
execution or real tool action in this mode.

**Read alongside:** [design/guarantees](procedural-design.md), [application guide](guide.md),
[performance](performance.md), [module reference](architecture.md).

## 1. Author, import, preview, generate, audit

1. Supply a local contract/profile and typed semantic inputs. Write down the intended
   action/result and which facts are actually visible.
2. Compose grammar from those values; do not generate request and answer independently.
3. Author finite paths, observations, guards/effects and negative contrasts.
4. Select meaningful family keys and feasible group/split counts.
5. Validate the pack/config, inspect full trajectories and the execution plan.
6. Generate JSONL; mandatory strict checks run on the actual files before success.
7. Audit saved files independently and review language/semantics manually. Token and
   downstream training checks are separate.

Flutter's **Text & training scenarios** panel imports/exports a pack JSON. Guided
Contract / Slots / Grammar / Paths / Quality controls and Expert JSON edit the same
document and retain advanced keys. An empty scaffold supplies no domain knowledge.
**Use for training records** creates a scenario table and selects JSONL. Existing
scenario quotas are not reset by selecting it again. Full-schema import accepts a
dataset configuration containing `rule_packs` and tables.

Save this intentionally small authored example as `schema.json`:

```json
{
  "version": 2,
  "project_name": "authored_arithmetic",
  "format": "jsonl",
  "seed": 42,
  "workers": 0,
  "rows_per_file": 1000000,
  "chunk_size": 100000,
  "rule_packs": {
    "arithmetic": {
      "version": 1,
      "name": "authored_arithmetic",
      "slots": {
        "stock": {"type": "integer", "integer": {"min": 100, "max": 2000}},
        "sold": {"type": "integer", "integer": {"min": 1, "max": 99}},
        "remaining": {
          "type": "integer",
          "derive": {"op": "sub", "values": [{"slot": "stock"}, {"slot": "sold"}]}
        }
      },
      "constraints": [{"op": "lt", "values": [{"slot": "sold"}, {"slot": "stock"}]}],
      "rules": {
        "request": {
          "concat": [
            {"choose": ["Початкова кількість: ", "Запас: "]},
            {"slot": "stock"}, ". Продано: ", {"slot": "sold"},
            ". Обчисли залишок."
          ]
        },
        "answer": {"concat": ["Залишок: ", {"slot": "remaining"}, "."]}
      },
      "paths": [{
        "id": "subtract",
        "family": "stock_change",
        "family_key": ["stock", "sold"],
        "bucket": "arithmetic",
        "request": {"ref": "request"},
        "request_facts": {"stock": {"slot": "stock"}, "sold": {"slot": "sold"}},
        "steps": [{"id": "answer", "target": {"final_answer": {"ref": "answer"}}}]
      }],
      "profile": {"kind": "messages", "system": "Виконуй лише описане обчислення."},
      "quality": {"strict": true},
      "provenance": {"source": "Small authored documentation example"}
    }
  },
  "splits": {"train": 0.8, "validation": 0.1, "test": 0.1},
  "tables": [{"name": "training", "scenario": {"pack": "arithmetic", "families": 100}}]
}
```

```sh
nix develop .#backend --command python -m zero_data schema.json --validate
nix develop .#backend --command python -m zero_data schema.json --plan
nix develop .#backend --command python -m zero_data schema.json --preview 100
nix develop .#backend --command python -m zero_data schema.json -o output
nix develop .#backend --command python scripts/audit.py output
# Compare saved files with a separately supplied config:
nix develop .#backend --command python -m zero_data schema.json --audit output
```

Output must be new/empty. No overwrite/resume mode exists. The two larger authored
test contracts are transparent fixtures, not production presets:

```sh
nix develop .#backend --command python tests/fixtures/procedural.py --domain inventory --families 100000 --output /tmp/opencode/my-inventory.schema.json
nix develop .#backend --command python tests/fixtures/procedural.py --domain messenger --pilot --output /tmp/opencode/my-messenger.schema.json
nix develop .#backend --command python tests/fixtures/procedural.py --domain messenger --pilot --pack-only --output /tmp/opencode/my-messenger.pack.json
```

The messenger schemas are artificial `send_message`/`search_contact` contracts. They
do not attest to any external application's live MCP parameters. Import your own
explicit local snapshot for a real integration.

## 2. Dataset integration and exact keys

`rule_packs` maps up to 16 ASCII identifiers to pack objects. Each pack is bounded
to 1.5 MB; HTTP request size has its own 2.2 MB bound. Unknown settings are rejected
with paths such as `rule_packs.example.paths[0].steps[1].target.args`.

### Grammar string field

```json
{
  "name": "description",
  "type": "string",
  "generator": "grammar",
  "params": {"pack": "arithmetic", "rule": "answer", "bindings": {"stock": "stock"}}
}
```

Bindings map input slots to earlier offline fields, not expressions or model fields.
Nonderived unbound slots use their pack producers. Bound types and semantic constraints
are checked at realization. A grammar-only pack can omit paths. Grammar fields do not
turn an ordinary table into an independently audited SFT dataset. Unrelated ordinary
columns retain the existing column-oriented fast path.

### Scenario table

```json
{
  "name": "training",
  "scenario": {
    "pack": "arithmetic",
    "families": 100,
    "variants": 1,
    "family_counts": {"stock_change": 100},
    "split_tolerance": 0.05,
    "train_multiple": 1
  }
}
```

| Key | Default | Meaning / bounds |
| --- | --- | --- |
| `pack` | required | A validated key in dataset `rule_packs` |
| `families` | 100 | Total semantic family instances, 1…1 billion; derived records still obey total row/file limits |
| `variants` | 1 | Surface variants per path/family, 1…1000; active grammar capacity must suffice |
| `family_counts` | absent | Exact nonnegative count for every family group; sum equals `families` |
| `split_tolerance` | 0.05 | Allowed absolute difference between planned row fractions and requested splits, 0…1 |
| `train_multiple` | 1 | Required train-row multiple, 1…10000; no truncation to satisfy it |

Omit `fields` and `rows_count` when authoring a scenario table. Normalization derives
them from complete paths; manually overriding them is rejected. There are no per-record
null/outlier transforms, correlations or model fields in a scenario table. All table
formats remain available, but strict scenario actual-file audit requires JSONL.

## 3. Rule-pack object

| Key | Default / bound | Responsibility |
| --- | --- | --- |
| `version` | 1 | Only pack version 1 |
| `name` | required | ASCII identifier; letters/underscore followed by letters/digits/underscore, ≤64 characters |
| `description` | optional, ≤8000 characters | Author explanation |
| `slots` | `{}`, ≤128 entries | Typed semantic inputs/derived values |
| `constraints` | `[]`, ≤64 predicates | Semantic compatibility; each must evaluate to `true` |
| `rules` | `{}`, ≤256 entries | Named compiled expressions/grammar |
| `paths` | `[]`, ≤128 paths | Complete finite scenarios; at least one for a scenario table |
| `tools` | `{}`, ≤64 entries | Local input/observation JSON Schema snapshots |
| `profile` | normalized defaults | Independent output renderer |
| `quality` | normalized defaults | Mandatory checks, budgets and coverage |
| `provenance` | `{}`, ≤32 entries | Bounded JSON with authored source/revision/hash/licensing notes; not an executable instruction |

### Slots and entities

Each slot has `type` and exactly one producer. Slot types are `string`, `integer`,
`number`, `boolean`, `object`, `array`, `null` (different from table storage types).

| Producer | Example / semantics |
| --- | --- |
| `value` | `{"type":"string","value":"kg"}`; constant, never a family key |
| `choices` | `{"type":"string","choices":["small","large"],"weights":[1,2]}`; 1…1000 explicit distinct typed values; weights optional, nonnegative finite, positive total |
| `integer` | `{"type":"integer","integer":{"min":1,"max":500}}`; inclusive signed-62-bit validation bounds |
| `identifier` | `{"type":"string","identifier":{"prefix":"@","alphabet":"abcdef0123456789","length":9,"suffix":""}}` |
| `derive` | `{"type":"integer","derive":{"op":"sub","values":[{"slot":"stock"},{"slot":"sold"}]}}`; safe dependencies, acyclic |

`description` is allowed on a slot. Identifier defaults: lowercase ASCII plus digits,
length 8, empty prefix/suffix. Alphabet: 2…128 distinct non-whitespace/non-control
characters; length: 1…32; prefix/suffix: ≤128 characters. Synthetic identifiers are not
security tokens or evidence of meaningful payload diversity.

Object slots represent entities with attributes, IDs, references and authored forms:

```json
{
  "type": "object",
  "choices": [{
    "label": "Марія",
    "vocative": "Маріє",
    "id": "contact-7f3a",
    "role": "supplier"
  }]
}
```

This is explicitly supplied example data, not a built-in name list. Access fields with
`get`; use `form` only for a supplied grammatical key. No universal inflection is
performed. Missing forms fail; choose a neutral construction if a form is unavailable.
For simple numeric noun agreement, an author can compose `mod`, comparisons and `if`;
the inventory fixture demonstrates a rule for one Ukrainian noun, not a morphology engine.

Derived slots are computed in dependency order. Conditions do not trigger hidden retry
loops: incompatible values fail and authors must narrow producers/keys. Constant-false
or value-dependent constraints are checked during realization/previews; general
satisfiability is not solved or falsely certified at pack validation.

## 4. Expression and grammar language

Primitive strings/booleans/numbers/null are literal values. Objects and arrays must use
explicit nodes (`literal`, `object`, `array`) so data cannot be confused with code.
No `eval`, Python, shell, imports, filesystem operation or executable plugin node exists.

| JSON node | Meaning |
| --- | --- |
| `{"literal": value}` | Bounded JSON literal, including nested data |
| `{"slot":"name"}` | Semantic input/derived value; not automatically visible |
| `{"fact":"name"}` | Fact visible at this exact step |
| `{"state":"name"}` | Hidden initialized simulation state; guards/effects only, never output evidence |
| `{"meta":"target"}` | Controlled metadata; context-dependent, see below |
| `{"ref":"rule"}` | Compiled named expression; recursive/cyclic references rejected |
| `{"concat":[node,...]}` | Concatenate primitive values as text; objects/null require explicit `get`/`json` |
| `{"choose":[node,...],"weights":[1,2],"bind":"wording"}` | 1…128 weighted alternatives; optional weights/binding |
| `{"optional":node,"probability":0.5}` | Include text or empty string with bounded probability |
| `{"if":predicate,"then":node,"else":node}` | Boolean condition; only the selected branch is evaluated |
| `{"object":{"key":node,...}}` | Ordered JSON object, ≤128 named children |
| `{"array":[node,...]}` | JSON array, ≤128 nodes |
| `{"get":node,"path":["attribute",0]}` | 1…16 explicit attributes/nonnegative indexes; missing/incompatible access fails |
| `{"form":{"slot":"person","case":"vocative"}}` | Access an explicitly authored slot-object form |
| `{"transform":"nfc","value":node}` | `lower`, `upper`, `title`, `strip`, `casefold`, `nfc`, `json`; all except `json` require text |
| `{"rotate":array_node,"offset":integer_node}` | Bounded cyclic list rotation; offset normalized by length |
| `{"shuffle":array_node}` | Deterministic seeded list shuffle, ≤128 values; not a quota |
| `{"op":"sub","values":[node,node]}` | Safe arithmetic/comparison/boolean/length operation |

Operators: `add`, `sub`, `mul`, `div`, `floor_div`, `mod`; `eq`, `ne`, `lt`, `le`,
`gt`, `ge`, `in`; `and`, `or`, `not`, `length`. Binary operators take two values;
`not`/`length` take one; `and`/`or` take 1…32 booleans. Arithmetic rejects nonnumeric
values, division by zero, nonfinite results and signed-64-bit overflow. Booleans are
not numbers; JSON equality distinguishes `true` from `1`, while `1` equals `1.0`.

```json
{"concat":[
  {"choose":["Передай ","Напиши "],"weights":[2,1],"bind":"verb"},
  {"slot":"recipient"}, ": «", {"fact":"payload"}, "»."
]}
```

A shared `bind` reuses the same alternative index within a realization and must have
identical alternatives/weights wherever reused. This supports dependent wording
choices without random request/answer disagreement. Semantic choices should be slots;
surface choices belong in grammar. Unicode is preserved; NFC is opt-in as a transform.

Controlled metadata names are `index`, `variant`, `family_id`, `scenario_id`, `tools`,
`target`, `observation`. Initial/request expressions may use the first five; observation
expressions also have `target`; effects/reveals/assertions can inspect the current
`target`/`observation`. `profile.system` is static text/rules plus `meta.tools` only.
Custom completion uses visible facts or `meta.target`, not hidden state/slots.
Target arguments/thoughts/final answers/clarifications cannot manufacture answers from
metadata/index; runtime access tracing checks only the branches actually evaluated.

Bounds: expression depth ≤32, compilation ≤20,000 nodes per compiler, literal text
≤32,000 characters, rendered concatenation ≤100,000 characters, realization work
≤100,000 node evaluations. Reference graphs must be acyclic. All repetitions are
finite authored arrays/paths, not unbounded grammar recursion.

## 5. Paths, visibility, actions and transitions

Path keys are `id`, `family`, `family_key`, `bucket`, `variant_type`, `weight`, `request`,
`request_facts`, `memory`, `initial`, `steps`. `id`/`family`/`bucket` are identifiers;
`variant_type` defaults to `compositional`, weight to 1. Related paths have the same
family keys/weight; each path ID is unique. Maps default to `{}`.

| Field | Meaning |
| --- | --- |
| `request` | Nonempty user text from the semantic plan |
| `request_facts` | Named expressions whose actual values must occur in that rendered request |
| `memory` | Named facts rendered into the actual system memory block |
| `initial` | Named hidden simulation state, initialized before guards/effects |
| `steps` | 1…32 complete assistant steps; only the last is terminal |

Step keys: `id`, `when`, `target`, `thought`, `observation`, `reveal`, `effects`,
`terminal`, `selection`, `assertions`. Step IDs are unique in a path. `when` defaults
to true and must evaluate true at that position; it is an invariant/guard, **not a
silently skipped optional step**. Author another bounded path for another branch.
`thought` defaults empty and is at most 512 characters. State effects preserve the
exact initialized type.

Exactly one target branch is allowed:

```json
{"tool":"send_message","args":{"object":{"recipient":{"fact":"recipient"},"text":{"fact":"payload"},"dry_run":true}}}
```

```json
{"final_answer":"Повідомлення підготовлено в тестовому режимі."}
```

```json
{"clarification":"Який саме текст передати?"}
```

Every nonterminal step is a tool action with an authored observation. Every terminal
step is a final answer or clarification, without a fabricated following observation.
Tools are simulation contracts: nothing is actually sent, deleted or queried.

`reveal` adds a visible fact only if the value occurs in the preceding actual
observation. `effects` change initialized hidden state after that result. Up to 32
`assertions` per step validate result/state predicates after effects/reveals.
Request/memory facts sharing a name must agree. Substring matching has word/identifier
boundaries, so `12` is not evidence for `120`, nor `@user1` for `@user123`.

All output expressions are access-traced. A slot read is allowed only when its value
is visible or its derived semantic inputs are exclusively visible. Hidden state never
becomes evidence merely because it stores the answer. Every named `grounded_args`
value must have visible evidence or visible computation; literal schema flags such
as `dry_run=true` need not be user facts. Arbitrary natural-language literals cannot
be fully semantically proved: authors remain responsible for not asserting an unseen
success or identity in prose.

### Search selection and distractors

```json
"selection": {
  "items": ["items"],
  "identity": ["recipient"],
  "fact": "recipient",
  "match": {"order": {"fact":"order"}}
}
```

This belongs on a search step with a matching `reveal.recipient`. `items`/`identity`
are 1…16 named attribute paths. `match` has at least one visible discriminator, not a
hidden slot. Exactly one observation item must match all criteria and its identity
must equal the revealed value. Ambiguous or absent matches fail; author separate
clarification/not-found paths without revealing an invented recipient. Provenance
records actual selected position/list length. An integer family slot plus rotation
can enumerate positions; `shuffle` alone does not guarantee balanced coverage.

Runtime errors (`timeout`, `offline`, `in_flight`, `backoff`, `not_found`) are ordinary
authored schema/path semantics, not hardcoded domain branches. For `in_flight`, author
one action/result then final acknowledgement, not a duplicate action. Assertions can
enforce status/empty-results/state invariants. Replays certify those authored paths,
not a live service's runtime behaviour.

## 6. Local tool contracts and drift

Each `tools.<name>` permits `input` (required), `observation` (optional schema),
`description` (≤8000 characters) and `grounded_args` (default `[]`, input property names).
Input/result values are validated against these snapshots. Every action has an actual
observation even if no observation schema is supplied; supply one for structural guarantees.

Supported JSON Schema keywords:

```text
type, properties, required, additionalProperties, items, enum, const,
minimum, maximum, minLength, maxLength, minItems, maxItems,
minProperties, maxProperties, anyOf, oneOf, allOf, title, description
```

Boolean schemas and type unions are supported. Schema depth ≤24, properties ≤128,
combinator children 1…32, size bounds 0…1 million. Unsupported keywords (including
`$ref`, `$schema`, `format`, `pattern`, external references) are rejected, never
silently resolved/weakened. Convert only a known equivalent subset and keep its
provenance, or extend the validator/tests explicitly for a new supported feature.

`profile.tools_text` can preserve the exact local JSON array used after `Available
tools:`. Descriptor names and `input_schema`/`inputSchema`/`parameters` must agree with
`tools.*.input`; disagreement is drift and fails. Record supplied revision/hash/source
in pack `provenance`. Export captures normalized pack SHA-256 and compares snapshots
during audit. This is local snapshot verification, **not live MCP/GitHub synchronization**.
No external repository path or URL is inferred from `DATASET_GENERATION_PROMPT.md`.

## 7. Independent output profiles

Profile keys: `kind`, `system`, `assistant_prefix`, `completion_suffix`, `completion`,
`output_schema`, `field_names`, `split_names`, `tools_text`.

| Kind | Output behaviour |
| --- | --- |
| `messages` (default) | Structured system/user/history/assistant messages; prompt is JSON of preceding messages; completion is natural terminal text or tool JSON |
| `prompt_completion` | Same canonical messages, JSON-framed prompt plus custom `assistant_prefix`; customizable completion/suffix |
| `qwen-react` | Fixed ChatML frames and five-key ordered JSON completion, thinking-off assistant prefix |

All profiles also produce prompt/completion/text fields. A custom non-Qwen `completion`
expression can map `meta.target`/visible facts to another output shape; a nonstring
value is JSON-serialized. `output_schema` validates that value (or the default target/
terminal string; Qwen validates the five-key object). No domain is baked into the renderer.

Qwen prompt ends exactly with:

```text
<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n
```

Completion is one JSON object with keys in order `thought`, `tool`, `args`,
`final_answer`, `clarification`, followed by `<|im_end|>\n`. Exactly one outcome is
active; inactive fields are null. Qwen's prefix/suffix are fixed; custom profile
prefix/suffix keys do not override them. Author the required system prompt and
`Available tools` text using `meta.tools` or an exact supplied `tools_text` snapshot.

History contains prior assistant targets and `Execution observation: ` tool frames.
Literal `<|` in user/system data or observations is escaped as `\u003c|` in ChatML
text, preventing data from closing a role frame. Injections remain intact as data in
structured observations/messages; they cannot select a different tool/contract, mutate
roles or execute engine instructions. This protects serialization/engine structure,
not a universal proof that any downstream model resists injection.

Every canonical record has these keys in order:

```text
id, scenario_id, family_id, bucket, variant_type, outcome, prompt, completion,
text, assistant_prefix_end_char, target, split, request, facts, history,
provenance, messages
```

`text = prompt + completion`; prefix boundary is Python Unicode character count,
not UTF-8 bytes/tokens. `messages` ends with the current assistant **completion content
without its ChatML suffix**, never a repeated user/tool message. Provenance includes
pack hash, family/path/variant/step, semantic keys, actual fact origins, memory,
grounding and before/after state. **Do not feed hidden audit provenance to a model**:
train on the intended `text` or messages, not every metadata field indiscriminately.

`field_names` may rename only `prompt`, `completion`, `messages` to distinct identifiers.
`split_names` maps logical `train`, `validation`, `test` to distinct identifiers in
records/filenames; `{"validation":"val"}` retains internal validation semantics.

## 8. Families, quotas, diversity and deterministic capacity

Paths sharing a `family` form one task group, including meaningful contrasts/negative
outcomes. A family instance uses a tuple of `family_key` values, not a per-row UUID.
Keys name distinct finite nonconstant input slots without weights; they exclude
derived/constants. Capacity is the product of each key producer's distinct values.
The planner enumerates that finite space without replacement via a full-range seeded
affine bijection, including spaces larger than 64 bits. The compact plan records its
algorithm/version, seed, multiplier and shift; changed semantics become snapshot drift.
Requested families above capacity fail before writing. IDs alone are not semantic
diversity; authors must choose meaningful quantities/roles/conditions/payload inputs.

```text
rows per family = variants × sum(assistant steps in every path in that group)
total rows = sum(group family count × rows per family)
```

Weights allocate **families** with largest remainder, not randomly sampled row counts.
`family_counts` gives exact group quotas. Split ratios allocate whole families per
group before generation; unequal path lengths and rounding can change row ratios.
`split_tolerance` and `train_multiple` reject incompatibilities; no family is copied
across splits, no trajectory truncated. Physical source shards may divide a trajectory,
but all steps remain in the final dataset and same logical split.

Surface variants enumerate active choices/optional parts with a mixed-radix traversal;
weights bias the starting alternative across families, not guaranteed variant quotas.
Consumed `bind` choices share decisions. Exceeding active compositional capacity or
producing duplicate variants fails instead of inventing punctuation/counter suffixes.
Grammar-only string fields remain seeded sampling, not uniqueness certification.

Seed/pack identity/family/path/variant/absolute record position determine procedural
records. Workers compile once and write their own shards. Chunk/worker/shard changes
do not alter logical records; dependency changes may. Plans are compact group/split
segments, not a billion-entry in-memory list.

## 9. Quality settings and actual-file audit

| Quality key | Default / bounds |
| --- | --- |
| `strict` | true; audit failure blocks success and removes only owned partial files |
| `unique_payloads` | false; when true, exact repeated named payload values fail |
| `payload_args` | `[]`; action argument names to count/audit; required for `unique_payloads=true` |
| `identity_args` | `[]`; grounded identity argument names for nonliteral metrics; empty uses all grounding |
| `max_chars` | 32000, 1…100000; full `text`, no truncation |
| `memory_max_chars` | 2000, 1…32000; exact JSON memory character limit |
| `context_tokens` | 4096, 1…1 million; full text with explicit local tokenizer only |
| `memory_tokens` | 64, 1…100000; serialized memory with explicit local tokenizer only |
| `require_tokenizer` | false; true makes unavailable exact token check a mandatory failure |
| `ranges` | `{}`; `empty_memory`/`nonliteral` → `[minimum,maximum]` fractions in [0,1] |
| `list_positions` | `report` or `all`; `all` requires selections and coverage of every recorded list-length position |
| `max_errors` | 50, 1…1000; report detail cap, not a cap on failures counted |

`empty_memory_fraction` uses all records (including later trajectory steps).
`nonliteral_fraction` uses tool rows with grounded configured identity arguments, not
all rows or search-query arguments indiscriminately. A nonliteral identity is absent
literally from the request but grounded by memory/prior observation. Ranges are checked
**per table**. Coverage histograms count actual selected positions. `all` guarantees
presence at every position, not equal counts; author exact balancing through semantic
keys/quotas if required.

The JSONL auditor reopens actual shards (gzip supported), reconstructs the generator
from saved schema/pack/plan snapshots and compares deterministic semantic replay.
It also checks message/completion/target agreement independently of replay, output
keys/order/branches, filename splits and complete absolute-index/trajectory ranges.
Duplicate JSON keys and missing/tampered snapshots are errors.

Exact disk-backed SQLite indexes store **digest plus original value** for family IDs,
row IDs, scenario IDs, normalized requests (NFC/casefold/whitespace), full prompts and
prompt/completion pairs. Different hash-collision values never merge. Same-family
steps legitimately repeat family/scenario IDs; row IDs/pairs remain unique. Payload
uniqueness checks exact declared values and cross-split leakage. This is **not** proof
of semantic-equivalence absence or meaningful uniqueness from ID suffixes alone.

Audit memory uses a bounded 8 MiB SQLite page cache and small trajectory/runtime
caches; disk indexes hold the full prompts/identities. Temporary scratch defaults to
the export directory's parent; set `ZDG_AUDIT_TMP_DIR` for another suitable local disk.
Reserve space for data, worker provenance, snapshots and temporary indexes. Audit is
currently serial; additional shard workers speed writing, not replay/SQLite indexing.
`metrics.audit_index_bytes` reports the final SQLite file size before removal, not a
peak of all filesystem allocations or a guaranteed disk budget for another schema.

Strict actual-file audit requires `format=jsonl`. Other scenario formats require
`quality.strict=false`, retain standard nested-field serialization and report
`not_checked`. For JSONL nonstrict audit failures are retained as `failed`, never a
fabricated pass. Export writes `schema.json`, `rule-packs.json`, `family-split.json`,
per-part `*.provenance*.jsonl`, `quality-report.json`, `manifest.json` and data shards.
Jobs retain quality/timing metadata even after optional ZIP removes intermediates.

Statuses mean:

- `passed`: implemented check ran and passed within its documented scope.
- `failed`: detected violation; mandatory strict failures block publication.
- `not_checked`: missing tokenizer, non-JSONL actual-file audit, manual linguistic
  review or downstream training not performed by this script.
- `approximate`: non-token budget estimates; exact character counts are not tokens.

Top-level `passed` means mandatory implemented checks passed, **not** every possible
quality check. Automatic reports deliberately cannot certify natural-language or LoRA
quality. Record a separate manual review with pack/data hash and reviewed scenarios;
do not silently rewrite automated `linguistic_review` into a universal pass.

### Exact local token counting

Supply the tokenizer JSON for the actual target model, already present locally, and
the optional `tokenizer` Python dependency in a project-local environment. Set
`ZDG_TOKENIZER_FILE` to that bounded regular nonsymlinked file (≤100 MiB). The auditor
uses `tokenizers.Tokenizer.from_file`; it does not download a model/tokenizer or access
the network. Without it budgets are `not_checked`, even if characters look small.
Token counting certifies only that explicit tokenizer's behaviour, not a different
model/chat preprocessing pipeline.

### Review checklist

Review representative **complete** paths in every bucket and split, not only head rows:
request/payload agreement, Ukrainian forms/neutral syntax, identity visibility before
actions, empty-memory searches, ambiguous/not-found nonhallucination, runtime success
claims, injection preservation/escaping and closure. Inspect quotas/diversity metrics.
After any renderer/grammar fix regenerate data and rerun both audit and review. Only
an actual downstream training/evaluation experiment can establish LoRA utility.
