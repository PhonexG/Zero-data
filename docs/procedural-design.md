# Procedural generation: design and guarantees

The offline engine generates from authored semantics, not from a hidden word bank or a
model. A versioned JSON rule pack contains typed slots, compositional grammar, local
tool contracts and bounded, explicitly authored scenario paths. Natural language and
domain knowledge must be supplied as rules. It cannot infer an arbitrary domain from
a prose prompt or guarantee useful LoRA training without a training experiment.

The earlier `_BANKS`/`text_values` fallback selected built-in vocabulary/labels and
random words; templates/lookups expressed only local column dependencies. Independent
fields could not represent one semantic task, fact availability, a complete action
trajectory or a verified training target. The replacement is an explicit semantic
DSL, not random word assembly relabelled as SFT. Existing `words` remains only
explicit stress-test input. The core contains no replacement phrase/name/domain bank.

Full keys, bounds and runnable examples: [procedural contract](procedural.md).

## Integration

Dataset configuration stays version 2. `rule_packs` maps user-chosen identifiers to
version-1 packs. Ordinary string fields can use `generator: "grammar"` with a pack,
rule and optional bindings to earlier columns. A table with `scenario` instead of
authored fields generates complete training records; its fields and row count are
derived from the scenario plan. Ordinary tables retain their column-oriented path.

The Python package is `src/zero_data/` with `procedural/` submodules; standard Python
tests and fixture authoring are in `tests/`, tools in `scripts/`, and the one Flutter
app in `apps/zero_data/` (`lib/`, standard `test/`, `web/`, `linux/`). The optional
model/document retrieval path is unchanged in purpose and never consulted by this mode.

## Semantics and visibility

Slots define one semantic instance. Derived slots use safe JSON expression nodes;
grammar realizes those values. A path has initial state, request, request facts,
memory and an ordered sequence of guarded assistant steps, observations, reveals
and effects. Paths are finite, always terminate and never execute real tools.

Hidden slots/state are not automatically visible. Request facts must appear in the
actual request. Memory facts are rendered into the actual prompt. Observation facts
must appear in the preceding actual observation. Grounded tool arguments must equal
visible facts or be computed exclusively from their declared semantic dependencies.
Untrusted observations cannot mutate contracts, roles or generation instructions.

Runtime output access tracing applies to thoughts, arguments, final answers and
clarifications, including transitive derived inputs and only active conditional
branches. Hidden state is never output evidence. Visible list-match discriminators
must uniquely select the revealed identity; absence/ambiguity requires another
authored path. Observation/result assertions and state guards fail rather than
silently skipping an assistant step. Paths are finite linear trajectories, not an
unbounded state-graph interpreter or general satisfiability solver.

The renderer is independent of domain semantics. Profiles support messages,
prompt/completion with custom output schema, reversible field/split aliases, or fixed
Qwen ReAct. Structured assistant messages equal current completion content; the
auditor checks that invariant separately from generator replay. ChatML delimiters
inside data are escaped, not removed; this is structural protection, not proof of
downstream model injection immunity. Only explicit local tool snapshots are checked;
no live external MCP/GitHub synchronization is claimed.

## Families, planning and determinism

Paths sharing a `family` form one task family, including contrasts and negative paths.
Each semantic family instance includes every path in that group and every requested
surface variant. No step, contrast or paraphrase is split away. `family_key` names the
semantic input slots; finite producers are enumerated without replacement. The choice
of meaningful keys is the author's responsibility, not something random UUIDs prove.

Finite semantic tuples use a full-range seeded affine bijection, including spaces
larger than 64 bits. A short hash modulo a huge space would leave leading identity
dimensions nearly constant; the deterministic seed is expanded over the entire
range instead. The compact saved plan records algorithm/version, seed, multiplier
and shift, so changed planner semantics appear as snapshot drift.

Planning uses compact group/split segments, not a billion-row in-memory plan. Group
weights use largest-remainder allocation of **families**, or explicit family counts.
Split ratios apply to whole families, stratified by group; row counts can differ when
path lengths differ. Impossible counts, capacities, split tolerance or train multiples
are rejected. Absolute record indices select complete trajectories independently of
workers, batch sizes and shard sizes.

Surface variants walk an active mixed-radix decision space, sharing explicitly bound
choices. Exhausted/duplicate wording fails; numeric suffixes or punctuation are not
invented to meet a quota. Group weights allocate family counts; exact `family_counts`
sets guaranteed group quotas. Position histograms/ranges audit actual coverage, not
probabilistic intentions. Meaningful semantic capacity remains the author's choice.

## Audit and export

Workers compile packs once and generate/write their own bounded shards. Scenario
records use the existing native exporters. JSONL is the independently audited training
format; other formats retain their existing serialization semantics. Provenance is
written by each shard worker. The exporter writes pack snapshots and a compact family
plan, then audits the actual JSONL files before publishing success in strict mode.

Scenario document batches are memory-guarded by text/memory budgets; ordinary arrays
remain untouched. Workers generate, encode and write their own data/provenance; IPC
carries only small progress/ownership/summary messages. Defaults remain workers 0,
rows/file 1 million, maximum chunk 100,000 and separate files. Strict actual-file
publication requires JSONL; other formats require explicit `quality.strict=false`
and report `not_checked` rather than claiming an independent training audit.

Audit reopens files and reconstructs plans from their snapshots, validates renderer,
schemas, grounding, states and complete trajectories, and compares deterministic replay.
Exact duplicate/leakage indexes live in temporary disk-backed SQLite with bounded page
cache, not unbounded Python sets or a Bloom-filter claim. Reports distinguish failed,
passed, approximate and not_checked. Human linguistic/semantic review and downstream
model evaluation remain separate checks.

SQLite stores original identity/prompt values alongside hashes, handling collisions
exactly with bounded page cache. The report records the final temporary index size
(`audit_index_bytes`), not a claimed peak of all disk allocations. Serial replay/index
cost can dominate an export; generation/write/audit/end-to-end timings and the live
job audit phase expose it. Cancellation checks audit records and rolls back only
owned invocation files; snapshots/provenance and optional ZIP retain their costs.

Token counting uses an explicitly configured local tokenizer only, never a model or
network. Without it, character/word estimates are approximate and token limits are
not_checked. A pack can require exact token verification, in which case missing local
tokenizer support prevents a successful strict export.

Manual review remains scoped to reviewed scenarios, not an automatic linguistic
certificate. Hidden audit state/provenance should not be fed into model input. Exact
deduplication is not semantic-equivalence proof, and a small coherent authored pack
does not imply unlimited meaningful variety or useful LoRA quality without evaluation.
