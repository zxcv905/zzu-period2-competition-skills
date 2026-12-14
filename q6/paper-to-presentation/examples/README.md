# Synthetic example (not an official case)

The Markdown source and all claims here are deliberately synthetic. No template is supplied, so this example exercises only the allowed scratch path. From the package root:

```sh
python3 scripts/run_case.py --case examples/case.json --task examples/task.md \
  --spec examples/deck_spec.json --out /tmp/q6-synthetic-output
```

Expected illustrative outputs are `deck.pptx`, `deck.pdf`, `page-01.png` through `page-04.png`, notes/layout/inspection JSON and `result.json`. These outputs are generated at runtime and are intentionally absent from the text-only package. For real work, replace the example by reading the actual paper and authoring a new spec.
