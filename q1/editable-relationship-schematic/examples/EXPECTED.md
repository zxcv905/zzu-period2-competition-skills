# Expected behavior — SYNTHETIC Q1 only

With LibreOffice/poppler/CJK fonts/Pillow available, the documented generation invocation exits 0 and `case_status` is `complete`. It produces layered `figure.svg`, real single-page `figure.pdf`, nonblank 200-dpi `figure.png` (at least 1024 bytes), two sourced relations and exact legend mappings. All 13 generated labels are checked as editable whole-line text/tspans, and both edges retain explicit source→target direction and terminal markers.

The activation arrow starts at Alpha's right boundary (x=230) and ends at Beta's left boundary (x=650), not at centers. The inhibition edge starts at Gamma's diamond right vertex and has a perpendicular target T at Delta's left vertex. The annotation contains two editable whole-line tspans.

Expected evidence is tied to `synthetic_source.md` and its actual SHA-256. No official case material, expected score or formal output is included.

Negative examples should be made by changing a copy of the spec: duplicate IDs, dangling endpoints, overlap, parent failure, missing legend/source, a label absent from its own quote, out-of-bounds visual region, unknown relation or text overflow must produce concrete issues and must not be complete. Missing spec/task is blocked. Missing renderer/font/review tools is incomplete/needs_review while valid JSON remains available. Source-preserving text edit is documented in `references/method.md`; stale exports and failed old-text/source preconditions must never be represented as current successful output.
