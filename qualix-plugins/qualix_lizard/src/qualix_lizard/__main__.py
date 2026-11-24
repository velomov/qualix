"""Command line producing the report read by the ``lizard`` parser::

    python -m qualix_lizard src include --exclude '*/tests/*' -o build/lizard-metrics.json

Run it as a task command (``${python} -m qualix_lizard ...``): lizard runs in its own process,
like any other tool, and Qualix only parses the report.
"""

import argparse
import json
import sys
from pathlib import Path

from qualix_lizard.metrics import DEFAULT_REPORT, analyze


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m qualix_lizard", description=__doc__.split("::")[0]
    )
    parser.add_argument("paths", nargs="*", default=["."], help="Sources to analyze")
    parser.add_argument(
        "-x",
        "--exclude",
        action="append",
        default=[],
        help="fnmatch pattern on full paths (repeatable), e.g. '*/tests/*'",
    )
    parser.add_argument(
        "-l",
        "--language",
        action="append",
        default=[],
        help="lizard language (repeatable), e.g. cpp",
    )
    parser.add_argument("-o", "--output", default=DEFAULT_REPORT, help="Report file")
    args = parser.parse_args(argv)
    missing = [path for path in args.paths if not Path(path).exists()]
    if missing:
        print(f"Paths not found: {', '.join(missing)}", file=sys.stderr)
        return 2
    document = analyze(args.paths, args.exclude, args.language)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, indent=1), encoding="utf-8")
    print(f"{len(document['files'])} file(s) measured -> {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
