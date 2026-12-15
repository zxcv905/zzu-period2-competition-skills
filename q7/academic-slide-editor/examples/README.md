# Synthetic generation example (not an official case)

This minimal example covers Q7 generation; `deck_spec.json` selects `pages_file: pages.json` as the sole authored page list. Scoped existing-deck editing is specified in `references/spec.md` and tested separately. All source content is synthetic. From the package root:

```sh
python3 scripts/run_case.py --case examples/case.json --task examples/task.md \
  --spec examples/deck_spec.json --out /tmp/q7-synthetic-output
```

Illustrative runtime outputs include native PPTX, actual PDF/PNG, `diff.json`, layout/inspection records and `result.json`. No binary output is bundled. An edit task must provide a real starting deck and explicit edited page scope; never reuse this scratch example to replace one.
