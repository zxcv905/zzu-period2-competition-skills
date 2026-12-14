#!/usr/bin/env python3
"""Inspect a real PPTX's layouts, native slides and notes without python-pptx."""
from __future__ import annotations

import argparse
from pathlib import Path

from caseio import write_json
from ooxml import DeckPackage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pptx", required=True)
    parser.add_argument("--out", required=True, help="layout_map.json destination")
    args = parser.parse_args()
    package = DeckPackage(Path(args.pptx).resolve())
    layout_map = package.layout_map()
    layout_map["stage"] = "inspect_only"
    layout_map["inspection"] = package.inspect()
    write_json(Path(args.out), layout_map)
    print(f"layout_map: {args.out}; slides={layout_map['inspection']['slide_count']}; layouts={len(layout_map['layouts'])}")


if __name__ == "__main__":
    main()
