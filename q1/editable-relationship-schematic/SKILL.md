---
name: editable-relationship-schematic
description: Use when creating or editing a source-bound scientific relationship, structure, concept or process schematic from supplied papers, tables or editable material, with layered editable SVG, real PDF/PNG, evidence locators and geometry checks. Do not use to infer unsupported entities, relations or scientific conclusions.
---

# Editable relationship schematic

## Workflow

1. Read `/input/case.json`, `/input/task.md` and the actual papers/materials/figures. Preserve `case_id`, all original `output_contract` keys and their declared types. Work in `/app/work`; final artifacts belong in `/app/output`.
2. Make the scientific entity/relation judgments yourself from the sources. Do not derive an arrow merely from two labels, a verb guess, a filename, these instructions or a template. Record unresolved ambiguity instead of guessing.
3. Before rendering, write `/app/work/graph.json` as described in `references/method.md`. Every title, region, node, edge, annotation, legend, legend item and interface needs a stable ID and source locator. Register each actual source path and SHA-256.
4. Run exactly one case:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/graph.json
   ```
   A missing/invalid spec must remain blocked or incomplete; there is deliberately no automatic extraction mode.
5. Check containment, cross-region flags, unique IDs, dangling edges, node/edge collisions, text overflow and exact legend coverage. Use straight, orthogonal or explicit waypoint routes; every endpoint must remain on the real shape boundary.
6. Inspect the real preview, not just conversion logs. Verify labels, grouping, arrow direction and source meaning visually. Text must stay editable `<text>/<tspan>`, without word-fragment tspans or outlined labels.
7. Read `result.json` and `run_state.json`. `parse.status` reports input parsing; `case_status` reports completion. A failed or `needs_review` source, geometry, domain, font, contract or export check prevents `complete`.
8. Preserve every contract field by pure projection. Unknown fields stay explicitly missing rather than invented. Save partial results early and finish within one case's 900-second, 64-request budget.

## Outputs

`figure.svg`, `figure.pdf`, `figure.png`, `graph.json`, `entities.json`, `relations.json`, `layout_check.json`, `result.json` and canonical `run_state.json`. Source quotes/table values remain verbatim in evidence; locator pass is not a scientific-truth certification.

## Synthetic example

The `examples/` files are synthetic, not official cases or prepared answers. From the Skill root:

```bash
python3 scripts/run_case.py --case examples/synthetic_case.json \
  --task examples/synthetic_task.md --spec examples/synthetic_graph.json \
  --out /tmp/editable-relationship-example
python3 scripts/check_pack.py --smoke
```

See `examples/EXPECTED.md` and `references/runtime.md` for statuses, dependencies, fallbacks and limitations.
