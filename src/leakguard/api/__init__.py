"""Phase 5: read-mostly HTTP API over the findings DB (read-only) and the agent state (tickets, audit). SYNTHETIC data."""
from .app import create_app

__all__ = ["create_app"]
