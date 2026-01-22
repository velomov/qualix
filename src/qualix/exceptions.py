"""Qualix exceptions."""


class QualixException(Exception):
    """Base exception for Qualix."""

    pass


class ConfigurationError(QualixException):
    """Raised when configuration is invalid."""

    pass


class PluginError(QualixException):
    """Raised when plugin operation fails."""

    pass


class DatabaseError(QualixException):
    """Raised when database operation fails."""

    pass


class ParseError(QualixException):
    """Raised when result parsing fails."""

    pass
