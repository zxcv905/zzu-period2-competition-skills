# Q8 audience, timing and Q&A specification

All scientific selection, audience adaptation and calibration are case-Agent decisions made after reading the real material. The engine validates and renders the explicit plan; it does not invent a narrative.

## Required constraints

```json
"constraints": {
  "audience": "methods reviewers",
  "talk_seconds": 180,
  "slide_count": 4,
  "slide_count_scope": "total",
  "min_font_pt": 16,
  "timing_tolerance_seconds": 0
}
```

Audience, duration and count are independently parsed from explicit task statements and compared with the spec. Conflicts fail. `slide_count_scope: total` counts backup pages; `main` excludes roles `backup`, `qa_backup`, `appendix` (and documented Chinese equivalents). Do not infer ambiguous counts from unrelated numbers in task text.

Every non-backup page needs a positive numeric `duration_seconds`. Backup pages must have zero duration and are excluded from the talk sum. The sum must equal `talk_seconds` exactly by default. A nonzero `timing_tolerance_seconds` is honored only when explicit task text states that tolerance and agrees with the spec; a self-authored spec cannot loosen a fixed task duration, and no implicit percentage tolerance is applied.

Each page additionally needs `role`, unique `claim`, native `slots.title/body`, exact page/quote evidence with a positive integer source page when a page is supplied, non-repetitive `notes`, `transition`, and `evidence_strength`. Q8 page IDs must be unique, positive and match authored output order so citations and Q&A cannot drift. Supported labels are `strong`, `moderate`, `weak`, `speculative` and `强/中/弱/推测`. Weak/speculative claims may not say they prove, cause, guarantee or definitively establish something. This lexical guard is not a scientific assessment; residual calibration uncertainty belongs in the deliverable.

## Q&A shape

```json
"qa": [{
  "question": "A source-grounded likely question",
  "answer_points": ["Bounded answer wording tied to the citation"],
  "supporting_slide": 3,
  "backup_slide": 4,
  "evidence": [{"source": "source.pdf", "page": 2, "section": "Audit", "quote": "Exact source sentence"}]
}]
```

At least one backup page and eight anticipated Q&A items are required by the official Q8 instructions. Supporting pages must exist; backup indices must point to backup pages. Each Q&A item must share at least one exact `(source, quote)` with its supporting or backup page, preventing a valid-looking index from pointing to unrelated evidence. Q&A quotes and authored numbers receive the same source checks as slide claims. Fewer than eight items is an incomplete input specification, not a discretionary engine shortcut.

`tradeoffs` may be a list or string and is written to `tradeoffs.md`. `audience.json` records constraints, main/total counts, per-page second allocations and the need for agent review; `qa.json` retains question-to-page mappings and exposes the referenced page claims.

## Assembly and failure handling

Use `mode: scratch` only if no template is required. Otherwise set an existing `template_path` or `starting_deck`. Existing placeholders/master/layout/theme are retained. Images are native and aspect-contained. Text uses measured wrapping, maximum 4 pt shrink and no auto-fit. Overflow, missing source/quote, duplicate notes, time/count conflict and unsupported claims all produce explicit failures.

See `result_contract.md` for artifact and exception behavior. The included example is deliberately synthetic and never an official case output.
