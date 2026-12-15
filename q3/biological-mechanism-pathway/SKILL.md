---
name: biological-mechanism-pathway
description: Use when creating or source-preserving editing of a biological mechanism/pathway diagram from actual materials, with explicit entity/instance and compartment semantics, five relation grammars, source-valued visual encodings, generated legends, layered editable SVG, real PDF/PNG previews and honest result contracts. Do not use to infer an unsupported mechanism or quantitative result.
---

# Biological mechanism pathway

## Choose one workflow

1. Read `/input/case.json`, `/input/task.md`, original papers/text/tables/figures and any original SVG. Preserve `case_id` and every original `output_contract` key/type; work in `/app/work`, deliver in `/app/output`.
2. **New mechanism:** make scientific judgments from those materials and write `/app/work/graph.json` using `references/method.md` schema `source-constrained-graph/2.0`. Never guess an alias, entity type, direction, value or compartment.
3. Give every display node a stable `entity_id`, `entity_type`, `canonical_name`, `parent` and source; use regions for compartments. Distinguish genes/proteins/complexes/cells, complex members and repeated states of one entity. Mark only genuinely spanning instances `membrane_span:true`.
4. Use only activation/inhibition/bind/modify/transport. Keep source→target direction explicit; modification needs a qualifier, transport needs `transported_entity_id`, scope and exact from/to regions, and binding is undirected.
5. Declare categorical and quantitative `encodings`, numeric `values` and per-value `value_sources`. Do not write separate legend items: code generates rows and scales from used encodings. Missing values stay unencoded.
6. Run exactly one case:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/graph.json
   ```
7. **Edit an existing SVG:** instead write `/app/work/edit.json` using schema `source-constrained-svg-edit/1.0`, `mode:source_preserving_svg_edit`, the original SVG hash and exact `replace_text` preconditions. Use the same command with `--spec /app/work/edit.json`; arbitrary redraw/style edits are not claimed.
8. Inspect actual SVG and rendered preview: gene/protein identity, complex membership, membrane straddling, nested containment, upstream/downstream endpoints, activation arrows, inhibition T-bars, binding ends, modifier labels, transport cargo and quantitative legends. Mechanical checks do not replace source-based scientific review.
9. Keep useful partial artifacts, but do not mark `complete` with failed/review checks or unresolved contract fields. `parse.status` describes input loading; `case_status` independently distinguishes complete/incomplete/blocked. Save early within 900 seconds and 64 model requests.

## Outputs

Mechanism mode writes `figure.svg`, verified `figure.pdf`/`figure.png`, `graph.json`, `entities.json`, `edges.json`, `legend_encoding.json`, `layout_check.json`, `result.json` and `run_state.json`. Edit mode also writes `edit_audit.json` with per-target and non-target preservation hashes. SVG labels remain editable text/tspans in named layers.

## Synthetic example

The bundled Chinese mechanism and values are invented solely for local testing, not biological claims or official cases:

```bash
python3 scripts/run_case.py --case examples/synthetic_case.json \
  --task examples/synthetic_task.md --spec examples/synthetic_graph.json \
  --out /tmp/biological-pathway-example
python3 scripts/check_pack.py --smoke
```

See `examples/EXPECTED.md`, `references/method.md` and `references/runtime.md` for schemas, failure behavior and limitations.
