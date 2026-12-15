# Expected behavior — SYNTHETIC Q3 second round only

With the documented local render/font tools, the example command exits 0 and returns `case_status: complete`, `parse.status: ok`. It produces real editable SVG/PDF/PNG plus graph, entity, edge, generated-encoding and layout audits. The output contract is mirrored at the root; canonical typed state remains in `run_state.json`.

The invented graph has five regions (including cytoplasm → organelle nesting), eight display instances and seven relations covering all five kinds. The receptor straddles both membrane boundaries; transport preserves `entity:tf` from cytoplasm to nucleus; the gene is explicitly italic; the complex declares two sourced member entities. Activation arrows, inhibition T-bars, undirected binding circles, the visible `磷酸化` modifier and dashed open transport endpoints remain distinguishable.

Thirteen legend rows are generated from encodings, not maintained as separate legend items. Abundance drives fill and size for four protein instances; confidence drives line width on three regulation edges. Seven numeric values have independent exact evidence locators. Plain-text evidence verification reports actual line numbers, and all source hashes must match.

Changing an entity/identity/complex declaration, removing gene italics, reversing declared transport regions, using directed binding, omitting a modifier/cross-region flag, failing membrane straddling, removing an encoding or mismatching a numeric/source hash must prevent `complete` with concrete issue codes. Missing values remain at base style and yield honest review status. Replacing an inhibition T-bar with an arrow in serialized SVG is detected by readback.

A separate local test constructs an edit spec for the generated SVG. Two exact text targets (node and legend) are renamed while target-external bytes and all XML IDs are preserved; real previews are exported and `edit_audit.json` is written. Wrong expected old text or original-hash tampering cannot complete.

Missing case/task/spec/source is blocked with valid JSON. Missing renderer/font/font-inspection tools retains useful artifacts with `incomplete`/`needs_review`, never fabricated export or embedding passes. This example and its values are synthetic; no official/hidden material, biological conclusion, platform attempt or benchmark score is asserted.
