# Source-constrained biological graph and edit method (Q3, second round)

## Scientific responsibility

The case Agent must inspect actual biological text, tables and figures. The kernel does not extract a pathway from names, infer aliases, reverse an arrow, choose a compartment or invent a number. Literal locators and geometry are audit checks, not biological validation. Preserve uncertainty in the graph and `result.json`.

## 1. New graph: `source-constrained-graph/2.0`

Required top-level fields are `schema_version`, `domain:"q3"`, `canvas`, sourced `title`, `sources`, `regions`, `nodes`, `edges`, `annotations`, `encodings` and a sourced `legend` canvas. The input object is copied unchanged to output `graph.json`; computed display geometry/styles are recorded separately in `layout_check.json.effective_spec`.

### Regions and entity/display instances

Regions are compartments or nested groups:

```json
{"id":"membrane","label":"cell membrane","region_type":"membrane",
 "x":40,"y":230,"width":1320,"height":90,"parent":null,
 "source":{"source_id":"paper","type":"text_quote","page":4,"quote":"exact source words"}}
```

Allowed `region_type` values are listed in `scripts/domain.json`. Ordinary child regions/nodes must be contained by their declared parent; sibling regions may not overlap. An edge whose endpoints have different **direct** parents requires `cross_region:true`, including a child compartment to its outer compartment.

Every biological display node requires:

```json
{"id":"tf_nuclear_instance","entity_id":"entity:TF","canonical_name":"Exact source name",
 "label":"Exact source name (nuclear)","state":"nuclear","category":"protein",
 "entity_type":"protein","shape":"ellipse","x":200,"y":680,"width":200,"height":70,
 "parent":"nucleus","source":{"source_id":"paper","type":"text_quote","page":4,"quote":"exact source words"}}
```

- `id` identifies the display instance; `entity_id` identifies the biological entity. Reused `entity_id` instances must retain entity type/canonical name and have distinct explicit state/parent pairs. Different entity IDs may share a name; never merge them by spelling.
- Allowed `entity_type`: gene, protein, complex, cell, cell_type, receptor, ligand, small_molecule, rna, other. A compartment is a region, not a node. `other` is an explicit sourced Agent decision.
- Gene instances require explicit `italic:true`; other types may not use that grammar. No italics or type is inferred from capitalization.
- A complex requires `complex_members:[{"entity_id":"entity:A","stoichiometry":1}, ...]` with total stoichiometry at least two. Members need not all be drawn, but their identities and the complex claim need source support.
- `membrane_span:true` is permitted only with a `region_type:"membrane"` parent. The node must extend strictly above and below the membrane band while remaining within its lateral boundaries. A membrane-associated but non-spanning node remains ordinarily contained and omits this flag.

### Five relation grammars

| `kind` | Required semantics | Rendered grammar |
|---|---|---|
| activation | `direction:"directed"`; src activates dst | solid filled target arrow |
| inhibition | directed src inhibits dst | solid perpendicular target T-bar |
| bind | `direction:"undirected"`; no causal direction | solid line with circular open ends |
| modify | directed plus non-empty `modification` qualifier | dash-dot target arrow plus editable qualifier label |
| transport | directed plus cargo/scope/from/to fields below | thick dashed open target arrow |

All edges need stable `id`, `src`, `dst`, `kind`, `direction`, boolean `cross_region`, route and source. Q3 rejects other relation kinds rather than silently substituting association/flow. A sourced feedback loop uses the appropriate biological kind and an explicit non-degenerate route; self-edges are rejected.

Transport connects source and target display instances of the same entity and adds:

```json
{"kind":"transport","transported_entity_id":"entity:TF",
 "transport_scope":"intercompartmental","from_region":"cytoplasm","to_region":"nucleus",
 "src":"tf_cytoplasmic_instance","dst":"tf_nuclear_instance",
 "direction":"directed","cross_region":true}
```

`from_region`/`to_region` must equal the source/target instance parents. `intercompartmental` requires different parents; `intracompartmental` requires the same parent. A carrier-mediated claim should be represented separately by sourced binding/regulation relations, not by erasing cargo identity.

Routes are `straight`, `orthogonal` (`orientation:horizontal|vertical`, optional `mid`) or `explicit` with non-empty waypoints. Endpoints are shape-boundary/interface intersections, not node centers. Paths, endpoint penetration, non-endpoint collisions, crossings, text overflow and legend obstruction are checked.

## 2. One encoding table generates the legend

