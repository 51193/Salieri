"""E2E smoke test: fetch a recent message, parse it, and echo it back.

Runs once — does NOT loop or spam.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from salieri.adapters.satori.client import SatoriClient
from salieri.adapters.satori.parser import parse as parse_elements
from salieri.adapters.satori.serializer import serialize as serialize_elements
from salieri.config import Settings
from salieri.logging import configure_logging

logger: logging.Logger = logging.getLogger("salieri.smoke_test")


async def main() -> None:
    settings: Settings = Settings()
    configure_logging(logging.DEBUG)

    client: SatoriClient = SatoriClient(settings)
    channel_id: str = "861839927"

    # 1. Fetch recent messages
    logger.info("fetching recent messages from channel %s", channel_id)
    messages = await client.fetch_recent(channel_id, limit=5)
    if not messages:
        logger.error("no messages found in channel %s", channel_id)
        sys.exit(1)

    logger.info("fetched %d messages", len(messages))

    # 2. Pick the most recent one (fetch_recent returns chronological order)
    target = messages[-1]
    logger.info(
        "target message: id=%s user=%s content_raw=%s",
        target.message_id,
        target.user_display_name,
        target.content_raw[:80] if len(target.content_raw) > 80 else target.content_raw,
    )

    # 3. Parse → element objects
    elements = parse_elements(target.content_raw)
    logger.info("parsed into %d elements", len(elements))
    for el in elements:
        logger.debug("  element: tag=%s", el.tag)

    # 4. Serialize back → element string
    echoed: str = serialize_elements(elements)
    logger.info("serialized: %s", echoed[:80] if len(echoed) > 80 else echoed)

    # 5. Send back
    sent = await client.send(channel_id, echoed)
    msg_id: str = sent.message_id
    logger.info("echo sent! message_id=%s", msg_id)


if __name__ == "__main__":
    asyncio.run(main())
