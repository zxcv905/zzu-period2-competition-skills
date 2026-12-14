# Q1 runtime and failure contract

## Install/run

The package root is independently copyable and contains only UTF-8 text resources. It uses paths relative to its own scripts and case/spec locations; no development checkout, network, login, external API, Git operation or submission command is used.

Official-style single-case invocation after installation as `/skills/weekly-skill`:

```bash
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/graph.json
```

`--spec` is mandatory in practice. The Agent creates it after reading the real sources; if omitted/unreadable, the script writes a valid blocked result and does not invent a diagram. `--task` defaults to the case sibling, but the explicit official path is preferred. Optional `--font` requests an installed family; optional `--dpi` must be 50–1200 and must not conflict with task text.

One process handles one case only. Initialize/save `result.json` early, then use the same out directory for improvements. Do not combine the three official cases into one run.

## Files and state

- `figure.svg`: deterministic editable source; five layers and text/tspans.
- `figure.pdf`, `figure.png`: real exports only when a renderer succeeds.
- `graph.json`, `entities.json`, `relations.json`: supplied canonical graph and projections.
- `layout_check.json`: source/domain/geometry issues and exact polyline coordinates.
- `result.json`: required case ID, original contract fields/types, parse, case status, artifacts, sources/evidence, verification, changes, missing information and uncertainty.
- `run_state.json`: canonical typed state before output-contract projection. If an original contract declares `artifact`, `verification` or `missing_information` as a string, only the projected result becomes a JSON string; canonical dict/list state is never overwritten.

Unknown contract fields receive a typed missing placeholder plus an explicit missing-information record, never guessed scientific content. A value that cannot retain the declared type blocks complete. `case_id` and fixed audit keys remain present.

Exit 0 = complete; exit 2 = blocked input/spec/case; exit 3 = incomplete or reviewed partial result. `parse.status` (ok/partial/failed) is separate from `case_status` (complete/incomplete/blocked/failed). Rendering a partial SVG does not turn a failed check into success.

## Dependencies and verification

Python 3 is the only renderer-generation dependency. Recommended inspection/export tools are `fc-list`, LibreOffice, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext` and Pillow. CairoSVG is an optional fallback, not bundled. Font discovery uses the actual CJK registry and font files; requested substitutions and missing CJK coverage are recorded and block complete.

PDF export tries LibreOffice then optional CairoSVG; PNG comes from real PDF with `pdftoppm`, then optional direct CairoSVG. PDF magic, payload, single-page parse, fonts, PNG magic, IHDR dimensions, aspect ratio, nonempty payload and decoded pixel variation are checked. Missing `pdffonts` is `needs_review`, never a fabricated embedding pass.

For local fallback tests only, `DIAGRAM_DISABLE_EXPORT=1`, `DIAGRAM_DISABLE_FONTS=1` and `DIAGRAM_DISABLE_PDFFONTS=1` simulate missing dependencies. They are never needed for ordinary cases and are cleared by `check_pack.py --smoke`.

## Package checks and synthetic run

```bash
python3 scripts/check_pack.py
python3 scripts/check_pack.py --smoke
python3 scripts/check_pack.py --zip-out /tmp/editable-relationship-schematic.zip
```

The checker enforces ≤50 files, ≤500KB/file, ≤2MB total, whitelist extensions, LF/UTF-8, no symlink/cache/credential/development path, required synthetic provenance and root frontmatter. `--smoke` executes from an unrelated cwd in a temporary directory and requires real SVG/PDF/PNG plus complete status. ZIP output must be outside the package and is for local portability testing, not submission.

All example content is synthetic. No official score, whiteboard, hidden case, prepared formal answer or formal attempt is included.

## Known limits

Endpoint rays and path coordinates are deterministic; PDFs can include renderer-specific metadata, so byte reproducibility is asserted for SVG, not PDF/PNG. Text fitting is approximate and visual inspection is still required. See `references/method.md` for geometry/scientific limits.
