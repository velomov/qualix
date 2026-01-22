"""MongoDB-based NoSQL database implementation."""

from typing import Any, Dict, List, Optional

from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError

from qualix.db.abstract import DatabaseConnection


class MongoDBConnection(DatabaseConnection):
    """MongoDB connection handler."""

    def __init__(self, connection_string: str, timeout: int = 30) -> None:
        """Initialize MongoDB connection.

        Args:
            connection_string: MongoDB connection URI
            timeout: Connection timeout in milliseconds
        """
        self.connection_string = connection_string
        self.timeout = timeout * 1000  # Convert to milliseconds
        self.client = None
        self.db = None

    def connect(self) -> None:
        """Establish database connection."""
        if self.client is None:
            self.client = MongoClient(
                self.connection_string,
                serverSelectionTimeoutMS=self.timeout,
                connectTimeoutMS=self.timeout
            )
            # Extract database name from connection string
            db_name = self._extract_db_name()
            self.db = self.client[db_name or "qualix"]
            # Verify connection
            try:
                self.client.admin.command("ping")
            except ServerSelectionTimeoutError:
                self.client = None
                self.db = None
                raise

    def disconnect(self) -> None:
        """Close database connection."""
        if self.client:
            self.client.close()
        self.client = None
        self.db = None

    def is_connected(self) -> bool:
        """Check if connected to database."""
        if self.client is None or self.db is None:
            return False
        try:
            self.client.admin.command("ping")
            return True
        except Exception:
            return False

    def _extract_db_name(self) -> Optional[str]:
        """Extract database name from connection string."""
        # Simple extraction - assumes format: mongodb://[user:pass@]host[:port]/[database]
        if "/" in self.connection_string.split("://")[-1]:
            return self.connection_string.split("/")[-1].split("?")[0]
        return None

    def insert(self, collection: str, document: Dict[str, Any]) -> str:
        """Insert a document into collection."""
        if not self.is_connected():
            self.connect()

        result = self.db[collection].insert_one(document)
        return str(result.inserted_id)

    def insert_many(self, collection: str, documents: List[Dict[str, Any]]) -> List[str]:
        """Insert multiple documents."""
        if not self.is_connected():
            self.connect()

        result = self.db[collection].insert_many(documents)
        return [str(doc_id) for doc_id in result.inserted_ids]

    def find(self, collection: str, query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Find documents matching query."""
        if not self.is_connected():
            self.connect()

        query = query or {}
        cursor = self.db[collection].find(query)
        return list(cursor)

    def find_one(self, collection: str, query: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Find single document matching query."""
        if not self.is_connected():
            self.connect()

        query = query or {}
        return self.db[collection].find_one(query)

    def update(self, collection: str, query: Dict[str, Any], update: Dict[str, Any]) -> int:
        """Update documents matching query."""
        if not self.is_connected():
            self.connect()

        result = self.db[collection].update_many(query, {"$set": update})
        return result.modified_count

    def delete(self, collection: str, query: Dict[str, Any]) -> int:
        """Delete documents matching query."""
        if not self.is_connected():
            self.connect()

        result = self.db[collection].delete_many(query)
        return result.deleted_count

    def create_indexes(self, collection: str, indexes: List[List[tuple]]) -> None:
        """Create indexes on collection."""
        if not self.is_connected():
            self.connect()

        for index_spec in indexes:
            self.db[collection].create_index(index_spec)

    def aggregate(self, collection: str, pipeline: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Execute aggregation pipeline."""
        if not self.is_connected():
            self.connect()

        cursor = self.db[collection].aggregate(pipeline)
        return list(cursor)
