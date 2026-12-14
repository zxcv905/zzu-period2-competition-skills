#!/usr/bin/env python3
"""Compatibility entry point; the canonical entry is scripts/run_case.py."""
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
from run_case import main

if __name__ == "__main__":
    main()
