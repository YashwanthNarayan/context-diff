# Context Diff

**See what changed in an AI context pack before you share it.**

Two packs can look different because JSON was reformatted, or look almost identical even though a decision lost its source. Context Diff compares two local Tracecarry exports by field. It separates approved facts from unverified excerpts, points out scope and provenance changes, and tells you whether the original question changed without printing the question.

## Try it

Python 3.10+, standard library only. Download or clone this repository, open a terminal in the repository directory, and run:

```sh
python3 context_diff.py fixtures/before.txt fixtures/after.txt
```

The fictional example reports one role value and provenance change, an effective-date change, a removed excerpt, and a newly missing slot. You should see:

```text
Material change detected.
Original question unchanged; text hidden.
Approved fact changed: "owner" (effective: "2026-11-02T00:00:00Z" -> "2026-12-02T00:00:00Z")
Approved fact changed: "role" (source: "fake-catalog-0" -> "fake-audit-02", effective: "2026-11-03T00:00:00Z" -> "2026-12-07T00:00:00Z", value (changed, hidden))
```

The first command exits 1 because there are material changes. A second test isolates serialization churn:

```sh
python3 context_diff.py fixtures/before.txt fixtures/reformat.txt
# No material change detected; text bytes differ (serialization or order).
```

For your own comparison, save each complete Tracecarry preview as a UTF-8 text file, keeping its first line and original-question marker. Use LF line endings for the pack envelope. Then:

```sh
python3 context_diff.py before.txt after.txt --json
```

| Switch | Behavior |
|---|---|
| Default | Keys, provenance IDs, dates, and change types only. Fact values, excerpt bodies, the preamble and question text are not echoed from their fields. |
| `--show-values` | Show before/after approved fact values and unverified excerpt contents. This can expose sensitive content; only use with trusted terminal or output destinations. |
| `--strict-order` | Treat a changed relative order of shared unverified excerpts as a material change, rather than warning about it. |
| `--json` | Emit a structured report; a hidden changed value is represented as `null`, not an actual null in a pack. |

Exit codes: **0** no material change, **1** material change, **2** invalid input. These let reviewers gate or annotate CI without printing a full pack. If using private packs, don't store the report itself in public CI logs: labels and provenance are visible even with default redaction.

## What counts as material?

- A different project, exact original question, or exact instruction preamble.
- Added or missing approved facts, or changed value, provenance ID, or effective-date string of a surviving fact.
- Added, removed, or edited unverified excerpts, keyed by source ID.
- Different missing/conflicting slots or the count omitted by budget.

Object field order, JSON whitespace, JSON string escape spelling, and ordering of set-like gap fields are structural rather than material. Shared excerpt reordering is reported separately; use strict order if prompt sequence matters. Assuming model responses are equivalent would go beyond this tool. Even whitespace or JSON ordering can affect a model's behavior. Timestamp strings are compared exactly rather than treating differently formatted instants as interchangeable.

## Privacy and trust

The CLI reads the two named regular files locally. It uploads nothing, makes no network calls, and never interprets pack content as instructions or code. Inputs over 1 MiB, unknown schema fields, duplicate keys/source IDs and malformed types are rejected rather than silently ignored. Control characters are escaped in terminal output. No automatic writes are made; redirects and benchmark output are explicit. The tool does not determine whether either pack is authentic, whether a source is true, whether content is safe to publish, or which version you should send.

The question and instruction preamble are never emitted from those fields, even with `--show-values`. However, data independently recorded as a fact/excerpt, key, ID, or project could contain the same text. Escaping does not make private labels safe to share. Keep actual packs and reports outside the repo.

## Verify and reproduce

```sh
python3 -m unittest -v
python3 benchmark.py --output docs/results.json
```

On the bundled deterministic suite of **336 synthetic pack pairs**, the default comparator reported no false alerts across 96 structurally equivalent pairs and missed none of the 240 labeled material changes. Exact-text comparison raised 80 alerts on equivalent pairs and also missed none of the material changes. The suite defines equivalence under this tool's contract; it does not establish equal AI answers, source validity, or real-world alert rates.

See the [evaluation method and interpretation](docs/EVALUATION.md) and the [machine-readable results](docs/results.json).

## License

[MIT](LICENSE).
