"""Qualix extension for native Confluence dashboards."""

import hashlib
import json
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from pydantic import model_validator

from qualix.api import Sink

from .attachments import Attachment, collect_reports
from .config_models import ConfluencePublishConfig
from .publisher import ConfluenceClient
from .render import daily, history, overview, raw_reports, status_overview, summary
from .reports import ReportEvent, load_reports, load_store


class DashboardPublisher:
    """Builds the dashboard and component pages from the report history and publishes them."""

    def __init__(
        self, config: ConfluencePublishConfig, progress: Optional[Callable[[str], None]] = None
    ) -> None:
        self.config = config
        self.progress = progress or (lambda message: None)

    def publish(self) -> Dict[str, Any]:
        """Render every page and publish it (or only write it with ``preview``)."""
        with warnings.catch_warnings():  # matplotlib import noise (e.g. duplicated mpl_toolkits)
            warnings.simplefilter("ignore", UserWarning)
            from .chart import dashboard_png, evolution_png, status_png

        config = self.config
        progress = self.progress
        if config.report_store_url:
            events = load_store(config.report_store_url, config.project)
        elif config.report_file:
            events = load_reports(config.report_file, config.project)
        else:  # the configuration validator requires one of them
            raise ValueError("Configure report_file or report_store_url")
        components: Dict[str, List[ReportEvent]] = {
            component: [] for component in config.components
        }
        for event in events:
            components.setdefault(event.component, []).append(event)
        if not components:
            raise ValueError("No report components found; supply reports or configured components")
        attachments = {
            component: collect_reports(reports, config.report_file, config.raw_reports_directory)
            if config.upload_raw_reports
            else []
            for component, reports in components.items()
        }
        charts: Dict[str, Attachment] = {}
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
                    "filename": f"evolution-{digest[:16]}.png",
                    "content": content,
                    "sha256": digest,
                }
        dashboard_charts: Dict[str, Attachment] = {}  # summary.png / status.png in preview
        for kind, prefix, data, render in (
            ("summary", "overview", overview(components), dashboard_png),
            ("status", "status", status_overview(components), status_png),
        ):
            if data is not None:
                content = render(*data)
                digest = hashlib.sha256(content).hexdigest()
                dashboard_charts[kind] = {
                    "filename": f"{prefix}-{digest[:16]}.png",
                    "content": content,
                    "sha256": digest,
                }
        chart_names = [
            dashboard_charts[kind]["filename"] if kind in dashboard_charts else None
            for kind in ("summary", "status")
        ]
        bodies = {
            component: history(
                config.project,
                component,
                reports,
                charts[component]["filename"] if component in charts else None,
            )
            + raw_reports(attachments[component])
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
        progress(f"{len(bodies)} component page(s) rendered in {directory}")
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
        progress("dashboard page published")
        for index, (component, body) in enumerate(bodies.items(), start=1):
            page = client.store(titles[component], body, dashboard["id"])
            page_attachments = []
            if component in charts:
                page_attachments.append(client.attach(page["id"], charts[component]))
            for attachment in attachments[component]:
                page_attachments.append(client.attach(page["id"], attachment))
            if page_attachments:
                page["attachments"] = page_attachments
            pages.append(page)
            progress(f"page {index}/{len(bodies)} published: {component}")
        result = {"status": "success", "pages": [dashboard] + pages}
        (directory / "publication.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result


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
    title = "Confluence dashboard"
    category = "publish"
    icon = "brand-confluence"
    examples = [
        {
            "use": "confluence",
            "when": "manual",
            "server_url": "https://example.atlassian.net/wiki",
            "space_key": "QA",
            "parent_page_id": "123456",
        }
    ]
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
        config = ConfluencePublishConfig.model_validate(self.config())
        DashboardPublisher(config, self.ctx.log).publish()


def _version(distribution: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(distribution)
    except PackageNotFoundError:  # running from a source tree
        return "0.3.0"


def setup(app):
    app.add_sink(ConfluenceSink)
    return {"version": _version("qualix-confluence"), "api_version": 1}


__all__ = ["setup", "ConfluenceSink", "ConfluencePublishConfig", "DashboardPublisher"]
