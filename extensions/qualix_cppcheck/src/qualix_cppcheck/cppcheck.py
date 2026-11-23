"""cppcheck XML (``--xml --xml-version=2``) adapter.

The XML format is preferred over cppcheck's SARIF output: SARIF flattens cppcheck's severities
(style, performance and portability all become ``warning``) and drops the CWE, while the XML keeps
both.
"""

import xml.etree.ElementTree as ET
from typing import Any, Dict, List

from qualix.plugins.analysis import FindingsParseAction
from qualix.reports.analysis import STATIC_ANALYSIS, make_finding, make_run


def parse_cppcheck_xml(path: str) -> List[Dict[str, Any]]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ValueError(f"Cannot read cppcheck report {path}: {exc}") from exc
    if root.tag != "results" or root.get("version") != "2":
        raise ValueError(f"{path} is not a cppcheck XML version 2 report (use --xml-version=2)")
    tool_element = root.find("cppcheck")
    version = tool_element.get("version") if tool_element is not None else None
    records = [make_run(STATIC_ANALYSIS, "cppcheck", version, path)]
    for error in root.iter("error"):
        # cppcheck writes the call stack primary-location first.
        location = error.find("location")
        severity = error.get("severity")
        records.append(make_finding(
            tool="cppcheck",
            rule_id=error.get("id") or "unknown",
            message=error.get("msg") or error.get("verbose") or "",
            tool_severity=severity,
            category=severity,
            file=location.get("file") if location is not None else error.get("file0"),
            line=location.get("line") if location is not None else None,
            column=location.get("column") if location is not None else None,
            symbol=error.findtext("symbol"),
            cwe=error.get("cwe"),
        ))
    return records


class CppcheckParseAction(FindingsParseAction):
    """``cppcheck:parse`` - load cppcheck XML v2 reports (optionally running cppcheck through
    ``command`` first) as ``static_analysis`` events."""

    default_report_pattern = "cppcheck.xml"

    @property
    def plugin_type(self) -> str:
        return "cppcheck:parse"

    def parse_report(self, path: str) -> List[Dict[str, Any]]:
        return parse_cppcheck_xml(path)
