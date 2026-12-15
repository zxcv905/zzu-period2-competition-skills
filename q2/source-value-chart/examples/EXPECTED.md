# Expected behavior for the synthetic example

This is a usage example, not a prepared competition answer. Running the invocation in `SKILL.md` should produce a grouped bar chart with six bars and six row-level `data_map.json` entries. Each bar must link to one unique source row, and the displayed SD error values must match the synthetic `Biomass SD (g)` cells exactly.

Expected files are `figure.svg`, `figure.pdf`, `figure.png`, `graph.json`, `data_map.json`, `annotation_check.json`, `layout_check.json`, `svg_verification.json`, `source.json` and `result.json`. The SVG must retain editable text and mark IDs. Source-cell, structure and geometry checks must pass; `python3 scripts/verify_case.py --out <output>` should reopen them successfully. The result should be complete only if all exports and checks succeed in the actual runtime; a missing renderer, unresolved font or unrecognized contract field must produce a partial or blocked state instead.
