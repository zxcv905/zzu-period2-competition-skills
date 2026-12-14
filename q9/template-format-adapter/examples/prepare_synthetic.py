#!/usr/bin/env python3
"""Create a synthetic PPTX fixture in a work/temp directory, never in the pack."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from ooxml import DeckPackage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True)
    args = parser.parse_args()
    work = Path(args.work).resolve()
    if work == ROOT or ROOT in work.parents:
        raise SystemExit("refusing to place runtime fixture inside submission package")
    work.mkdir(parents=True, exist_ok=True)
    example = ROOT / "examples"
    for name in ("case.json", "task.md", "deck_spec.json", "synthetic_source.md"):
        shutil.copyfile(example / name, work / name)
    package = DeckPackage()
    fixture_spec = {"mode": "scratch", "slides": [{
        "role": "template_fixture", "claim": "Neutral synthetic template placeholder", "page": 1,
        "notes": "This note belongs only to the synthetic template fixture.",
        "transition": "Runtime fixture generation is separate from the task.",
        "slots": {"title": "Synthetic native fixture", "body": ["Editable placeholder body"]},
    }]}
    package.build(fixture_spec, work / "synthetic-start.pptx")
    print(work)


if __name__ == "__main__":
    main()
