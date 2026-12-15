# Expected behavior — SYNTHETIC Q5 only

With documented render/font/Pillow tools, the command exits 0 and returns complete. It emits editable `graphical_abstract.svg`, real PDF and 300-dpi PNG, `preview_gray.png`, ordered panels and legend encodings.

Inspect both previews: exactly four roles appear as problem top-left, method top-right, result bottom-left, conclusion bottom-right; visible badges are 1→2→3→4. Dashed sequence arrows follow the same path without crossing unrelated nodes. Each panel contains a sourced node and every Chinese label remains readable/editable in SVG.

The synthetic result displays A 18 mg and B 12 mg from the exact line-10 source quote; changing either displayed number, its declared line, or its source hash must block completion. These are invented synthetic values, not study conclusions or official content.

Missing/duplicating a role, assigning reading orders other than 1..4, reversing the required role order or a cross-panel sequence arrow, moving panels against row-major geometry, leaving a panel without a contained node, using text below 7 pt, or giving same-shape categories less than 0.12 luminance separation must emit Q5-specific issues and prevent complete. Generic source/geometry/legend failures are also blocking. Missing spec/task is blocked; missing renderer/font/font-inspection support is incomplete/needs_review. Mechanical contrast checks do not replace visual/scientific review, and no official score is claimed.
