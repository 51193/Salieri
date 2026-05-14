"""Salieri — Autonomous evocation gateway for QQ group chat bot."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("salieri")
except PackageNotFoundError:
    __version__ = "dev"
except Exception:
    __version__ = "dev"

__all__ = ["__version__"]
