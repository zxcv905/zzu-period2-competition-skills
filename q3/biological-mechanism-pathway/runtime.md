# Q3 runtime and failure contract

## Install/run

This package is independently copyable and self-contained. Scripts use their own directory plus case/spec-relative sources, never a development absolute path. Runtime performs no network, login, external model call, Git operation or formal submission.

```bash
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/graph.json
```

The case Agent first reads original material and writes graph.json with biological entities, compartments, directions and evidence. `--spec` is required; absent/invalid spec produces blocked/incomplete JSON, not an inferred pathway. `--task` defaults to the case sibling. `--font` and `--dpi` are optional; DPI is 50–1200 and task conflicts are errors. Each process handles exactly one case and saves partial result early.

## Files and state

`figure.svg` is deterministic layered editable source. Real `figure.pdf` and `figure.png` are retained when verified. `graph.json`, `entities.json`, `edges.json`, `legend_encoding.json` and `layout_check.json` preserve the Agent graph and mechanical audit.

`result.json` includes case_id, every original output-contract field/declared type, parse, case_status, artifact, sources/evidence, verification, change_log, missing_information and uncertainty. `run_state.json` preserves canonical dict/list/scalar types before pure contract projection. String-typed contract fields do not corrupt the canonical artifact or lists.

Unknown contract values are not guessed. They get missing placeholders and reasons, blocking complete. Exit 0 means all checks complete; exit 2 is blocked input/spec; exit 3 is incomplete/reviewed partial. Parse status and case completion are independent. A diagram may exist while scientific/source/domain checks remain incomplete.

## Dependencies and verification

Required generation runtime: Python 3. Recommended: `fc-list`, LibreOffice, `pdftoppm`, `pdfinfo`, `pdffonts`, `pdftotext`, Pillow; optional CairoSVG fallback. No binaries/fonts are bundled.

Font selection queries the real CJK registry. Missing requested fonts, substitutions or missing CJK support are logged and blocking. LibreOffice converts SVG to real PDF with CairoSVG fallback; pdftoppm renders the PDF to PNG with direct CairoSVG fallback. Checks cover PDF magic/payload/page parse/font embedding, PNG magic/nonempty payload/IHDR dimensions/aspect/decoded nonblank pixels, SVG XML/IDs/layers/editable text/path coordinates, biological types, direction and compartments.

Missing pdffonts is always `needs_review`, not an assumed pass. `DIAGRAM_DISABLE_EXPORT=1`, `DIAGRAM_DISABLE_FONTS=1`, `DIAGRAM_DISABLE_PDFFONTS=1` are local dependency-failure test hooks only. Smoke testing clears them.

## Package checks and synthetic run

```bash
python3 scripts/check_pack.py
python3 scripts/check_pack.py --smoke
python3 scripts/check_pack.py --zip-out /tmp/biological-mechanism-pathway.zip
```

Static checks enforce file/type/size/line-ending/frontmatter/source-hash limits, no symlinks/caches/credentials/development paths. Smoke runs the synthetic Chinese case from an unrelated cwd in temporary storage and demands real SVG/PDF/PNG and complete status. ZIP is a local independence test artifact, not a formal submission.

The example is invented solely for local validation. No hidden tests, whiteboard, formal answer, platform result or claimed official score is included.

## Known limits

SVG byte output is deterministic for a fixed spec/font selection; renderer-generated PDF/PNG metadata is not guaranteed byte-identical. Scientific alias resolution and figure interpretation remain manual/Agent tasks. Curved-outline collision/text bounds are approximate; inspect the preview. See `references/method.md`.
