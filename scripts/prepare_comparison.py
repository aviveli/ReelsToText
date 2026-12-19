"""Verify and freeze the private Task 5 comparison dataset without external calls."""

import argparse
from pathlib import Path

from reels_to_text.comparison import ComparisonPreflightError, prepare_comparison


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inventory",
        type=Path,
        default=Path(".tools") / "evaluation" / "soclip-batch-20261204",
        help="Existing local inventory directory; no acquisition is performed.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Frozen manifest path, which must remain inside the inventory directory.",
    )
    arguments = parser.parse_args()
    try:
        manifest = prepare_comparison(arguments.inventory, arguments.output)
    except (ComparisonPreflightError, OSError) as error:
        parser.exit(1, f"Comparison preflight failed: {error}\n")
    print(f"Offline preflight complete: {manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
