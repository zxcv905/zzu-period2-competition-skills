# Synthetic timed-talk example (not an official case)

This example has three one-minute main pages, one zero-second Q&A backup and eight anticipated Q&A items; the total slide count is four. Every claim and quotation is synthetic. From the package root:

```sh
python3 scripts/run_case.py --case examples/case.json --task examples/task.md \
  --spec examples/deck_spec.json --out /tmp/q8-synthetic-output
```

Illustrative outputs include editable PPTX, actual PDF and four PNGs, `audience.json`, `qa.json`, `tradeoffs.md`, timing/notes/source checks and `result.json`. They are created only at runtime and are not official attempts or prewritten answers.
