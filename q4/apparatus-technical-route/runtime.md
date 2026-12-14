# Q4 runtime and failure contract

## Install/run

The Skill root is independently copyable. Scripts refer only to their own package and runtime case/spec paths; there is no development absolute dependency, network access, login, Git operation or formal submission.

```bash
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/graph.json
```

The Agent writes `/app/work/graph.json` from real apparatus/procedure evidence before running. Without `--spec`, the result is blocked and no parts or pipes are invented. `--task` defaults to case-directory task.md. Optional `--font` requests a real installed family; optional `--dpi` accepts 50–1200 but cannot contradict task text. Run one case per process, save result early, and keep the actual 900-second/64-request platform budget for Agent/scientific work.

## Files and state

Outputs are `figure.svg`, real `figure.pdf`/`figure.png`, `graph.json`, `parts.json`, `pipes.json`, `steps.json`, `layout_check.json`, `result.json` and `run_state.json`.

Result preserves case_id and original output_contract names/types plus parse, case_status, artifacts, sources/evidence, verification, change_log, missing_information and uncertainty. Canonical `run_state.json` is never mutated to satisfy a string contract; `result.json` is a deep-copied pure projection. Unknown values are explicitly missing, not guessed.

Exit codes: 0 complete, 2 blocked case/task/spec, 3 incomplete or needs review. Parse success is not task success. Interface/step/material-direction/source/geometry/export issues remain visible even when a partial SVG exists.

## Dependencies and verification

Python 3 generates the vector source. Recommended installed tools: `fc-list`, LibreOffice, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext`, Pillow; optional CairoSVG. Fonts and converters are discovered, not bundled.

Export uses LibreOffice SVG→PDF, optional CairoSVG fallback, then real PDF→PNG by pdftoppm (optional direct fallback). Checks include PDF signature/payload/page/font embedding; PNG signature, dimensions, aspect, nonempty bytes and decoded pixels; exact interfaces/boundary/path coordinates; unconnected parts; continuous steps and directed media.

A missing pdffonts tool or renderer is needs_review/incomplete. Local-only `DIAGRAM_DISABLE_EXPORT=1`, `DIAGRAM_DISABLE_FONTS=1`, `DIAGRAM_DISABLE_PDFFONTS=1` simulate missing dependencies and are cleared during smoke tests.

## Package checks and synthetic run

```bash
python3 scripts/check_pack.py
python3 scripts/check_pack.py --smoke
python3 scripts/check_pack.py --zip-out /tmp/apparatus-technical-route.zip
```

The checker enforces ≤50 files, ≤500KB/file, ≤2MB total, md/json/csv/txt/py/sh only, UTF-8 LF, no symlink/cache/credential/development path, valid frontmatter and synthetic hashes. Smoke runs from an unrelated cwd into a temporary out and expects complete plus real SVG/PDF/PNG. ZIP is solely for local unpack portability verification.

The example is not an experimental protocol, hidden case or official answer; no official score is claimed.

## Known limits

SVG is repeatable for the same graph/font environment; renderer metadata may change PDF/PNG bytes. This is not CAD or engineering-safety validation. Curved collision/text metrics are approximate and a real preview must be inspected. See `references/method.md`.
