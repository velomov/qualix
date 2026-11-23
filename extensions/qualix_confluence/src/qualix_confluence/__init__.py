"""Qualix extension for native Confluence dashboards."""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import model_validator

from qualix.api import Sink
from qualix.plugins.base import Extension, get_extension_registry

from .attachments import collect_reports
from .config_models import EXTENSION_METADATA, ConfluencePublishConfig
from .publisher import ConfluenceClient
from .render import daily, history, overview, raw_reports, status_overview, summary
from .reports import ReportEvent, load_reports, load_store


class ConfluencePublishAction(Extension):
    execute_on_run = True

    @property
    def plugin_type(self) -> str:
        return "confluence:publish"

    def validate_config(self) -> bool:
        self.resolved_config()
        return True

    def resolved_config(self) -> ConfluencePublishConfig:
        options = {
            field: self.extension_settings["confluence_" + field]
            for field in ConfluencePublishConfig.model_fields
            if "confluence_" + field in self.extension_settings
        }
        return ConfluencePublishConfig.model_validate({**options, **self.config})

    def execute(self, working_dir: str, output_dir: str) -> Dict[str, Any]:
        from .chart import dashboard_png, evolution_png, status_png  # matplotlib: only when used

        config = self.resolved_config()
        if config.report_store_url:
            events = load_store(config.report_store_url, config.project)
        else:
            events = load_reports(config.report_file, config.project)
        components: Dict[str, List[ReportEvent]] = {
            component: [] for component in config.components
        }
        for event in events:
            components.setdefault(event.component, []).append(event)
        if not components:
            raise ValueError("No report components found; supply reports or configured components")
        attachments = {
            component: collect_reports(reports, config.report_file, config.raw_reports_directory)
            if config.upload_raw_reports else []
            for component, reports in components.items()
        }
        charts: Dict[str, Dict[str, Any]] = {}
        for component, reports in components.items():
            days, snapshots = daily(reports)
            plottable = any(
                value[key] is not None
                for value in snapshots
                for key in ("pass_rate", "lines", "branches", "functions")
            )
            if plottable:  # a chart with no points says nothing the table doesn't
                content = evolution_png(component, [day.isoformat() for day in days], snapshots)
                digest = hashlib.sha256(content).hexdigest()
                # Content-addressed name: the page always points at the chart of its own data.
                charts[component] = {
                    "filename": f"evolution-{digest[:16]}.png", "content": content, "sha256": digest,
                }
        dashboard_charts: Dict[str, Dict[str, Any]] = {}  # summary.png / status.png in preview
        for kind, prefix, data, render in (
            ("summary", "overview", overview(components), dashboard_png),
            ("status", "status", status_overview(components), status_png),
        ):
            if data is not None:
                content = render(*data)
                digest = hashlib.sha256(content).hexdigest()
                dashboard_charts[kind] = {
                    "filename": f"{prefix}-{digest[:16]}.png", "content": content,
                    "sha256": digest,
                }
        chart_names = [
            dashboard_charts[kind]["filename"] if kind in dashboard_charts else None
            for kind in ("summary", "status")
        ]
        bodies = {
            component: history(
                config.project, component, reports,
                charts[component]["filename"] if component in charts else None,
            ) + raw_reports(attachments[component])
            for component, reports in sorted(components.items())
        }
        titles = {component: f"{config.page_title} - {component}" for component in components}
        if any(len(title) > 255 for title in titles.values()):
            raise ValueError("A component page title exceeds Confluence's 255-character limit")
        directory = Path(config.output_directory)
        directory.mkdir(parents=True, exist_ok=True)
        for component, body in bodies.items():
            stem = hashlib.sha256(component.encode()).hexdigest()[:16]
            (directory / (stem + ".storage.xml")).write_text(body, encoding="utf-8")
            if component in charts:
                (directory / (stem + ".png")).write_bytes(charts[component]["content"])
        (directory / "summary.storage.xml").write_text(
            summary(config.project, components, {}, *chart_names), encoding="utf-8"
        )
        for kind, chart in dashboard_charts.items():
            (directory / f"{kind}.png").write_bytes(chart["content"])
        if config.preview:
            return {"status": "success", "preview": True, "output_directory": str(directory)}

        client = ConfluenceClient(config)
        client.check_parent()
        dashboard = client.store(
            config.page_title,
            summary(config.project, components, titles, *chart_names),
            config.parent_page_id,
        )
        if dashboard_charts:
            dashboard["attachments"] = [
                client.attach(dashboard["id"], chart) for chart in dashboard_charts.values()
            ]
        pages = []
        for component, body in bodies.items():
            page = client.store(titles[component], body, dashboard["id"])
            page_attachments = []
            if component in charts:
                page_attachments.append(client.attach(page["id"], charts[component]))
            for attachment in attachments[component]:
                page_attachments.append(client.attach(page["id"], attachment))
            if page_attachments:
                page["attachments"] = page_attachments
            pages.append(page)
        result = {"status": "success", "pages": [dashboard] + pages}
        (directory / "publication.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result

    def parse_results(self, output_dir: str) -> List[Dict[str, Any]]:
        return []


class ConfluenceSinkOptions(ConfluencePublishConfig):
    """Sink form: the project, report source and raw reports default to the run's."""

    project: Optional[str] = None  # type: ignore[assignment]

    @model_validator(mode="after")
    def one_report_source(self):  # resolved in ConfluenceSink.close
        return self


class ConfluenceSink(Sink):
    """Publishes the dashboard at the end of a run that produced events (or on
    'qualix publish'), from the report store the run wrote to."""

    name = "confluence"
    description = "Confluence dashboard and component history pages"
    Options = ConfluenceSinkOptions

    def __init__(self, options, ctx) -> None:
        super().__init__(options, ctx)
        self.events = 0

    def write(self, event, records) -> None:
        self.events += 1

    def config(self) -> Dict[str, Any]:
        options = self.options
        config = options.model_dump(exclude_none=True)
        if options.server_user:
            config["server_user"] = options.server_user
        if options.api_token is not None:
            config["api_token"] = options.api_token.get_secret_value()
        config.setdefault("project", self.ctx.project)
        if not options.report_file and not options.report_store_url:
            if not self.ctx.stores:
                raise ValueError("configure report_file/report_store_url or a 'store' sink")
            databases = [store for store in self.ctx.stores if "://" in store]
            source = databases[0] if databases else self.ctx.stores[0]
            config["report_store_url" if "://" in source else "report_file"] = source
        config.setdefault("raw_reports_directory", str(self.ctx.archive_dir))
        config["output_directory"] = str(self.ctx.config_dir / config["output_directory"])
        return config

    def close(self, outcomes) -> None:
        if not self.events and not self.ctx.publish_only:
            return
        action = ConfluencePublishAction("confluence", self.config())
        action.execute(".", str(self.ctx.archive_dir))


def setup(registry=None):
    registry = registry or get_extension_registry()
    registry.register_action("confluence", "publish", ConfluencePublishAction)
    if hasattr(registry, "add_sink"):  # qualix.api.QualixApp
        registry.add_sink(ConfluenceSink)
    return {"version": "0.2.0", "api_version": 1, "parallel_read_safe": False}


__all__ = [
    "setup", "ConfluencePublishAction", "ConfluencePublishConfig", "ConfluenceSink",
    "EXTENSION_METADATA",
]
