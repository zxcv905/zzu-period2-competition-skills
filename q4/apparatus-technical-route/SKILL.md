---
name: apparatus-technical-route
description: Use when creating or editing a source-bound experimental apparatus, assembly, material-flow or technical-route diagram with explicit component interfaces, continuous sourced step numbers, editable layered SVG, real PDF/PNG and geometry checks. Do not use to invent connections, operating conditions or experimental conclusions.
---

# Apparatus and technical route

## Workflow

1. Read `/input/case.json`, `/input/task.md`, apparatus lists, assembly instructions, methods and actual figures. Preserve `case_id` and all original `output_contract` keys/types. Work in `/app/work`; final files go to `/app/output`.
2. Determine parts, interfaces, media, material direction and step order only from source material. Never add a plausible pipe, invert inlet/outlet, or renumber steps to fit a layout.
3. Write `/app/work/graph.json` using `references/method.md`. Every part has source-bound `interfaces`; every flow/transport edge names `src_interface`, `dst_interface`, `medium` and `direction`; every step has a positive continuous `step_no` where steps are used.
4. Run exactly one case:
   ```bash
   python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/graph.json
   ```
   No spec means blocked/incomplete output, not an automatically guessed apparatus.
5. Require ports on actual component boundaries and closed source-to-destination routes. Use explicit/orthogonal waypoints to avoid parts. A sourced return uses `feedback`; a forward `sequence` arrow may not contradict step numbers.
6. Inspect the real rendered preview for interface alignment, media direction, Chinese labels, crossing/overlap and legend identity. Keep labels editable and the five semantic layers intact.
7. `complete` requires all source, interface, step, material-direction, geometry, font, contract and export checks to pass. Retain a partial SVG and concrete issues otherwise; do not manufacture operating parameters.
8. Preserve canonical result types in `run_state.json` regardless of string-typed contract fields. Save early and remain within 900 seconds and 64 requests per case.

## Outputs

`figure.svg`, real `figure.pdf`/`figure.png`, `graph.json`, `parts.json`, `pipes.json`, `steps.json`, `layout_check.json`, `result.json` and canonical `run_state.json`.

## Synthetic example

The Chinese example and its interfaces are synthetic, not an executable protocol or official case:

```bash
python3 scripts/run_case.py --case examples/synthetic_case.json \
  --task examples/synthetic_task.md --spec examples/synthetic_graph.json \
  --out /tmp/apparatus-route-example
python3 scripts/check_pack.py --smoke
```

See `examples/EXPECTED.md` and `references/runtime.md`.
