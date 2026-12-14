# Synthetic template example (not an official case)

No binary template is allowed in the package. Prepare a native synthetic fixture in a temporary/work directory using the package's own standard-library OOXML code, then run the case from that directory:

```sh
python3 examples/prepare_synthetic.py --work /tmp/q9-synthetic-fixture
python3 scripts/run_case.py --case /tmp/q9-synthetic-fixture/case.json \
  --task /tmp/q9-synthetic-fixture/task.md \
  --spec /tmp/q9-synthetic-fixture/deck_spec.json \
  --out /tmp/q9-synthetic-output
```

The helper refuses to write into the package. Expected illustrative runtime outputs are editable template-derived PPTX, actual PDF/four PNGs, before/after layout maps, native notes, font/image checks and `result.json`. The source and science-like statements are deliberately synthetic; no official material or output is included.
