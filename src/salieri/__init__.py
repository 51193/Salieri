"""Salieri — Autonomous evocation gateway for QQ group chat bot."""

import logging
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("salieri")
except PackageNotFoundError:
    __version__ = "dev"
except Exception:
    _logger = logging.getLogger("salieri")
    _logger.warning("failed to read package version, defaulting to 'dev'", exc_info=True)
    __version__ = "dev"

__all__ = ["__version__"]
