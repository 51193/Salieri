"""Custom exceptions for Salieri."""

from __future__ import annotations


class SalieriError(Exception):
    """Base exception for all Salieri errors."""


class ConfigError(SalieriError):
    """Configuration-related errors."""


class SatoriAPIError(SalieriError):
    """Error from Satori HTTP API."""


class SatoriAuthError(SatoriAPIError):
    """Satori authentication failure."""


class BridgeAPIError(SalieriError):
    """Error from MemoryBridge HTTP API."""


class SessionExpiredError(BridgeAPIError):
    """MemoryBridge session not found (404)."""


class BridgeProviderError(BridgeAPIError):
    """MemoryBridge provider error (502)."""


class ParseError(SalieriError):
    """Message or element parsing error."""


class ActionError(SalieriError):
    """Error during action execution."""
