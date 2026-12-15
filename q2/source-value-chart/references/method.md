# Source-value chart method

## Responsibility and boundary

Use this Skill to create or edit a scientific chart whose values, annotations and visual encodings must remain traceable to supplied tables or experimental records. It supports source-data association, bar/line/scatter construction, journal-oriented styling, annotation review, editable SVG and rendered export inspection.

Do not use it to choose a statistical test, calculate a new significance claim, justify an experimental design, or invent missing replicates. Existing SD/SEM/CI columns may be displayed only with their source-stated meaning. Box plots, heatmaps, statistical transformations and multi-panel scientific reconstructions require a source-specific graph specification; the automation deliberately stops rather than guessing.

## Evidence and transformation rules

1. Read the actual input files and task text. File names and domain labels are navigation aids, not evidence of content.
2. Record the selected source path, table/sheet, SHA-256, columns and row convention. Keep the original column names, units, scientific names and raw cell strings.
3. Each rendered mark must have one `data_map.json` entry with mark ID, table, source path/hash, source row/line, x/y columns and raw values. CSV `source_line` is the physical starting line (including multiline records and blank-line offsets); XLSX `source_row` is the physical worksheet row; JSON uses array record indices and null `source_line`. A row skipped because of missing or nonnumeric input identifies the actual column and is disclosed in `result.json`; it is never silently imputed.
4. Multiple records are not aggregated implicitly. Grouping changes only mark placement, not values. Mean, error, sample size and significance are neither recomputed nor relabelled by the renderer.
5. An axis title preserves its source column label, including unit markers. A numeric axis without a stated unit needs review; a categorical axis is identified as categorical rather than assigned a fictitious unit.
6. Legends are generated from the same series definitions as the marks. Color uses a color-vision-deficiency-aware palette; scientific category order follows the source unless the task specifies another order.
7. SVG text remains `<text>`, layers use stable group IDs and each data mark has a stable mark ID. PDF and PNG are rendered from that editable source; they are not substitutes for it.
8. Verify annotation semantics separately: axis labels/units, tick scale, legend/series, error meaning, significance and sample size. `not_applicable` is used only when the annotation is neither requested nor present; a requested annotation without source support remains `needs_review`. Source information that has not been visually placed remains `needs_review`.
9. Run `scripts/verify_case.py --out <case-output>` to reopen the final files and source table, compare every raw map value with its source cell, compare `data_map.json` with `graph.json`, recheck source hashes, SVG IDs/layers/text and recompute mark, baseline, value-label and error-endpoint geometry. Generation also compares every map raw value with its selected source cell. Inspect the actual rendered PNG and the PDF font report. A successful file conversion alone does not establish scientific correctness, legibility or template compliance.

## Editing and reproducibility

Preserve the selected source table and `graph.json`; change style, labels or series through the same graph representation rather than editing displayed numbers independently. Record substantive edits in `change_log`, including the source reason. A corrected label must not alter a raw value, and a style edit must not silently change chart type or scale.

For a PDF-only table, render the relevant page, transcribe the required cells into a separate source-verified CSV, and record page/cell provenance before running the script with `--table`. Automatic whitespace splitting is not an adequate substitute for checking merged headers, units, exponents, minus signs and footnotes.