Do not maintain a separate handwritten legend. `legend` supplies only `{id,title,x,y,width,source}`; rows follow first use of actual node categories, edge kinds and quantitative encodings. A legacy `legend.items` draft is accepted only when no top-level `encodings` exists, and is first projected into that table.

Categorical examples:

```json
{"id":"enc:protein","channel":"category","category":"protein","label":"Protein","source":{}}
{"id":"enc:activation","channel":"relation","category":"activation","label":"Activation","source":{}}
```

Every used category/kind needs exactly one corresponding encoding; missing, duplicate and unused encodings fail. Node category samples retain the base shape/style; relation samples use the actual relation grammar.

Quantitative encodings support `fill`, `size` and `stroke_width`:

```json
{"id":"enc:abundance-fill","channel":"fill","field":"abundance",
 "applies_to":["protein"],"label":"Protein abundance","unit":"TPM",
 "domain":[0,10],"range":["#ffffff","#2166ac"],"source":{}}
```

- `size` range contains positive scale multipliers and uses `base_width`/`base_height` (or initial width/height). Scaling preserves the declared node center. `stroke_width` range is in pixels; fill uses two six-digit hex colors with linear RGB interpolation.
- Target elements carry `values:{"abundance":7.5}` and `value_sources:{"abundance":<locator>}`. Each encoded value receives its own evidence record; a text/table locator must contain the same numeric value.
- `applies_to` must explicitly select node categories **or** edge kinds. Domain values must be finite and increasing. Out-of-domain values fail without clamping; missing values retain base style, are marked `missing_unencoded` and block completion with review status. No imputation or silent range extension occurs.
- `legend_encoding.json` records generated category/relation rows and every data scale/value/computed result. SVG readback compares actual fills, sizes, stroke widths, samples and editable legend text with this audit.

## 3. Source registry and evidence

`sources` entries are `{id,path,sha256,version?}`; relative paths resolve against the case directory first, then the spec directory. Every title/region/node/edge/annotation/encoding/legend/interface has one locator:

- `text_quote`: verbatim `quote`; PDF accepts positive `page` and whitespace-normalized line wraps. Plain text accepts positive 1-based `line`; the returned verification records actual start/end lines. A declared wrong line fails even if the same words occur earlier.
- `table_cell`: 1-based data `row`, exact CSV `column`, verbatim string `value`.
- `visual_region`: positive `page` and positive-size `[x,y,width,height]`; raster frame count and bounds are checked. Pixel interpretation remains native scientific review.
- `editable_source`: original SVG `element_id` plus verified source hash and actual ID existence.

## 4. Source-preserving SVG text edit

Use `schema_version:"source-constrained-svg-edit/1.0"`, `domain:"q3"`, `mode:"source_preserving_svg_edit"`, matching canvas, sources and:

```json
{"edit":{"source_id":"original_svg","operations":[
  {"id":"rename-1","op":"replace_text","element_id":"text:ligand",
   "expected":"Old exact text","new":"New text",
   "source":{"source_id":"workorder","type":"text_quote","line":8,"quote":"exact edit instruction"}}
]}}
```

The original SVG must be readable, hash-verified XML with unique IDs. Each target must be exactly one ordinary `<text id="...">` with exact expected content; new text is non-empty single-line text. Only the target inner bytes are replaced. `edit_audit.json` records target before/after hashes, per-operation outside-target hashes, original/edited ID counts and applied/failed preconditions. Update corresponding node and legend text as separate explicit targets when required.

This compact editor does **not** claim arbitrary path/style/structure editing, prefixed XML text elements or multiline reflow. Targets with descendant XML IDs fail final ID-preservation review rather than silently deleting those IDs. Failed operations can leave an honestly labelled partial SVG; they cannot produce `complete`.

## 5. Editability and limits

SVG layers are `regions/nodes/edges/labels/legend`, with stable IDs, editable `<text>/<tspan>`, biological data attributes and no rasterized replacement. Export checks cover real PDF/PNG signatures, page/font inspection, dimensions, aspect and decoded nonblank pixels. Inspect the actual preview as well.

Self-loops, automatic alias/mechanism extraction, automatic membrane orientation (N/C termini), curved/freeform routing, statistical inference and arbitrary SVG restructuring remain unsupported. Text metrics and polygon approximations do not replace visual/scientific review. A `complete` status means all declared mechanical/export/contract checks passed, not that the mechanism is scientifically certified.
