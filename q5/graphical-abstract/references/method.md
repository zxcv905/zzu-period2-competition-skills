# Graphical-abstract source-constrained graph method (Q5)

## Scientific responsibility

The case Agent reads the paper/materials and chooses what the study actually supports. The renderer cannot derive a problem/method/result/conclusion from headings or labels, invent a quantitative result, or certify visual aesthetics. Preserve source values and uncertainties; a real export or exact quote is not a substitute for study-level judgment.

## Four-panel model

Use `domain:q5`, `schema_version:source-constrained-graph/1.0`, `canvas`, sourced title/sources/nodes/edges/annotations/legend, and exactly four role-bearing regions:

```json
{"id":"problem_panel","label":"Source wording","panel_role":"problem",
 "reading_order":1,"x":40,"y":90,"width":540,"height":300,
 "source":{"source_id":"paper","type":"text_quote","page":1,"quote":"Exact evidence"}}
```

Required roles are exactly one each of `problem`, `method`, `result`, `conclusion`. `reading_order` values must be unique integers 1,2,3,4 assigned in that role order. Each panel needs at least one node whose `parent` is the panel and whose bounding box is fully contained. Do not overload a panel with a second scientific role.

Panel centers must follow row-major visible order: the next panel is farther right on the same row, or on a lower row. The conventional four-panel layout is problem top-left → method top-right → result bottom-left → conclusion bottom-right; single-row and other strictly row-major paths are also possible. Number badges are derived from explicit reading order and attached to each panel source, not inferred from pixels.

Nodes have stable IDs, labels, exact legend `category`, rectangle/rounded/ellipse/diamond geometry and evidence. Cross-panel edges need `cross_region:true`; sourced `sequence` edges can reinforce reading order. Straight, orthogonal and explicit waypoint routes must avoid unrelated nodes and one another.

## Evidence and encodings

Register each source `{id,path,sha256}`. Every title, panel, node, edge, annotation, legend and item has a locator:

- `text_quote`: original `quote`, optional positive `page`, and optional positive 1-based `line` for plain text. Matching is exact UTF-8; a declared line must contain the quote. PDFs use page extraction and line-wrap whitespace normalization only for matching.
- `table_cell`: 1-based data `row`, exact CSV `column`, original `value`. Displayed values must come from the Agent's source-backed graph, not a calculation added by the renderer.
- `visual_region`: positive `page`, positive-size bbox `[x,y,width,height]`; source identity and locator validity are mechanical, while the Agent interprets the visual content.
- `editable_source`: original `element_id` with path/hash.

Every displayed Q5 numeric token must occur in a verified `text_quote` or `table_cell`. A `visual_region` alone cannot certify numeric transcription: add a separate `value_source` locator for the numbers, while retaining the visual locator for the element itself. This is a source-binding check, not statistical or scientific validation.

Each legend item maps `element_type:node` to an exact `node.category`, or `element_type:edge` to an exact `edge.kind`. Every used category/kind is covered once; missing, duplicate and unused mappings fail. One node category cannot silently mix shape/fill/stroke encodings; split it into sourced categories when distinct visual meanings are intended. `encodings.json` records these mappings and element counts. Any color/number/unit meaning is supplied by the Agent and evidence, never inferred from palette or labels.

## Rendering and Q5 checks

Default raster DPI is 300. SVG pixels convert to PNG dimensions at dpi/96, and actual dimensions are reported with a small documented PDF-point rounding tolerance; no silent resampling is used to hide a bad render. Task DPI conflicts are errors. PDF fonts are checked with `pdffonts`; lack of the tool means `needs_review`.

Q5 additionally emits a real single-channel `preview_gray.png` from the decoded PNG when Pillow is available. Distinct node categories must use different shapes or, when shapes match, an absolute WCAG relative-luminance difference of at least 0.12. Cross-panel `sequence` arrows must advance exactly one problem→method→result→conclusion step, and all print text must be at least 7 pt (9.333… SVG px at 96 px/inch). These mechanical checks do not replace Agent inspection of the actual grayscale/color previews or scientific readability.

All generic checks apply: unique IDs/references, canvas and parent containment, node/sibling-panel overlap, non-endpoint edge penetration, edge crossing, text overflow, exact boundary endpoints, path-coordinate consistency, legend collision/coverage and editable text. Layers are `regions`, `nodes`, `edges`, `labels`, `legend`. Text is `<text>` with one whole source line per `<tspan>` and explicit newlines only.

`panels.json` is sorted by explicit reading order; `encodings.json`, `layout_check.json`, evidence and sources support independent audit. No official result or benchmark answer is embedded in the package.

## Limits

The kernel is a four-panel structural validator and vector/polyline renderer, not an automatic summarizer, chart/statistics engine, full design optimizer or complete grayscale readability proof. No self-loop routing, automatic panel synthesis or automatic scientific extraction is included. Text fit is approximate and ellipse/rounded collision polygons approximate curved outlines; endpoint rays are analytic. Final scientific and visual judgments remain with the case Agent.
