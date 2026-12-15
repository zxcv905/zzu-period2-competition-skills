---
name: academic-slide-editor
description: Use when generating an academic slide deck or making scoped edits to an existing PPTX while preserving unrequested slides, native placeholders, evidence, notes, theme, and reviewable per-page diffs.
---

## Workflow
1. Read `/input/case.json`, `/input/task.md`, all research material and the starting deck. Run `scripts/inspect_pptx.py` on a supplied PPTX to review its layouts, placeholders, native text and existing notes before editing.
2. Translate the editing instruction into an explicit scope. For generation use `mode: scratch` only if no template is required. For edits use `mode: edit` plus existing `starting_deck`; target pages with `target_slide`. Never replace a real starting deck with a blank default.
3. Write `/app/work/deck_spec.json` for run controls and `/app/work/pages.json` as the sole authored page list. Each authored page needs a unique claim, role, native `slots.title/body`, page/quote/section-or-figure evidence, non-repetitive speaker notes, transition and `edit_reason`. Keep scientific wording tied to sources; the engine does not generate conclusions.
4. In edit mode, include only targeted pages in `pages.json`, with matching one-based `page` and `target_slide`. Omit untouched pages: they are retained byte-for-byte and included in `diff.json`. Put actual additional `output_contract` values in typed `deck_spec.result_fields`; never accept a neutral placeholder as a supplied value.
5. Put requested audience/time/slide-count limits in `constraints`, consistent with task text. Main-page `duration_seconds` must sum exactly to talk seconds unless a nonzero tolerance is explicitly documented in the spec.
6. Invoke `python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/deck_spec.json --pages /app/work/pages.json`.
7. Review `diff.json`, `change_log`, `layout_map.json`, actual PDF/PNGs and `result.json`. Each edit diff carries native text/notes, after-page evidence and XML hashes. `before.pptx` is retained so the starting deck can be checked or restored manually.

## Guarantees and boundaries
- Only selected slide/notes parts change; masters, layouts, themes and unselected slide XML are preserved. Image insertion uses native relationships and aspect-preserving contain.
- Placeholder errors, missing quotes, duplicate notes, page/time conflicts and residual overflow fail verification. The runner saves valid partial JSON and any genuine PPTX rather than claiming completion.
- The offline default imports no python-pptx. Real LibreOffice export and pdftoppm rendering are required for `case_status: complete`.
