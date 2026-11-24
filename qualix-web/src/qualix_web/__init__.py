"""qualix-web: a web interface for Qualix that drives the qualix command line."""

try:
    from importlib.metadata import PackageNotFoundError, version

    __version__ = version("qualix-web")
except PackageNotFoundError:  # running from a source tree
    __version__ = "0.3.0"
