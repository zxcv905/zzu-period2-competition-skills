# Biological source-constrained graph method (Q3)

## Scientific responsibility

The case Agent must inspect original biological text, tables and figures. The kernel does not infer a mechanism from gene/protein-looking labels, synonyms or colors. Preserve source names and uncertainty; gene/protein normalization, receptor placement and all causal/transport judgments stay with the Agent. Literal quote and geometry passes are necessary audit checks, not biological validation.

## Graph schema

Use `schema_version: source-constrained-graph/1.0`, `domain: q3`, `canvas`, sourced `title`, `sources`, `regions`, `nodes`, `edges`, `annotations`, and `legend`.

Regions model compartments or nested groups: `{id,label,x,y,width,height,parent?,source}`. Nodes and child regions must be completely contained by a declared parent. An edge crossing different direct parent regions requires `cross_region:true`; within one parent it must not be true.

A biological node requires:

```json
{"id":"kinase_1","label":"Exact source name","category":"protein",
 "entity_type":"protein","shape":"ellipse","x":100,"y":300,
 "width":180,"height":70,"parent":"cytoplasm",
 "source":{"source_id":"paper","type":"text_quote","page":4,"quote":"Exact evidence sentence"}}
```

Allowed Q3 `entity_type` values are exactly those in `scripts/domain.json`: `gene`, `protein`, `complex`, `cell`, `cell_type`, `compartment`, `receptor`, `ligand`, `small_molecule`, `rna`, `other`. `other` is an explicit Agent decision requiring evidence, not an inference fallback. `category` is the exact visual legend class; multiple states of one protein may share a category but need distinct stable IDs and locations.

Every Q3 edge requires `kind`, `src`, `dst`, explicit `direction`, boolean `cross_region` and source. Activation, inhibition, modification and transport must be `directed`; a reverse or mutual arrow is never silently supplied. A transport may be intracompartmental only when explicitly marked so; cross-compartment flags still have to match actual parent regions.

Visual grammar: activation=solid arrow; inhibition=perpendicular target T; bind=circle endpoints, undirected/bidirectional; modify=dash-dot diamond; transport=thick dashed arrow; association=dotted squares; feedback=dash-dot return arrow; flow/sequence are also available only when biologically appropriate and sourced. The legend maps each `node.category` and `edge.kind` exactly once, with unused and missing mappings both rejected. Reusing a node category with inconsistent shape/fill/stroke encoding also fails; use separately sourced categories rather than an undocumented visual channel.

## Source locators

`sources` is an array of `{id,path,sha256}`. Relative paths resolve against case first, then spec directory. Every title/region/node/edge/annotation/legend/item/interface carries a locator:

- `text_quote`: verbatim `quote` and optional positive `page`. Text is exact matched. PDF uses `pdftotext`, optionally limited to the page; whitespace-normalized matching handles PDF line wraps without altering the stored quote.
- `table_cell`: 1-based data `row`, exact CSV `column`, verbatim `value`.
- `visual_region`: positive `page` and positive-size `[x,y,width,height]` bbox. The kernel checks source hash and locator shape; it cannot decide the scientific meaning of pixels.
- `editable_source`: original `element_id` plus the source file/hash.

Evidence copies source strings unchanged and records resolved path, actual hash and match result. Do not add a number/p-value/timepoint merely because it appears in a style or a different source row.

## Geometry and editability

Node shapes: `rectangle`, `rounded`, `ellipse`, `diamond`; x/y are bounding-box top-left. Use `straight`, `orthogonal` (`orientation:horizontal|vertical`, optional `mid`) or `explicit` nonempty `waypoints`. Endpoints are calculated by ray-to-shape intersections (or exact declared interfaces), not by connecting centers. T-bar geometry is perpendicular to the target segment. All rendered `path d` coordinates are read back and checked.

Q3 graphs normally use compartment bands and orthogonal transport routes, but no band position is inferred. Parent failures, sibling-region or node overlap, non-endpoint penetration, edge intersections, false/missing cross-region flags, text overflow, legend obstruction and unknown relation/entity types all prevent completion.

SVG uses layers `regions`, `nodes`, `edges`, `labels`, `legend`; biological shapes carry their supplied IDs. Labels remain unsplit `<text>` with a whole original line per `<tspan>`; explicit newlines only. Gene italics require explicit `italic:true`, never name-format guessing.

## Q3 runtime intermediates

`entities.json` and `edges.json` are exact projections of the Agent graph. `legend_encoding.json` records category/kind mappings and counts. `layout_check.json` contains detailed domain and geometry failures. These are audit views, not a second science generator.

## Limits

No automated alias resolution, receptor membrane orientation analysis, transmembrane bilayer drawing primitive, statistical encoding or self-loop routing is provided. Text metrics are approximate; rounded/ellipse collision checks use fine polygons while endpoint rays are analytic. The Agent must still inspect the paper and preview. No scientific claim is guaranteed by a complete export status.
