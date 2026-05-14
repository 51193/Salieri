"""Structured logging helpers for Salieri."""

import datetime
import logging

__all__ = [
    "configure_logging",
    "local_deadline",
    "local_now",
    "structured_debug",
    "structured_info",
]

_LOG_FORMAT: str = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=_LOG_FORMAT)


def structured_info(logger: logging.Logger, message: str, **kwargs: object) -> None:
    extra: str = " ".join(f"{k}={v}" for k, v in kwargs.items())
    logger.info("%s %s", message, extra)


def structured_debug(logger: logging.Logger, message: str, **kwargs: object) -> None:
    extra: str = " ".join(f"{k}={v}" for k, v in kwargs.items())
    logger.debug("%s %s", message, extra)


def local_now() -> str:
    """Current local time as HH:MM:SS."""
    return datetime.datetime.now().astimezone().strftime("%H:%M:%S")


def local_deadline(seconds_from_now: float) -> str:
    """Wall-clock time ``seconds_from_now`` seconds in the future, as HH:MM:SS."""
    dt = datetime.datetime.now().astimezone() + datetime.timedelta(seconds=seconds_from_now)
    return dt.strftime("%H:%M:%S")
