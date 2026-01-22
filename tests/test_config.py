"""Basic test structure for Qualix."""

import pytest
from pathlib import Path
from qualix.core.config import RepositoryConfig, DatabaseConfig, PluginConfig, DatabaseType

try:
    from qualix_junit.junit import JunitParser
except ImportError:
    # Skip tests if extension not installed
    JunitParser = None


class TestConfiguration:
    """Test configuration models."""

    def test_database_config_defaults(self):
        """Test database config defaults."""
        config = DatabaseConfig()
        assert config.type == DatabaseType.SQLITE
        assert config.connection_string == "sqlite:///qualix.db"

    def test_repository_config_creation(self):
        """Test repository config creation."""
        config = RepositoryConfig(
            repository="test-repo",
            database=DatabaseConfig()
        )
        assert config.repository == "test-repo"
        assert len(config.plugins) == 0

    def test_repository_config_validation(self):
        """Test repository config validation."""
        with pytest.raises(ValueError):
            RepositoryConfig(repository="", database=DatabaseConfig())


class TestJunitParser:
    """Test JUnit parser."""

    @pytest.mark.skipif(JunitParser is None, reason="qualix_junit not installed")
    def test_junit_parser_type(self):
        """Test junit parser type."""
        config = {
            "command": "pytest",
            "working_directory": ".",
            "output_directory": "results",
            "report_pattern": "*.xml"
        }
        parser = JunitParser("junit", config)
        assert parser.plugin_type == "junit"

    def test_junit_parser_config_validation(self):
        """Test junit parser config validation."""
        config = {
            "command": "pytest",
            "working_directory": ".",
            "output_directory": "results",
            "report_pattern": "*.xml"
        }
        parser = JunitParser("junit", config)
        assert parser.validate_config()

    def test_junit_parser_invalid_config(self):
        """Test junit parser with invalid config."""
        config = {"command": "pytest"}  # Missing required keys
        parser = JunitParser("junit", config)
        assert not parser.validate_config()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
