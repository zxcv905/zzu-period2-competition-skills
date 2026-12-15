---
name: audience-timed-talk
description: Use when organizing a source-constrained academic talk for a fixed audience, exact duration and slide count, with calibrated evidence strength, per-slide timing, transitions and indexed Q&A backup pages.
---

## Workflow
1. Read `/input/case.json`, `/input/task.md`, the actual research/PDF and any real PPTX/template. The case Agent—not the script—decides what the audience needs and what the evidence supports.
2. Record explicit `constraints.audience`, `talk_seconds`, `slide_count`, and `slide_count_scope` (`total` or `main`) in `/app/work/deck_spec.json`; they must agree with values parsed independently from task text. Q8 requires all three primary constraints.
3. Author each main page with one source-backed claim, role, slots, exact source page/quote/locator, notes that add delivery guidance rather than repeating the slide, transition and positive `duration_seconds`. Main durations must sum to talk seconds exactly by default; use `timing_tolerance_seconds` only when task text explicitly states that tolerance—the spec cannot loosen a fixed talk duration on its own.
4. Set `evidence_strength` on every page (`strong`, `moderate`, `weak`, `speculative` or equivalent documented Chinese labels). Weak/speculative pages cannot carry causal or definitive wording. This check does not replace scientific judgment.
5. Add at least one `backup`/`appendix` page with zero talk duration and at least eight anticipated items in `qa`. Use unique sequential `page` IDs. Each Q&A item needs an actual question, sourced answer points, valid supporting/backup page IDs, and evidence sharing an exact source quote with at least one of those pages. Include backup pages in the count only when scope is `total`.
6. Inspect any supplied template first. Set an existing `template_path`/`starting_deck` for template/edit work; use `mode: scratch` only when no template is required. Put source-grounded values for additional `output_contract` root keys in `deck_spec.result_fields` with their declared types.
7. Run `python3 /skills/weekly-skill/scripts/run_case.py --case /input/case.json --task /input/task.md --out /app/output --spec /app/work/deck_spec.json`.
8. Check `audience.json`, `qa.json`, `tradeoffs.md`, native notes, rendered PNGs and every timing check. If renderers are missing, retain the real partial PPTX and failed verification instead of simulating previews.

## Limits
The offline OOXML engine requires no python-pptx or network. It validates constraints and presentation mechanics but cannot certify audience appropriateness, scientific correctness or evidence-strength calibration; those uncertainties remain the case Agent's responsibility.
