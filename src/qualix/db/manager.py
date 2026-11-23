"""Database factory and manager."""

from typing import Optional

from qualix.core.config import DatabaseConfig, DatabaseType
from qualix.db.abstract import DatabaseConnection
from qualix.db.sql import SQLDatabaseConnection


class DatabaseManager:
    """Factory for creating database connections."""

    @staticmethod
    def create_connection(config: DatabaseConfig) -> DatabaseConnection:
        """Create database connection based on config.

        Args:
            config: Database configuration

        Returns:
            DatabaseConnection instance

        Raises:
            ValueError: If database type is not supported
        """
        if config.type == DatabaseType.MONGODB:
            from qualix.db.mongodb import MongoDBConnection  # optional: pip install qualix[mongodb]

            return MongoDBConnection(config.connection_string, config.timeout)
        elif config.type in (DatabaseType.SQLITE, DatabaseType.POSTGRESQL, DatabaseType.MYSQL):
            return SQLDatabaseConnection(config.connection_string, config.timeout)
        else:
            raise ValueError(f"Unsupported database type: {config.type}")


class DatabaseContext:
    """Context manager for database connections."""

    def __init__(self, config: DatabaseConfig) -> None:
        """Initialize database context.

        Args:
            config: Database configuration
        """
        self.config = config
        self.connection: Optional[DatabaseConnection] = None

    def __enter__(self) -> DatabaseConnection:
        """Enter context and establish connection."""
        self.connection = DatabaseManager.create_connection(self.config)
        self.connection.connect()
        return self.connection

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context and close connection."""
        if self.connection:
            self.connection.disconnect()
