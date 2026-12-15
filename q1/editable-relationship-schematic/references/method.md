# Source-constrained graph method (Q1)

## Responsibility boundary

The case Agent reads the original sources and decides the science. This kernel validates and renders that decision; it never extracts nouns, infers an edge from labels, supplies a category, computes statistics or manufactures a missing spec. A successful literal quote match is only provenance evidence, not scientific validation.

## Canonical `graph.json`

Root fields are `schema_version: source-constrained-graph/1.0`, `domain: q1`, `canvas`, `title`, `sources`, `regions`, `nodes`, `edges`, `annotations`, `legend` and optional `font_family`.

- Canvas: `{width, height, background, dpi}` in SVG pixels; positive dimensions 100–10000. Raster dimensions are computed at `SVG px × dpi / 96` with a recorded PDF-point rounding tolerance.
- Title: `{id, text, source, font_size?}`; optional `x/y/width/height/align` control layout.
- Region: `{id, label, x, y, width, height, parent?, source}`. Child regions and nodes with a parent must fit completely inside it. Sibling regions may not overlap.
- Node: `{id, label, category, shape, x, y, width, height, parent?, source}`. Shapes are `rectangle`, `rounded`, `ellipse`, `diamond`; x/y are the top-left of the bounding box. Styling (`fill`, `stroke`, `radius`, `font_size`, etc.) is optional.
- Edge: `{id, src, dst, kind, direction, route, cross_region, source}` plus optional `label`, `waypoints`, `orientation`, `mid`, `src_interface` and `dst_interface`. Node `src`/`dst` references and all IDs must be unique and closed.
- Annotation: `{id, text, x, y, width, height, parent?, box?, source}`. Explicit newline characters create readable tspans; arbitrary word fragments are never emitted.
- Legend: `{id, title, x, y, width, height?, source, items}`. Each item is `{id, element_type: node|edge, category, label, source}`: a node category equals `node.category`; an edge category equals `edge.kind`. Every used category/kind needs exactly one used item; extra unused items are also errors. A reused node category must use one consistent shape/fill/stroke/stroke-width encoding; otherwise split it into separately sourced legend categories.

There is no automatic layout or scientific default. Style defaults are visual only. Source strings, label capitalization, whitespace inside labels and table values are not normalized in output.

## Evidence model

Register sources once:

```json
{"id":"paper","path":"materials/paper.pdf","sha256":"64-lowercase-hex-digits"}
```

Relative paths resolve from the case directory first and then the graph-spec directory. Every element has `source.source_id` and one locator:

| `source.type` | Required fields | Mechanical check |
|---|---|---|
| `text_quote` | `quote`, optional positive `page`, optional positive `line`/`line_end` | Exact match in UTF-8 text; optional line ranges are checked against the extracted page/text. PDF uses `pdftotext` and allows whitespace-normalized line-wrap matching while preserving the quote verbatim |
| `table_cell` | `row` (1-based data row), `column`, `value` | Exact CSV cell value and header |
| `visual_region` | positive `page`, `bbox:[x,y,width,height]` | Source/hash, page/frame and in-bounds region. PDF bbox units are PDF points and page dimensions come from `pdfinfo -box`; raster bbox units are pixels in the declared frame. The Agent still interprets the figure |
| `editable_source` | `element_id` | Editable source path/hash plus the original element ID |

Missing files/hashes, mismatched cells/quotes or unverifiable semantics cannot be hidden by rendering. Path, page/line/cell/region and actual hash are copied to `result.json` sources/evidence. For text-backed titles, regions, nodes, annotations and legend labels, the label must also occur in its own located quote after case/whitespace-normalized comparison; table-backed labels must exactly match the located cell. Output strings remain verbatim. Visual/editable locators cannot mechanically certify label semantics and still need Agent review.

## Source-preserving `edit.json`

Use this branch only for a requested exact text change to a supplied SVG; do not redraw it. Root fields are `schema_version: source-preserving-svg-edit/1.0`, `domain: q1`, `original_source_id`, `sources`, `operations` and optional `dpi`. Register the original SVG and every instruction/source with actual SHA-256.

Each operation is `{id,target_element_id,old_text,new_text,source}`. The target must be an existing unique SVG `<text>` or `<tspan>` ID. Its original `itertext()` must equal `old_text` exactly, and `new_text` must occur in its own source quote or exactly match its source table cell. All operations and sources must pass before any mutation. Only leaf text or unidentified leaf tspan children are supported; nested/identified children, attribute edits, geometry edits, DTD/entities and duplicate source IDs are refused rather than approximated.

The engine writes `original.svg`, `edit_plan.json`, `edit_audit.json`, a newly serialized `figure.svg` and fresh PDF/PNG. The audit compares the namespace-aware XML DOM with only approved target subtrees masked, plus ordered non-target IDs; this is a semantic non-target preservation check, not a byte-identity claim. Complex CSS/renderer support, layout fit and scientific meaning still require preview review.

## Relationship grammar

| kind | Visual grammar | Direction rule |
|---|---|---|
| activation | solid blue, filled arrow | usually `directed` |
| inhibition | solid red, perpendicular T at target | usually `directed` |
| bind | purple with circular endpoints | `undirected` or `bidirectional` |
| modify | green dash-dot, diamond endpoint | directed scientific modification |
| transport | thick teal dashed arrow | directed source-to-destination |
| flow | thick orange solid arrow | directed material/energy flow |
| sequence | dark dashed open arrow | directed step/reading order |
| association | gray dotted with square endpoints | `undirected` or `bidirectional` |
| feedback | magenta long dash-dot arrow | directed source-to-upstream target |

`directed`, `bidirectional` and `undirected` must be explicit; unsupported kind/direction combinations fail rather than defaulting to activation. The same kind uses the same legend appearance. Arrow tips and both polyline ends lie on boundaries, never at node centers.

## Routes and geometry

- `straight`: center-to-center geometry trimmed at both shape boundaries.
- `orthogonal`: set `orientation: horizontal` (first segment horizontal) or `vertical`; optional numeric `mid` chooses the middle coordinate. Consecutive duplicate points are removed.
- `explicit`: supply nonempty `waypoints: [{x,y},...]` in travel order. Waypoints inside endpoint shapes fail.

Source and target interfaces, when present, replace ray endpoints with exact side/offset points. Analytic ray/binary intersection supports all four node shapes; interface points and path `d` use the same coordinates. `layout_check.json` records points, endpoint errors and label boxes.

Blocking checks include unique IDs, dangling refs, canvas bounds, parent cycles/containment, node and sibling-region overlap, non-endpoint node penetration, edge crossings/overlap, cross-parent edges without `cross_region:true` or false flags within the same parent, text overflow, legend collisions and unused/missing legend mappings. Real SVG path `d` is reparsed and compared to computed geometry.

## Q1-specific validation

Q1 requires at least one node and one explicit relation but does not impose biological or apparatus entity types. It is the generic structural branch: containment, hierarchy, cross-region relations, categories, topology and evidence are checked without pretending to certify their scientific meaning.

## Limits

Text overflow is a font-metric estimate, not a full SVG browser layout engine. Ellipse/rounded collision outlines use polygon approximations, while endpoint calculations are analytic. Self-loops are rejected; use two distinct source-state nodes or another tool. The exporter is SVG/PDF/PNG, not draw.io. Source-preserving edit is intentionally text-only and does not auto-fit a longer replacement or rewrite arrows/attributes. No semantic fact can be marked correct merely because this file's checks pass.
