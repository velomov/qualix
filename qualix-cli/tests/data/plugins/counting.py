"""Test plugin: a tiny parser, a custom report type and a sink recording every call."""

from qualix.api import Options, Parser, ReportType, Sink


class CountOptions(Options):
    word: str = "ok"


class CountParser(Parser):
    """Each whitespace-separated word of a text file is a test: passed if it equals ``word``."""

    name = "count"
    report_type = "unit_test"
    Options = CountOptions
    default_files = ["result.txt"]

    def parse(self, files, options, ctx):
        records = []
        for path in files:
            for word in path.read_text().split():
                records.append(
                    {
                        "suite": ctx.task,
                        "test": word,
                        "status": "passed" if word == options.word else "failed",
                    }
                )
        return records


class LinesParser(Parser):
    """Lines of code of each file, as a plugin-defined report type."""

    name = "lines"
    report_type = "loc"

    def parse(self, files, options, ctx):
        return [{"file": path.name, "lines": len(path.read_text().splitlines())} for path in files]


class LocReport(ReportType):
    name = "loc"

    def summarize(self, records):
        return {"files": len(records), "lines": sum(r["lines"] for r in records)}

    def metrics(self, data):
        return [{"name": "lines", "value": data["lines"], "subject": None}]


CALLS = []


class RecorderOptions(Options):
    label: str = "recorder"


class RecorderSink(Sink):
    name = "recorder"
    Options = RecorderOptions

    def task_started(self, task_id):
        CALLS.append(("started", task_id))

    def task_finished(self, outcome):
        CALLS.append(("finished", outcome.id, outcome.status))

    def write(self, event, records):
        CALLS.append(("write", event["task"], event["report_type"], len(records)))

    def close(self, outcomes):
        self.ctx.log(f"closing with {len(outcomes)} outcome(s)")
        CALLS.append(("close", self.options.label, len(outcomes), self.ctx.publish_only))


def setup(app):
    app.add_parser(CountParser)
    app.add_parser(LinesParser)
    app.add_report_type(LocReport)
    app.add_sink(RecorderSink)
    app.add_template(
        "count-task",
        {"tasks": {"test": {"run": "echo ok ok > result.txt", "parse": {"with": "count"}}}},
    )
    return {"version": "1.0", "api_version": 1}
