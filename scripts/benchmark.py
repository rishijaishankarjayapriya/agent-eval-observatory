#!/usr/bin/env python3
"""Honest local micro-benchmark.

Measures ingest / evaluate / analytics throughput on *this* machine for the
in-memory and SQLite backends. It makes no claims about other hardware,
production scale, or model quality — re-run it wherever you deploy.

Usage: python scripts/benchmark.py [--traces N] [--cases N]
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from eval_observatory.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["benchmark", *sys.argv[1:]]))
