"""MemoryBridge adapter — HTTP client and session management."""

from salieri.adapters.bridge.client import BridgeClient
from salieri.adapters.bridge.session import SessionManager

__all__ = ["BridgeClient", "SessionManager"]
