---
name: source-value-chart
description: Use when creating or editing a scientific bar, line or scatter chart from supplied tables or experimental records while preserving source values, units, annotations, editable SVG and export checks. Do not use to choose statistical tests, derive new significance claims, or infer unsupported experimental conclusions.
---

# Source-value scientific charts

## Workflow

1. Read `/input/case.json`, `/input/task.md` and the actual materials. Preserve `case_id` and every original `output_contract` field and type. Work in `/app/work`; write final files to `/app/output`. Initialize an honest partial `result.json` before expensive work.
2. Identify the intended table, sheet, columns, units, annotations and requested chart/edit from evidence, not filenames alone. Record source hash and row conventions. Read `references/method.md` before transforming values or handling PDF tables.
3. For a straightforward CSV/TSV/JSON/XLSX bar, line or scatter chart, run one case:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py \
     --case /input/case.json --task /input/task.md --out /app/output
   ```
   If selection is ambiguous, inspect the table and supply `--table`, `--chart-type`, exact `--x`, one or more `--y`, and optionally `--series` or `--error-column`; see `references/runtime.md`.
4. Do not force unsuitable material through the script. For box plots, heatmaps, multi-panel layouts, source-specific significance placement or unsupported inputs, create a source-checked graph specification directly or use appropriate installed scientific tools. Keep the same row-level map, editable source, real preview, status and output contract. Never guess a transformation or fabricate a data point.
5. Keep raw source strings in `data_map.json`; every displayed mark needs a unique ID and an exact table/column/row locator. CSV uses physical starting lines, XLSX uses worksheet rows, and JSON uses array record indices without fictitious text lines. Aggregate, smooth, round, convert units or calculate errors only when requested and scientifically justified, with both original and transformed values and the rule recorded. Do not relabel SEM, SD and CI.
6. Produce `figure.svg` with editable `<text>`, element IDs and separate layers, plus real `figure.pdf` and `figure.png` when the required export formats are available. Generate `graph.json`, `data_map.json`, `annotation_check.json`, `layout_check.json`, `svg_verification.json` and `result.json`. Target formats and dimensions in the case take precedence over defaults.
7. Reopen the source table and final SVG and independently check source cells, map/hash identity, mark/error geometry and IDs with `python3 /skills/weekly-skill/scripts/verify_case.py --out /app/output`. Inspect the actual rendered preview, not just conversion exit codes. Check scientific names, values, units, scale, legend/series identity, error meaning, significance/sample-size annotations, overflow, overlap, glyph coverage and font embedding. Preserve an unresolved issue as `needs_review` until fixed.
8. Review each contract field independently. `parse.status` describes input parsing; `case_status` describes case completion. Sources, uncertainty, change records and explicit missing information are required even when the main chart exists. Set `complete` only after required fields and checks pass; otherwise use `incomplete`, `blocked` or `failed` with the specific gap.
9. Save each stage before refinement and finish within 900 seconds and 64 model requests per case. The main chart and valid result take priority over auxiliary prose. Never include credentials, hidden tests, whiteboards or pre-generated formal case answers in the Skill or outputs.

## Failure handling

- No readable source table: report the needed table/cells and stop; for PDF-only tables, use source-verified transcription with page provenance.
- Ambiguous table/column, missing direction, unit or error meaning: ask for the specific selection in the result instead of guessing.
- Missing font or renderer: use an available documented fallback and record substitution/failure; inspect the resulting preview.
- Unsupported chart or irreconcilable source conflict: deliver any useful partial artifacts, retain the original evidence and mark the case incomplete or blocked.
- A script error does not excuse an invalid JSON result or a false success status. Diagnose the actual error, repair only the failed stage and rerun from an unrelated working directory when checking portability.

## Synthetic usage example

The included `examples/` data are synthetic and are not an official case. From the Skill root:

```bash
python3 scripts/run_case.py \
  --case examples/synthetic_case.json --task examples/synthetic_task.md \
  --table examples/synthetic_data.csv --out /tmp/source-value-chart-example \
  --chart-type bar --x Treatment --y 'Biomass (g)' --series Line \
  --error-column 'Biomass SD (g)' \
  --title 'Synthetic biomass comparison (illustrative data)'
```

Expected behavior and validation criteria are in `examples/EXPECTED.md`; inspect `references/runtime.md` for dependencies, exit codes and fallback behavior.
