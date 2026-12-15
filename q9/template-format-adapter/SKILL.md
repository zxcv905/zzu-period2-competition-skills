---
name: template-format-adapter
description: Use when adapting source-constrained academic content into an actual PPTX template with inspectable master/layout/theme inheritance, placeholder mapping, batch title consistency, image contain fitting, notes and verified renders.
---

## Workflow
1. Read `/input/case.json`, `/input/task.md`, all sources and the actual template/start deck. Mirror every `output_contract` root key; put source-grounded additional values in `deck_spec.result_fields` with the declared types. Run `python3 /skills/weekly-skill/scripts/inspect_pptx.py --pptx REAL.pptx --out /app/work/layout_map.initial.json` and review zero-based layout index, placeholder idx/type/name, master relations and theme fonts.
2. Q9 never silently falls back to a blank deck. Specify existing `template_path` or `starting_deck` and `mode: template`, `edit` or `adapt`. Choose `source_slide` for cloning or valid layout name/index for a zero-slide template. Wrong/missing placeholders produce an honest incomplete result.
3. Write `/app/work/deck_spec.json`: every authored page has a sequential page identity, role, unique claim, exact page/quote/source evidence, native slots, non-repetitive notes and transition. Every inserted image also needs its own figure/table evidence. Use `placeholders.title/body` idx overrides only from the inspected map. Never guess scientific content or template geometry.
4. Use `format_rules.title/body` for deliberate batch font size and optional x/y/width/height values in inches. The engine compares title geometry and sizes by inherited layout and rejects direct run-level theme-font overrides. Masters/layouts/themes/footer parts remain byte-identical.
5. Images must exist. Target an existing placeholder or explicit container; the engine centers them with `contain=min(container/image)` and checks source versus placed aspect ratio. Do not replace a slide with a full-page PNG.
6. Repeat explicit audience/time/slide-count limits in `constraints`; per-main-page durations sum exactly by default. Text shrinks at most 4 pt, never below the task minimum, and residual overflow requires agent-authored splitting or incomplete status.
7. Run `python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/deck_spec.json`.
8. Inspect `layout_map.before.json`, after-write `layout_map.json`, `template.json`, `inspection.json`, PDF, every decoded PNG and `result.json`. Existing theme/layout parts are retained. Complete rendering requires real LibreOffice PDF plus actual pdftoppm, pdftocairo or PyMuPDF page PNGs; disabled/missing rendering stays honestly incomplete without fake previews.

## Limits
The standard-library editor clones selected slide/layout placeholders and updates relationships; it is not a general PowerPoint implementation. Unsupported structures or unsafe edits fail partially rather than being flattened or rebuilt. Scripts do not use python-pptx or network access.
