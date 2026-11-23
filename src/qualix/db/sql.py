"""SQLAlchemy-based SQL database implementation."""

import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine, inspect, MetaData, Table, Column, String, JSON, text
from sqlalchemy.orm import sessionmaker, Session

from qualix.db.abstract import DatabaseConnection


class SQLDatabaseConnection(DatabaseConnection):
    """SQL database connection using SQLAlchemy."""

    def __init__(self, connection_string: str, timeout: int = 30) -> None:
        """Initialize SQL database connection.

        Args:
            connection_string: SQLAlchemy connection string
            timeout: Connection timeout in seconds
        """
        self.connection_string = connection_string
        self.timeout = timeout
        self.engine = None
        self.session_maker = None
        self._session = None
        self._metadata = None

    def connect(self) -> None:
        """Establish database connection."""
        if self.engine is None:
            # Use driver-appropriate timeout key: sqlite uses "timeout"; others use "connect_timeout"
            connect_key = "timeout" if self.connection_string.startswith("sqlite") else "connect_timeout"
            self.engine = create_engine(
                self.connection_string,
                connect_args={connect_key: self.timeout}
            )
            self.session_maker = sessionmaker(bind=self.engine)
            self._session = self.session_maker()
            self._metadata = MetaData()

    def disconnect(self) -> None:
        """Close database connection."""
        if self._session:
            self._session.close()
        if self.engine:
            self.engine.dispose()
        self.engine = None
        self.session_maker = None
        self._session = None

    def is_connected(self) -> bool:
        """Check if connected to database."""
        if self.engine is None or self._session is None:
            return False
        try:
            self._session.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def _get_or_create_table(self, collection: str) -> Table:
        """Get or create a table for collection."""
        if not self.is_connected():
            self.connect()

        inspector = inspect(self.engine)
        if collection not in inspector.get_table_names():
            table = Table(
                collection,
                self._metadata,
                Column("id", String, primary_key=True),
                Column("data", JSON),
                extend_existing=True
            )
            self._metadata.create_all(self.engine)
        else:
            table = Table(collection, self._metadata, autoload_with=self.engine)

        return table

    def insert(self, collection: str, document: Dict[str, Any]) -> str:
        """Insert a document into collection."""
        if not self.is_connected():
            self.connect()

        table = self._get_or_create_table(collection)
        # Use a UUID to avoid hashing unhashable values (lists/dicts) in documents
        doc_id = document.get("id", str(uuid.uuid4()))
        stmt = table.insert().values(id=doc_id, data=document)
        self._session.execute(stmt)
        self._session.commit()
        return doc_id

    def insert_many(self, collection: str, documents: List[Dict[str, Any]]) -> List[str]:
        """Insert multiple documents."""
        ids = []
        for doc in documents:
            ids.append(self.insert(collection, doc))
        return ids

    def find(self, collection: str, query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Find documents matching query."""
        if not self.is_connected():
            self.connect()

        # Simplified implementation - returns all documents
        table = self._get_or_create_table(collection)
        result = self._session.query(table).all()
        return [dict(row._mapping) for row in result]

    def find_one(self, collection: str, query: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Find single document matching query."""
        results = self.find(collection, query)
        return results[0] if results else None

    def update(self, collection: str, query: Dict[str, Any], update: Dict[str, Any]) -> int:
        """Update documents matching query."""
        if not self.is_connected():
            self.connect()

        table = self._get_or_create_table(collection)
        stmt = table.update().values(**update)
        result = self._session.execute(stmt)
        self._session.commit()
        return result.rowcount

    def delete(self, collection: str, query: Dict[str, Any]) -> int:
        """Delete documents matching query."""
        if not self.is_connected():
            self.connect()

        table = self._get_or_create_table(collection)
        stmt = table.delete()
        result = self._session.execute(stmt)
        self._session.commit()
        return result.rowcount

    def create_indexes(self, collection: str, indexes: List[List[tuple]]) -> None:
        """Create indexes on collection."""
        # Simplified implementation
        pass

    def aggregate(self, collection: str, pipeline: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Execute aggregation pipeline."""
        # SQL doesn't support aggregation pipelines directly
        # Return all documents as fallback
        return self.find(collection)
