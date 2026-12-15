# Q5 runtime and failure contract

## Install/run

The package is independently copyable and reads only its own scripts plus runtime case/spec sources. It performs no network/login/external API/Git operation or formal submission.

```bash
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/graph.json
```

The Agent first reads the actual study and writes problem/method/result/conclusion panels and source evidence. Missing/invalid `--spec` writes blocked/incomplete JSON rather than an automatic graphical abstract. `--task` defaults to case-directory task.md. Optional `--font` and `--dpi` are available; default Q5 DPI is 300, allowed range is 50–1200, and task conflicts fail. One process handles one case and saves partial result early.

## Files and state

- `graphical_abstract.svg`: repeatable editable vector source.
- `graphical_abstract.pdf`, `graphical_abstract.png`: real verified exports.
- `preview_gray.png`: decoded grayscale preview when Pillow is available.
- `graph.json`, `panels.json`, `encodings.json`, `layout_check.json`: canonical spec, ordered panels, mappings and detailed checks.
- `result.json`: case_id, original contract fields/types, parse, case_status, artifact, sources/evidence, verification, change_log, missing_information and uncertainty.
- `run_state.json`: canonical state before pure projection. String-typed contracts do not change canonical artifact/list types; unknown fields remain explicitly missing.

Exit 0 = complete; 2 = blocked input/spec; 3 = incomplete/needs review. Parse status and case status are separate. Panel-role, reading-order, evidence, geometry, contract, font or export issues prevent complete even if a preview exists.

## Dependencies and verification

Python 3 is required. Recommended tools are `fc-list`, LibreOffice, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext` and Pillow; CairoSVG is optional. Fonts/renderers are runtime discoveries, not bundled binaries.

Real export tries LibreOffice then CairoSVG for PDF and pdftoppm then CairoSVG for PNG. Validation covers PDF magic/nonempty payload/single-page parse/font embedding, PNG magic/IHDR dimensions/aspect/nonempty bytes/decoded pixel variation, decoded single-channel nonblank grayscale output, four panel roles, visible number badges, row-major reading order, forward cross-panel information arrows, minimum 7-pt text and source IDs. Numeric labels require verified text/table values (visual-only sources need a separate `value_source`). Category grayscale encoding requires redundant shapes or 0.12 relative-luminance separation; scientific readability still requires Agent inspection.

Missing pdffonts/renderer needs review rather than fabricated success. `DIAGRAM_DISABLE_EXPORT=1`, `DIAGRAM_DISABLE_FONTS=1`, `DIAGRAM_DISABLE_PDFFONTS=1` are synthetic dependency-failure hooks only and are cleared for smoke runs.

## Package checks and synthetic run

```bash
python3 scripts/check_pack.py
python3 scripts/check_pack.py --smoke
python3 scripts/check_pack.py --zip-out /tmp/graphical-abstract.zip
```

Static validation enforces file whitelist/count/size/UTF-8 LF/frontmatter/source hashes, no symlink/cache/credentials/development paths. Smoke runs the synthetic Chinese four-panel case in an unrelated cwd/temp output and requires real SVG/PDF/PNG/grayscale plus complete status. ZIP is for local independence tests, not submission.

The example is synthetic, with no official case, hidden data, whiteboard, prepared answer or official-score claim.

## Known limits

SVG bytes are deterministic under the same spec/font discovery; PDF/PNG renderer metadata is not promised reproducible. Text metrics and curved collision outlines are approximate, and grayscale contrast still requires Agent inspection. See `references/method.md`.
