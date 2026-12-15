# Apparatus/route source-constrained graph method (Q4)

## Scientific responsibility

The case Agent reads actual assembly descriptions, apparatus lists and procedures. The kernel never invents a pipe, supplies an inlet/outlet, infers a medium from a label, reorders a method, or creates operating conditions. Mechanical checks validate only the supplied graph and evidence.

## Nodes, parts and steps

Root uses `domain:q4` and `schema_version:source-constrained-graph/1.0`, plus canvas/title/sources/regions/nodes/edges/annotations/legend. Q4 entity types are `part`, `step`, `material`, `energy`, `information`, `stage`, `milestone`, `waste`, `other`; see `scripts/domain.json`.

A part has `entity_type:part`, rectangle/rounded geometry and explicit interfaces:

```json
{"id":"pump","label":"Exact part name","category":"part","entity_type":"part",
 "shape":"rounded","x":300,"y":160,"width":160,"height":80,
 "interfaces":[
   {"id":"pump_in","side":"left","offset":0.5,"source":{"source_id":"methods","type":"text_quote","quote":"Exact inlet evidence"}},
   {"id":"pump_out","side":"right","offset":0.5,"source":{"source_id":"methods","type":"text_quote","quote":"Exact outlet evidence"}}
 ],
 "source":{"source_id":"methods","type":"text_quote","quote":"Exact part evidence"}}
```

`side` is left/right/top/bottom and `offset` is numeric 0–1 along that side. Interface circles carry the exact interface ID in SVG. A part must touch at least one edge or explicitly carry `standalone:true`; that flag is an Agent/source decision, not automatic orphan suppression.

A step has `entity_type:step` and positive integer `step_no`. When steps are used, numbers must be unique and continuous 1..N. The visible numeric prefix is rendered from `step_no`; a contradictory numeric prefix in the authored label is a blocking `q4_step_label` issue, and an unprefixed label receives the canonical number. A forward directed `sequence` edge must connect step nodes and increase step number. Use sourced `feedback` for a return rather than reversing or duplicating sequence numbers.

## Pipes and direction

Material/energy/information transfer is an edge with `kind:flow` (or `transport` where appropriate), `direction:directed`, nonempty exact `medium`, `src_interface`, and `dst_interface`:

```json
{"id":"feed_pipe","src":"tank","dst":"pump","kind":"flow",
 "direction":"directed","medium":"Exact source medium",
 "src_interface":"tank_out","dst_interface":"pump_in",
 "route":"orthogonal","orientation":"horizontal","cross_region":false,
 "source":{"source_id":"methods","type":"text_quote","quote":"Exact source-to-destination sentence"}}
```

The source interface is the material origin and the target interface is its destination. Both must exist; a listed interface name elsewhere does not close a pipe. Straight, orthogonal and explicit waypoint paths are geometrically trimmed to the actual ports/boundaries. Non-endpoint part penetration and edge crossing are blocking failures.

Other supported relations are activation, inhibition, bind, modify, sequence, association and feedback, each with distinct endpoints/line styles. Unknown kinds never default to flow. The legend has one item for every used `node.category` and `edge.kind`, no missing or unused mappings. Consistent shape/fill/stroke encoding is required within each node category; inconsistent hidden encodings are blocking issues.

## Sources and containment

Register `{id,path,sha256}` for each real source. Every title, region, part, step, interface, pipe, annotation, legend and item has a source locator:

- `text_quote`: exact `quote` plus a positive 1-based `line` for plain text/Markdown, or a positive `page` for PDF. The quote must occur on that declared line/page; PDF page text is extracted with `pdftotext` and may be whitespace-normalized only for matching.
- `table_cell`: 1-based data `row`, exact CSV `column`, verbatim `value`.
- `visual_region`: positive `page` and `[x,y,width,height]`; pixels remain Agent-interpreted.
- `editable_source`: original `element_id` and source path/hash.

Regions/nodes use top-left bounding-box x/y and positive width/height. Parent containment is exact with 0.01px tolerance. Edges across different direct parents need `cross_region:true`; same-parent true flags fail.

## Layers, outputs and checks

SVG shapes use the supplied IDs and layers `regions`, `nodes`, `edges`, `labels`, `legend`. Text is editable `<text>/<tspan>` split only at explicit newlines, never into word fragments. `parts.json`, `pipes.json`, `steps.json` project the same canonical spec; they are not independently inferred lists.

Blocking checks cover source hashes/locators, unique IDs, references, interface closure, unconnected parts, sequence numbering/order, material media/direction, parent/canvas bounds, node/edge geometry, text overflow, legend coverage/collision, SVG path equality, real export dimensions/magic/nonblank pixels and PDF fonts.

## Limits

This is an editable schematic kernel, not CAD, fluid engineering or a protocol safety checker. It does not assess whether an apparatus is plausible or safe. Arc corners and ellipse collision polygons are approximations; port and path endpoints are exact on the declared model. Text fit is metric-based. Self-loops are rejected, and no automated detailed instrument icon library is included.
