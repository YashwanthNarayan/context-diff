# Can a structural diff avoid alert fatigue without missing evidence changes?

This is a deterministic software check, not a model evaluation, user study, prevalence estimate, or claim that schema-aware comparison is new.

## Design

`benchmark.py` starts from a fictional pack, applies one predefined intervention, and compares the two resulting files. Twenty-one interventions each have 16 deterministic synthetic identity/value variants, for **336 pairs**. Each intervention carries its expected label in advance; the classification does not use either detector's output. The six nonmaterial classes are identical input, formatting, field order, UTF-8 vs JSON escapes, gap-slot order, and relative excerpt order. The last is within the tool's expressly order-insensitive default contract; it remains visible as a warning.

The 15 material classes change a fact, fact metadata, unverified excerpt, scope, gaps, omission counts, question, or instruction preamble. Both detectors see exactly the same pairs. The comparator baseline is a naïve exact-text diff: any unequal input bytes trigger an alert, regardless of why. The strict-order variant uses the same labelled dataset, so its alerts on the excerpt-order class appear as false alerts under the default oracle, not bugs in strict mode.

## Observed on the bundled suite

| Detector | False alerts / 96 equivalent pairs | Missed changes / 240 material pairs |
|---|---:|---:|
| Naïve exact text | 80 (83.33%) | 0 (0%) |
| Context Diff, default | 0 (0%) | 0 (0%) |
| Context Diff, strict excerpt order | 16 (16.67%) | 0 (0%) |

The default structural comparator suppresses alerts for the controlled serialization changes while seeing provenance-only and effective-date-only changes. The byte comparator is still the correct gate if exact prompt bytes are the requirement; Context Diff provides `bytes_changed` so CI policy can use it explicitly.

## Limitations

- This is a mutation suite aligned to a declared contract, not randomly sampled usage. The 16 variants per intervention are not independent real-world observations; no significance claim follows.
- The suite has no model calls and doesn't establish equal model output, protection from prompt injection, provenance validity, real-world review time, or support for future schemas.
- Presence of known field changes and rejection of malformed input are deterministic. Relative excerpt order can matter, even where the default comparator considers it nonmaterial.
- The scope is two complete Tracecarry packs. This is not a general JSON diff, archive reader, semantically aware text diff, model-answer benchmark, or skip-safe validator for unfamiliar versions.

## Reproduce

From the repo root, run `python3 benchmark.py --output docs/results.json`. Seed: **20261209**. The default is 16 variants per class. `--variants N` supports 1–256. `docs/results.json` contains class-level counts for all three configurations.
