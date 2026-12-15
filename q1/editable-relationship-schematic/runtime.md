# Q1 runtime and failure contract

## Install/run

The package root is independently copyable and contains only UTF-8 text resources. It uses paths relative to its own scripts and case/spec locations; no development checkout, network, login, external API, Git operation or submission command is used.

Official-style single-case generation after installation as `/skills/weekly-skill`:

```bash
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/graph.json
```

For an exact text edit to a supplied SVG, replace `--spec /app/work/graph.json` with `--edit-spec /app/work/edit.json`. Exactly one mode is required. The Agent creates the chosen spec after reading actual sources; omitted/unreadable specs produce valid blocked JSON and no invented diagram/edit. `--task` defaults to the case sibling, but the explicit official path is preferred. Optional `--font` applies to generation; optional `--dpi` must be 50–1200 and must not conflict with task text.

One process handles one case only. Initialize/save `result.json` early, then use the same out directory for improvements. Do not combine the three official cases into one run.

## Files and state

- `figure.svg`: generated five-layer editable source, or the newly edited existing SVG in edit mode.
- `figure.pdf`, `figure.png`: real current exports only when a renderer succeeds; preexisting figure/export files are removed at case start and export targets again before rendering, so stale artifacts cannot survive a failed rerun or satisfy a silent renderer.
- Generation: `graph.json`, `entities.json`, `relations.json`, `layout_check.json`.
- Edit mode: `original.svg`, `edit_plan.json`, `edit_audit.json`; non-target XML DOM equality and exact text pre/postconditions are recorded.
- `result.json`: required case ID, original contract fields/types, parse, case status, artifacts, sources/evidence, verification, changes, missing information and uncertainty.
- `run_state.json`: canonical typed state before output-contract projection. If an original contract declares `artifact`, `verification` or `missing_information` as a string, only the projected result becomes a JSON string; canonical dict/list state is never overwritten.

Unknown contract fields receive a typed missing placeholder plus an explicit missing-information record, never guessed scientific content. A value that cannot retain the declared type blocks complete. `case_id` and fixed audit keys remain present. `edit_plan`/`edit_audit` contract aliases are filled only in edit mode.

Exit 0 = complete; exit 2 = blocked input/spec/case; exit 3 = incomplete or reviewed partial result. `parse.status` (ok/partial/failed) is separate from `case_status` (complete/incomplete/blocked/failed). Thus an input can parse `ok` while scientific/source/edit validation is blocked or export is incomplete. Rendering a partial SVG never turns a failed check into success.

## Dependencies and verification

Python 3 is the only renderer-generation/edit dependency. Recommended inspection/export tools are `fc-list`, LibreOffice, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext` and Pillow. CairoSVG is an optional fallback, not bundled. Font discovery uses the actual CJK registry and font files; requested substitutions and missing CJK coverage are recorded and block complete. Edit mode does not change font declarations; actual exported PDF fonts are still inspected.

PDF export tries LibreOffice then optional CairoSVG, recording the backend that actually produced the current file. PNG comes from real PDF with `pdftoppm`, then optional direct CairoSVG. PDF magic, payload, single-page parse and fonts are checked. PNG requires at least 1024 bytes, valid magic/IHDR dimensions, aspect ratio and decoded pixel variation; missing Pillow is `needs_review`. Missing `pdffonts` is `needs_review`, never a fabricated embedding pass.

Source verification includes actual SHA-256, exact quotes/table cells, optional text line ranges, existing PDF pages and in-bounds PDF-point/raster-pixel visual regions. Text-backed labels must belong to their own quote/cell, not merely reference an unrelated valid quote. SVG inspection covers all generated labels, whole-line tspans, path coordinates, `data-src`/`data-dst`, explicit direction and terminal markers.

For local fallback tests only, `DIAGRAM_DISABLE_EXPORT=1`, `DIAGRAM_DISABLE_FONTS=1` and `DIAGRAM_DISABLE_PDFFONTS=1` simulate missing dependencies. They are never needed for ordinary cases and are cleared by `check_pack.py --smoke`.

## Package checks and synthetic run

```bash
python3 scripts/check_pack.py
python3 scripts/check_pack.py --smoke
python3 scripts/check_pack.py --zip-out /tmp/editable-relationship-schematic.zip
```

The checker enforces ≤50 files, ≤500KB/file, ≤2MB total, whitelist extensions, LF/UTF-8, no symlink/cache/credential/development path, required synthetic provenance and root frontmatter. The staging directory may be named `skill`; the frontmatter `name` remains the portable skill slug. `--smoke` executes generation from an unrelated cwd and requires real SVG/PDF/PNG plus complete status. ZIP output must be outside the package and is for local portability testing, not submission.

All example content is synthetic. No official score, whiteboard, hidden case, prepared formal answer or formal attempt is included.

## Known limits

Endpoint rays and path coordinates are deterministic; PDFs can include renderer-specific metadata, so byte reproducibility is asserted for generated SVG, not PDF/PNG. Text fitting is approximate and visual inspection is still required. Source-preserving editing supports only exact text/tspan replacement; it does not auto-fit longer labels, edit geometry/attributes, preserve XML bytes, or certify scientific semantics. See `references/method.md`.
