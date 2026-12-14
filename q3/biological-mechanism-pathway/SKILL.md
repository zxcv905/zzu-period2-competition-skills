---
name: biological-mechanism-pathway
description: Use when creating or editing a source-bound biological mechanism or pathway diagram with explicit biological entity types, compartments, activation/inhibition semantics, pathway direction, layered editable SVG, real PDF/PNG and evidence checks. Do not use to infer an unsupported mechanism or quantitative result.
---

# Biological mechanism pathway

## Workflow

1. Read `/input/case.json`, `/input/task.md`, original papers/text/tables and actual figures. Preserve `case_id` and every original `output_contract` key/type. Keep intermediate work in `/app/work` and deliver in `/app/output`.
2. Make all scientific judgments from those materials: gene versus protein, complex, cell, ligand/receptor, compartment, relation kind, direction and evidence. Never normalize a synonym, reverse an arrow or complete a branch by guesswork.
3. Write `/app/work/graph.json` before rendering, following `references/method.md`. Every biological node has `entity_type`, `parent`, `category`, stable ID and source; every Q3 edge has explicit `direction` and boolean `cross_region`. Register source paths and SHA-256 values.
4. Run one case:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/graph.json
   ```
   Missing spec or evidence never triggers automatic mechanism generation.
5. Use activation arrowheads and perpendicular inhibition T-bars consistently; bind, modify and transport have separate endpoint/line grammars. Confirm compartment containment and cross-compartment routes against the source, not merely visual plausibility.
6. Inspect the actual rendered Chinese/Latin labels, glyph coverage, topology, pathway direction and legend. Text remains editable `<text>/<tspan>` and layers remain `regions/nodes/edges/labels/legend`.
7. Resolve all source, geometry, entity-type, direction, font, contract and export failures/reviews before `complete`. Otherwise retain useful partial SVG/evidence and report the exact missing information or uncertainty.
8. Contract fields are projected without changing canonical state in `run_state.json`. Keep one case within 900 seconds and 64 model requests; save `result.json` early.

## Outputs

`figure.svg`, real `figure.pdf`/`figure.png`, `graph.json`, `entities.json`, `edges.json`, `legend_encoding.json`, `layout_check.json`, `result.json` and `run_state.json`. Mechanical source/geometry checks do not replace scientific review.

## Synthetic example

The included Chinese case is entirely synthetic and is not a biological claim or official case:

```bash
python3 scripts/run_case.py --case examples/synthetic_case.json \
  --task examples/synthetic_task.md --spec examples/synthetic_graph.json \
  --out /tmp/biological-pathway-example
python3 scripts/check_pack.py --smoke
```

See `examples/EXPECTED.md` and `references/runtime.md`.
