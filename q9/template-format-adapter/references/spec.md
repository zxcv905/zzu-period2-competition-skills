# Q9 template/format adaptation specification

Q9 requires a real existing `template_path` or `starting_deck`; scratch substitution is rejected. The case Agent reads sources and the actual template, then authors every claim and maps it to inspected placeholders.

## Source-slide and layout selection

- `mode: template`: create requested output pages by cloning `source_slide` (one-based) from the real source deck and replacing only selected native placeholders/notes/relations. Unreferenced sample slides do not become output pages.
- `mode: edit`: modify `target_slide` pages in place; unspecified slides remain byte-identical.
- `mode: adapt`: accepted as template or edit according to whether `starting_deck` or `template_path` is supplied.
- Zero-slide template: supply `layout` as an exact layout name or index. Only layout placeholders are cloned; decorative master/layout objects remain inherited.

Before writing, run `scripts/inspect_pptx.py` and use its `layout_map.json`. Masters, layouts, zero-based layout indices, theme entries, placeholder `idx/type/name`, geometry, slide-layout relations and theme fonts are recorded. The runner writes `layout_map.before.json` and the after-write `layout_map.json`, plus a source-hash-bound `template.json`, and compares retained-part SHA-256 values.

## Batch format rules

```json
"font_sizes": {"title": 28, "body": 20},
"format_rules": {
  "title": {"x_in": 0.6, "y_in": 0.3, "width_in": 8.8, "height_in": 0.8,
             "font_size_pt": 28, "minimum_font_size_pt": 20},
  "body": {"font_size_pt": 20, "minimum_font_size_pt": 16}
}
```

Coordinates are optional. Without them, actual slide→layout→master geometry is inherited. Title boxes/sizes are compared across slides sharing an inherited layout. New runs contain no explicit Latin typeface, so they inherit theme fonts. A direct run-level title-font override fails Q9 batch verification.

Use `placeholders: {"title": 0, "body": 1}` only for idx values observed in the map; `layout` integer selectors are zero-based. A wrong idx/type is an error. Each authored page still requires sequential page identity, role, unique claim, exact source/page/quote/evidence locator, slots, non-repetitive notes and transition. Notes carry compact Evidence and Transition cues that are read back.

## Images and overflow

`slots.images[]` requires a real path, image-specific figure/table evidence, and either a placeholder or explicit `x_in/y_in/width_in/height_in` container in inches. The placed size is centered and calculated with `min(container_width/image_width, container_height/image_height)`. Source bytes, relationship target, native placed geometry and aspect ratio are read back; images are never stretched. Every image remains a native related media part, not a full-slide substitute for editable content.

Font measurement uses actual local font metrics when available and character-metric fallback otherwise. Only 1 pt steps up to a total 4 pt reduction are allowed, never below task/spec minima. `noAutofit` is explicit. Residual overflow requires the Agent to revise or explicitly split content; the kernel never splits scientific claims itself.

See `result_contract.md` for runtime outputs and honest partial behavior. The synthetic fixture helper writes its PPTX to a caller-selected temporary/work directory; no binary template is included in this package.
