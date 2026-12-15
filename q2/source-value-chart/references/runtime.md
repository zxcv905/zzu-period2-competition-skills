# Runtime and dependencies

Run exactly one case per output directory. The standard invocation is:

```bash
python3 scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output
```

When column selection is ambiguous, inspect the source and provide exact columns:

```bash
python3 scripts/run_case.py \
  --case /input/case.json --task /input/task.md --out /app/output \
  --table /input/source.csv --chart-type bar \
  --x 'Treatment' --y 'Biomass (g)' --series 'Line' \
  --error-column 'Biomass SD (g)'
```

Repeat `--y` to use multiple numeric columns as series. Use `--series` only with one `--y`. `--contract-values` accepts a JSON object for fields that cannot be inferred mechanically; every supplied value must be supported by the actual case material. Unknown or type-incompatible contract fields remain incomplete instead of receiving fabricated values. Contract serialization is applied only to the final result view; internal verification retains canonical lists and objects.

The default raster preview uses 200 dpi. Explicit canvas dimensions and DPI in `task.md` are parsed and verified; `--canvas WIDTHxHEIGHT` and `--dpi N` can provide independently confirmed requirements. A declared aspect ratio is checked against the actual output canvas, including dynamic width changes. EPS/TIFF requests and physical canvas units require the documented source-specific fallback rather than a false `complete` status. Existing SD/SEM/95% CI columns are drawn only after checking meaning and y-column unit compatibility; they are never calculated from raw replicates.

Required baseline: Python 3.10+ and the standard library. Optional readers/exporters are used only when present:

- `openpyxl` for XLSX input; otherwise export the intended sheet as a verified UTF-8 CSV.
- `cairosvg` for direct PDF/PNG export.
- LibreOffice plus `pdftoppm` as the PDF/PNG fallback.
- `fontconfig` (`fc-list`) for runtime font discovery and `pdffonts` for PDF embedding inspection.
- Pillow for non-blank pixel inspection.

No installation, external API, web service or network call is required at case runtime. The submission package contains text resources only; generated SVG/PDF/PNG artifacts belong to the case output directory, not to the package.

The script exits 0 only for a complete result, 3 for a usable partial result with unresolved checks, and 2 for a blocked input/workflow. `result.json` is initialized before data processing and updated after each substantive stage. Known generated artifacts are cleared at the start of a run so a blocked rerun cannot reuse stale files. Do not convert a partial or blocked status to complete without resolving the listed evidence gap.

Reopen and audit the final editable source independently:

```bash
python3 scripts/verify_case.py --out /app/output
```

This writes `svg_verification.json` and exits 0 only when the map/graph, independently reread source cells, current source hashes, editable SVG structure and actual mark/error geometry all agree; it exits 1 on any failed audit and does not rewrite `result.json`. Generation also records these checks in `result.json` and `svg_verification.json`. If `fc-list` is unavailable or a requested font is replaced, font status remains `needs_review` rather than certifying an unknown font.
