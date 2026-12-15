# Common runtime result contract

The canonical one-case entry point is:

```sh
python3 /skills/weekly-skill/scripts/run_case.py \
  --case /input/case.json --task /input/task.md \
  --out /app/output --spec /app/work/deck_spec.json
```

`run.py` is a compatibility wrapper. Each invocation handles one case only and performs no network, login, submission or external API operation.

## Result root

`result.json` is initialized before expensive work and finalized after each safe stopping point. It always includes `case_id`, `parse`, `case_status`, `artifact`, `sources`, `evidence`, `verification`, `change_log`, `missing_information`, and `uncertainty`. Every root key in the input `output_contract` is mirrored and checked against its exemplar/JSON-Schema type. Supply additional source-grounded values explicitly in `deck_spec.result_fields`; engine-owned fields cannot be overridden. An unmapped or wrongly typed additional key retains its required neutral type and gets an explicit missing-information reason rather than invented semantic content.

Statuses are separate:

- `parse.status`: `ok`, `partial`, or `failed` for case/spec input reading;
- `case_status`: `complete`, `incomplete`, `blocked`, or `failed` for task completion.

`complete` requires all checks and actual exports. Missing mandatory input generally blocks; unsupported edits, overflow or unavailable renderers produce incomplete/failed partial results with their precise reason. Exceptions still leave valid JSON whenever the output directory is usable.

## Runtime artifacts

- `deck.pptx`: native OOXML text/placeholders/images and editable notes; never a page-image impersonation.
- `deck.pdf`: only when actual LibreOffice export succeeds.
- `page-NN.png`: only from actual `pdftoppm`, `pdftocairo` or PyMuPDF rendering of the exported PDF; each file is decoded, dimension-checked and sampled for nonblank pixels.
- `outline.json`, `pages.json`, `fit_report.json`: Agent-authored content and measured font-fit history.
- `layout_map.before.json`, `layout_map.json`, `template.json`: source hash and before/after layout indices, placeholders, theme and inheritance records.
- `inspection.json`: OOXML parse, native text, notes, relationship, slide-layout and media readback.
- `render_report.json`: LibreOffice, page count, pdffonts embedding and PNG inspections.
- Q7 also emits `before.pptx` for edited cases and `diff.json`; Q8 emits `audience.json`, `qa.json`, `tradeoffs.md`; Q9 exposes the final layout map in `artifact`.

`artifact.editable_source`, `exports`, and `preview` contain output-relative paths. Supporting files are named in the same object. `sources` and `evidence` keep exact locators and extraction method. `verification` is a list of `{check,result,detail}` records, not a self-awarded score. `change_log` records modifications and reasons. Uncertainties include extraction and scientific-review limitations; no platform comparison or benchmark result is asserted.

A renderer-less environment can still deliver a genuine editable PPTX, but PDF/PNG checks fail and status is not complete. No fake PDF, placeholder PNG or blank replacement template is generated.
