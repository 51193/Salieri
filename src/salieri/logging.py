"""Structured logging helpers for Salieri."""

import logging

__all__ = ["configure_logging", "structured_debug", "structured_info"]

_LOG_FORMAT: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=_LOG_FORMAT)


def structured_info(logger: logging.Logger, message: str, **kwargs: object) -> None:
    extra: str = " ".join(f"{k}={v}" for k, v in kwargs.items())
    logger.info("%s %s", message, extra)


def structured_debug(logger: logging.Logger, message: str, **kwargs: object) -> None:
    extra: str = " ".join(f"{k}={v}" for k, v in kwargs.items())
    logger.debug("%s %s", message, extra)
