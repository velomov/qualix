"""Abstract database interface."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class DatabaseConnection(ABC):
    """Abstract base class for database connections."""

    @abstractmethod
    def connect(self) -> None:
        """Establish database connection."""
        pass

    @abstractmethod
    def disconnect(self) -> None:
        """Close database connection."""
        pass

    @abstractmethod
    def is_connected(self) -> bool:
        """Check if connected to database."""
        pass

    @abstractmethod
    def insert(self, collection: str, document: Dict[str, Any]) -> str:
        """Insert a document into collection. Returns ID of inserted document."""
        pass

    @abstractmethod
    def insert_many(self, collection: str, documents: List[Dict[str, Any]]) -> List[str]:
        """Insert multiple documents. Returns list of inserted IDs."""
        pass

    @abstractmethod
    def find(self, collection: str, query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Find documents matching query."""
        pass

    @abstractmethod
    def find_one(self, collection: str, query: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        """Find single document matching query."""
        pass

    @abstractmethod
    def update(self, collection: str, query: Dict[str, Any], update: Dict[str, Any]) -> int:
        """Update documents matching query. Returns count of updated documents."""
        pass

    @abstractmethod
    def delete(self, collection: str, query: Dict[str, Any]) -> int:
        """Delete documents matching query. Returns count of deleted documents."""
        pass

    @abstractmethod
    def create_indexes(self, collection: str, indexes: List[List[tuple]]) -> None:
        """Create indexes on collection."""
        pass

    @abstractmethod
    def aggregate(self, collection: str, pipeline: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Execute aggregation pipeline."""
        pass
