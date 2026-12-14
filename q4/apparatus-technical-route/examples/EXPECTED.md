# Expected behavior — SYNTHETIC Q4 only

With available LibreOffice/poppler/CJK fonts/Pillow, the example exits 0 and `case_status` is `complete`. Outputs include layered editable SVG, real PDF and nonblank 200-dpi PNG plus parts/pipes/steps projections.

The tank outlet, pump inlet/outlet and reactor inlet are visible at exact component boundaries. Orange directed flow runs tank→pump→reactor with source-preserved medium `合成料液`; dashed sequence arrows traverse steps 1→2→3→4. No pipe crosses a non-endpoint part. Every interface and flow has evidence and every used category/kind appears exactly once in the legend.

The graph is an invented synthetic test, not a usable apparatus design or protocol.

Removing an interface, omitting medium, reversing/undirecting flow, disconnecting a part without `standalone:true`, duplicating/skipping a step number, or pointing a forward sequence from a larger to smaller step number must produce Q4-specific issues and prevent complete. Generic geometry/source failures are also blocking. Missing task/spec is blocked; missing renderer or font metadata remains incomplete/needs_review. No official score or result is claimed.
