"""The ``qualix`` command line (distribution ``qualix``) built on the ``qualix-core`` library."""

try:
    from importlib.metadata import PackageNotFoundError, version

    __version__ = version("qualix")
except PackageNotFoundError:  # running from a source tree
    __version__ = "0.3.0"
