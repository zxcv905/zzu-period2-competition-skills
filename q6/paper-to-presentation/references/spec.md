# Q6 deck_spec contract (local, source-constrained)

The case Agent must read the real paper, PDF pages, figures and template before writing this file. `deck_spec.json` is an authoring interface, not an answer generator.

## Minimal shape

```json
{
  "domain": "q6",
  "synthetic": true,
  "mode": "scratch",
  "sources": ["paper-or-notes.pdf"],
  "constraints": {"slide_count": 4, "min_font_pt": 16},
  "font_sizes": {"title": 28, "body": 20},
  "slides": []
}
```

Use `mode: template` plus `template_path`, or `mode: edit` plus `starting_deck`, when an actual file is required. Relative paths resolve beside the spec, beside the case, under `/input`, and then the current directory. A supplied path must exist. Never put development-workspace absolute paths in a spec intended for a skill package.

Each `slides[]` item requires:

- `page`, `role`, `claim`, `notes`, `transition`;
- `slots.title` (string) and `slots.body` (string or list of strings);
- `evidence[]` items with `source`, `page` (or `row`/`field`) and verbatim `quote`;
- for Q6, at least one `section`, `figure`, or `table` locator per authored page;
- `source_slide` when a template clone must use a particular original page, otherwise the first real source slide is used;
- `layout` as a real layout name or zero-based index when a zero-slide template is used.

Q6 requires narrative roles **question, method, results, limitations**. A results-only deck does not pass. Roles may use documented Chinese equivalents. `claim` is metadata and is also inserted into the body if not already visible in title/body. Each claim must be unique across authored slides.

Speaker notes must add explanation, emphasis or delivery guidance. Copying the page text, concatenating all visible sentences, or near-duplicate notes fail validation. `transition` is appended to the native notes body with a `Transition:` label.

## Source and numerical boundary

The engine checks that each normalized quote occurs in the selected source file/page. PDF text is extracted with `pdftotext -layout`; PPTX text is read from native slide XML; UTF-8 text/Markdown/CSV/JSON is read directly. Page-scoped misses are not accepted against a different page. Text extraction success does not certify equations, scanned text or scientific interpretation.

Every number/unit authored in claim/title/body must occur in that page's evidence quotes. This conservative check catches rounding and unit loss but cannot establish causal correctness. Retain source limitations in `uncertainty` and limitations pages. Use real source figures only; the engine never draws substitute scientific data.

`slots.images[]` accepts `path`, `alt`, optional `evidence[]`, and either `placeholder_idx`/matching placeholder or `x_in,y_in,width_in,height_in`. Images are checked, embedded using native relationships, centered and contained without aspect distortion.

## Layout, overflow and output

`layout_map.json` is written before and after assembly. It records master/layout/theme parts, placeholder `idx/type/name`, geometry, slide-layout relations and retained-part hashes. Template slides are cloned with relationships; notes get new notesSlide parts. Existing master/layout/theme parts are not regenerated.

Font measurement uses local fontTools/PIL when available and a tested character-metric fallback otherwise. Sizes shrink by 1 pt steps, maximum 4 pt, never below the task/spec minimum, with `noAutofit`. If it still does not fit, change content or explicitly split slides in the spec. The engine does not scientifically split claims.

See `result_contract.md` for runtime outputs and failure semantics. `examples/` is explicitly synthetic and contains no official paper or formal output.
