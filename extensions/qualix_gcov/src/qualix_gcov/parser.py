"""``gcov`` parser (qualix.api): gcovr JSON coverage (``gcovr --json``)."""

from typing import Any, Dict, List, Optional

from pydantic import Field

from qualix.api import Options, Parser
from qualix_gcov.gcov_actions import GcovParseAction


class GcovOptions(Options):
    coverage_root: Optional[str] = Field(
        default=None,
        description="gcovr --root used to produce the report (default: the task's cwd); file "
        "paths in the report are relative to it",
    )
    source_root: Optional[str] = Field(
        default=None, description="Stored paths are relative to it (default: the git work tree)"
    )


class GcovrParser(Parser):
    name = "gcov"
    report_type = "coverage"
    description = "gcovr JSON coverage (lines, branches, functions per file)"
    Options = GcovOptions
    default_files = ["coverage.json"]

    def parse(self, files, options: GcovOptions, ctx) -> List[Dict[str, Any]]:
        root = str(ctx.resolve(options.coverage_root)) if options.coverage_root else str(ctx.cwd)
        reader = GcovParseAction(ctx.task, {"coverage_root": root,
                                            "source_root": options.source_root})
        records: List[Dict[str, Any]] = []
        for path in files:
            parsed = reader._parse_gcov_file(str(path))
            if len(parsed) == 1 and "error" in parsed[0] and "file" in parsed[0] \
                    and "lines_total" not in parsed[0]:
                raise ValueError(f"{parsed[0]['error']} ({path})")
            records.extend(parsed)
        return records
