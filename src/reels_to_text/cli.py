"""Local command-line entry point."""

import argparse
from collections.abc import Sequence
from importlib.metadata import version


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reels-to-text",
        description="Extract evidence-backed recommendations from local short videos.",
    )
    parser.add_argument("--version", action="version", version=version("reels-to-text"))
    parser.parse_args(argv)
    parser.print_help()
    return 0
