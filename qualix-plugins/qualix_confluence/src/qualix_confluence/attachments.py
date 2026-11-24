"""Resolve immutable report snapshots before any network writes."""

import hashlib
import re
from pathlib import Path
from typing import List, Optional, TypedDict

from .reports import ReportEvent


class Attachment(TypedDict):
    """A file uploaded to a page (a chart, or a raw report)."""

    filename: str
    content: bytes
    sha256: str


class RawAttachment(Attachment):
    label: str
    module: str
    timestamp: str
    report_type: str
    commit: str


def collect_reports(
    events: List[ReportEvent], report_file: Optional[str] = None, root: Optional[str] = None
) -> List[RawAttachment]:
    """Relative snapshot paths resolve against ``root``, else the report file's directory."""
    if root:
        base = Path(root).resolve()
    elif report_file:
        base = Path(report_file).resolve().parent
    else:
        raise ValueError("raw_reports_directory is needed to find raw report snapshots")
    attachments: List[RawAttachment] = []
    for event in sorted(events, key=lambda item: (item.timestamp, item.event_id), reverse=True):
        for report in event.raw_reports:
            path = Path(report.path)
            if not path.is_absolute():
                path = base / path
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != report.sha256:
                raise ValueError(f"Raw report checksum mismatch: {path}")
            suffix = Path(report.name).suffix.lower()
            if suffix not in (".xml", ".json"):
                raise ValueError(f"Unsupported raw report format: {report.name}")
            module = re.sub(r"[^a-zA-Z0-9_-]", "_", event.module)[:40]
            stamp = event.timestamp.strftime("%Y%m%dT%H%M%S%fZ")
            filename = f"{module}-{event.report_type}-{stamp}-{report.sha256}{suffix}"
            attachments.append(
                {
                    "filename": filename,
                    "content": content,
                    "sha256": report.sha256,
                    "label": report.name,
                    "module": event.module,
                    "timestamp": event.timestamp.isoformat(),
                    "report_type": event.report_type,
                    "commit": event.git.commit[:12] if event.git else "",
                }
            )
    return attachments
