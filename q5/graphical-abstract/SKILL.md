---
name: graphical-abstract
description: Use when creating or editing a single-page source-bound scientific graphical abstract with problem, method, result and conclusion panels, visible reading order, editable layered SVG, real 300-dpi PDF/PNG and evidence checks. Do not use to invent study findings, data or conclusions.
---

# Graphical abstract

## Workflow

1. Read `/input/case.json`, `/input/task.md`, original paper/materials/data/figures. Preserve `case_id` and every original `output_contract` key/type. Work in `/app/work`; write actual artifacts to `/app/output`.
2. Select the problem, method, core result and conclusion only by source-based scientific judgment. Do not infer a result from a label or make a decorative panel with unsupported content.
3. Write `/app/work/graph.json` as in `references/method.md`. Define exactly one region with each `panel_role` (`problem`, `method`, `result`, `conclusion`) and unique `reading_order` 1–4. Put at least one sourced node in each panel and source every other element too.
4. Run one case:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/graph.json
   ```
   Missing spec is blocked/incomplete; the script never writes a scientific abstract automatically.
5. Make visual positions follow problem→method→result→conclusion in row-major reading order. Number badges derive only from explicit sourced panel order. Use sourced sequence relations and explicit routes where helpful, without crossing unrelated elements.
6. Bind every displayed number to a verified text/table quote; a visual-only element source needs a separate `value_source`. Use different shapes across node categories or ≥0.12 relative-luminance separation for equal shapes, and keep print text ≥7 pt. Inspect actual color/grayscale previews, panel order, labels, legend and glyph coverage. Default raster export is 300 dpi; task conflicts are errors.
7. Keep text editable `<text>/<tspan>` and layers `regions/nodes/edges/labels/legend`. Any failed/review source, role, reading-order, geometry, font, contract or export check blocks `complete`.
8. `run_state.json` preserves canonical field types while `result.json` mirrors the original contract by pure projection. Save partial results early and keep within 900 seconds and 64 requests.

## Outputs

`graphical_abstract.svg`, real `graphical_abstract.pdf`/`graphical_abstract.png`, `preview_gray.png`, `graph.json`, `panels.json`, `encodings.json`, `layout_check.json`, `result.json` and `run_state.json`.

## Synthetic example

The Chinese four-panel example is synthetic, not research findings or an official case:

```bash
python3 scripts/run_case.py --case examples/synthetic_case.json \
  --task examples/synthetic_task.md --spec examples/synthetic_graph.json \
  --out /tmp/graphical-abstract-example
python3 scripts/check_pack.py --smoke
```

See `examples/EXPECTED.md` and `references/runtime.md`.
