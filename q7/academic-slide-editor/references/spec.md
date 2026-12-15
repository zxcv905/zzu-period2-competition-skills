# Q7 generation/edit specification

The case Agent first reads source material and the real starting deck, then writes all scientific page changes in `pages.json` (or the compatible inline `slides` form). No content rewrite, translation or conclusion generation is performed by the kernel.

## Generation

With no required template, use `domain: q7`, `mode: scratch`, `sources` and a non-empty `pages.json` list selected by `--pages` or `pages_file` (inline `slides` remains compatible). If a template is required, use `mode: template` and existing `template_path`. Every authored page needs `role`, unique `claim`, `slots.title/body`, `notes`, `transition`, and `evidence` with exact quote and source page/section/figure/table. Optional `layout`, `font_sizes`, `format_rules`, image containers and timing/count constraints follow the common PPT contract.

## Scoped starting-deck edit

`deck_spec.json` retains controls, while `pages.json` is the sole authored page list:

`deck_spec.json`:

```json
{"domain":"q7","mode":"edit","starting_deck":"actual-input.pptx","sources":["actual-source.pdf"],"pages_file":"pages.json"}
```

`pages.json`:

```json
[
  {
    "page": 1,
    "target_slide": 1,
    "role": "method",
    "claim": "Agent-authored source-bound claim",
    "slots": {"title": "Native title", "body": ["Native body"]},
    "notes": "Delivery guidance not repeated on the page.",
    "transition": "Explain the next logical move.",
    "evidence": [{"source": "actual-source.pdf", "page": 1, "section": "Methods", "quote": "Exact source sentence"}],
    "edit_reason": "The task requested this page only"
  }
]
```

Pass `--pages /app/work/pages.json`. A `pages_file` relative path in `deck_spec.json` is equivalent. The older inline `slides` form remains accepted for compatibility, but is ignored when an explicit pages file is supplied.

`target_slide` (or `source_slide`) is the one-based existing page; `page` must match it so result evidence and diff use the real output page. Omitted pages are retained, including extra shapes, notes, media and layout/master relationships. `before.pptx` preserves the input at runtime. `diff.json` contains before/after native text and notes for every output page, after-page evidence, slide XML SHA-256 values, and `slide_xml_preserved` for untouched pages. `change_log` records each placeholder write and the supplied `edit_reason`.

For each additional `output_contract` root field, put the actual source-grounded value in `deck_spec.result_fields` with the declared string/array/object/boolean/integer/number type. Fixed engine-owned status and artifact fields cannot be overridden. Missing, empty or wrongly typed additional values remain explicit `missing_information` and prevent `complete`.

To preserve content but intentionally revise notes, include the page and set `preserve_content: true` with new notes/transition/evidence. `action: preserve` marks an acknowledged unchanged page. The Q7 engine does not silently fill claims or citations for untouched pages.

## Strict checks

- The starting/template path is explicit and must exist. Scratch reconstruction in edit/template mode is forbidden.
- The required title/body placeholder must exist on the slide or inherited layout. `placeholders: {"title": 0, "body": 1}` may select exact idx values; an incorrect idx fails instead of creating a default text box.
- Original master/layout/theme/footer parts are compared byte-for-byte. Unspecified slide XML must remain identical.
- Quotes and numbers/units are checked against the actual sources. Duplicate claims or notes, count/time mismatch, residual overflow and missing images fail verification.
- Images accept a placeholder or explicit inch container and always use aspect-preserving contain.

`layout_map.json` is generated before and after writing. Use `scripts/inspect_pptx.py` independently to inspect layouts before authoring. Text boxes use native `a:t`, no auto-fit, at most 4 pt shrink and no reduction below the stated minimum. Any residual overflow requires an explicit agent-authored split or partial status.

See `result_contract.md` for fields and artifacts. The example is synthetic only; it is not a platform attempt or prepared answer.
