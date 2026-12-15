# Q3 runtime and failure contract (second round)

## Install and invoke

This directory is independently copyable. Scripts resolve their own modules and case/spec-relative sources; no development checkout, network, login, external model call, Git operation or platform submission is used. Each process handles exactly one case and writes an honest partial `result.json` early.

New mechanism:

```bash
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/graph.json
```

Source-preserving SVG text edit: use the same command with `--spec /app/work/edit.json`. `--task` defaults to the case sibling. `--font` and `--dpi` are optional; DPI must be 50–1200 and a task conflict blocks completion. `--spec` is mandatory; absent/invalid spec never triggers automatic mechanism generation.

## Files and canonical state

Mechanism mode writes:

- `figure.svg`: deterministic, layered, editable source with biological/encoding data attributes;
- `figure.pdf` and `figure.png`: retained as verified exports only after real inspection;
- `graph.json`: unchanged Agent-authored science and values;
- `entities.json`, `edges.json`: effective display instances/relations including computed styles, without private bookkeeping keys;
- `legend_encoding.json`: generated category/relation/data rows and scale-value audit;
- `layout_check.json`: sources, geometry, domain issues and `effective_spec`;
- `result.json` and `run_state.json`.

Edit mode also writes `edit_audit.json`. Rejected runtime artifacts may remain for debugging but are not listed in `artifact.exports`.

`result.json` preserves `case_id` and mirrors every original `output_contract` key at the root with its declared type. Canonical typed state remains in `run_state.json` even if a contract requests string projections. `type`, `description`, `version` and `required` are not reserved/dropped in a plain field map. Unknown or incompatible fields receive placeholders plus explicit `missing_information`; values are never guessed.

## Status and exit codes

- `parse.status`: `ok` when case/task/spec loaded, `partial` when a later workflow exception occurs after some loading, `failed` when essential JSON/input could not load.
- `case_status:"complete"`: all source/domain/geometry/SVG/font/export/contract checks passed and a real PNG preview exists; exit 0.
- `case_status:"incomplete"`: useful SVG/evidence/exports exist but source, scientific-review, font, renderer or export checks remain; exit 3.
- `case_status:"blocked"`: essential input/spec is absent, no usable artifact can be produced, or an otherwise rendered answer cannot satisfy declared output-contract fields; exit 2.

A placeholder is not a completed value. PDF-only fallback may be useful but is not represented as a complete PNG-preview delivery. Scientific semantic correctness is never certified by literal quotes or geometry alone.

## Dependencies and real export checks

Required generation runtime: Python 3. Recommended tools: `fc-list`, LibreOffice, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext`, Pillow; CairoSVG is an optional fallback. No fonts or binaries are bundled.

Font selection queries the actual runtime registry and CJK coverage. Requested-font substitution or unavailable CJK/font inspection is recorded as blocking review. LibreOffice converts SVG to PDF, with CairoSVG fallback; pdftoppm renders PDF to PNG, with direct CairoSVG fallback. Checks include PDF magic/payload/single page/font embedding, PNG magic/payload/IHDR/dimensions/aspect/decoded nonblank pixels, SVG XML/unique IDs/layers/editable text/path coordinates, relation endpoints/glyphs and generated quantitative samples. Missing `pdffonts` is always `needs_review`, never an assumed pass.

Local dependency-failure hooks (test only): `DIAGRAM_DISABLE_EXPORT=1`, `DIAGRAM_DISABLE_FONTS=1`, `DIAGRAM_DISABLE_PDFFONTS=1`. Smoke testing clears them.

## Package checks and synthetic smoke

```bash
python3 scripts/check_pack.py
python3 scripts/check_pack.py --smoke
python3 scripts/check_pack.py --zip-out /tmp/biological-mechanism-pathway.zip
# At publication time, after adding the real public URL:
python3 scripts/check_pack.py --require-github
```

Checks enforce the file/type/size limits, UTF-8 LF without BOM, no symlinks/caches/credentials/development paths, valid slug frontmatter (independent of install directory name) and synthetic source integrity. ZIP entries use deterministic timestamps and executable script modes. The example is invented solely for local validation; no official case, whiteboard, hidden answer, attempt or score is included.

## Known limits

SVG bytes are deterministic for a fixed spec/font registry; third-party PDF/PNG metadata may differ. Scientific extraction, alias resolution, source-figure interpretation and final semantic review remain native Agent tasks. Text fit and curved collision geometry are approximate. Self-loops, N/C-terminal orientation inference, automatic data imputation and arbitrary SVG structural editing are not implemented; see `references/method.md`.
