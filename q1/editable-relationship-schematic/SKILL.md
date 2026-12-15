---
name: editable-relationship-schematic
description: Use when creating or editing a source-bound scientific relationship, structure, concept or process schematic from supplied papers, tables or editable material, with layered editable SVG, real PDF/PNG, evidence locators and geometry checks. Do not use to infer unsupported entities, relations or scientific conclusions.
---

# Editable relationship schematic

## Workflow

1. Read `/input/case.json`, `/input/task.md` and the actual papers/materials/figures. Preserve `case_id`, all original `output_contract` keys and their declared types. Work in `/app/work`; final artifacts belong in `/app/output`.
2. Make the scientific entity/relation judgments yourself from the sources. Do not derive an arrow merely from two labels, a verb guess, a filename, these instructions or a template. Record unresolved ambiguity instead of guessing.
3. For generation, write `/app/work/graph.json`; for a requested text change to an existing SVG, write `/app/work/edit.json`. Follow `references/method.md`: every element/operation needs a stable ID, actual source path, SHA-256 and source locator. Never regenerate an existing SVG when source-preserving edit is requested.
4. Run exactly one case and exactly one mode:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/graph.json
   # OR, for exact text/tspan edits to a supplied SVG:
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --edit-spec /app/work/edit.json
   ```
   A missing/invalid spec must remain blocked or incomplete; there is deliberately no automatic extraction mode. Edit mode supports only exact old-text preconditions and preserves all non-target XML DOM.
5. For generation, check containment, unique IDs, dangling edges, collisions, text overflow, legend coverage and source→target terminal markers. For edits, require every source/old-text precondition before mutation and inspect `edit_audit.json` for non-target DOM equality.
6. Inspect the real preview, not just conversion logs. Verify labels, grouping, arrow direction and source meaning visually. Text must stay editable `<text>/<tspan>`, without word-fragment tspans or outlined labels.
7. Read `result.json` and `run_state.json`. `parse.status` reports input parsing; `case_status` reports completion. A failed or `needs_review` source, geometry, domain, font, contract or export check prevents `complete`.
8. Preserve every contract field by pure projection. Unknown fields stay explicitly missing rather than invented. Save partial results early and finish within one case's 900-second, 64-request budget.

## Outputs

Generation: `figure.svg`, `figure.pdf`, `figure.png`, `graph.json`, `entities.json`, `relations.json`, `layout_check.json`, `result.json` and canonical `run_state.json`. Edit mode instead writes `original.svg`, `edit_plan.json`, `edit_audit.json`, the newly edited `figure.svg` and fresh exports. Source quotes/table values remain verbatim in evidence; locator pass is not a scientific-truth certification.

## Synthetic example

The `examples/` files are synthetic, not official cases or prepared answers. From the Skill root:

```bash
python3 scripts/run_case.py --case examples/synthetic_case.json \
  --task examples/synthetic_task.md --spec examples/synthetic_graph.json \
  --out /tmp/editable-relationship-example
python3 scripts/check_pack.py --smoke
```

See `examples/EXPECTED.md` and `references/runtime.md` for statuses, dependencies, fallbacks and limitations.
