import json
import logging

import aio_pika

from app.config import get_config

logger = logging.getLogger(__name__)

_connection = None
_channel = None


async def _get_channel() -> aio_pika.abc.AbstractChannel:
    global _connection, _channel
    if _connection is None or _connection.is_closed:
        cfg = get_config()["rabbitmq"]
        _connection = await aio_pika.connect_robust(cfg["url"])
        _channel = await _connection.channel()
    elif _channel is None or _channel.is_closed:
        _channel = await _connection.channel()
    return _channel


async def publish(body: dict, priority: int = 2):
    cfg = get_config()["rabbitmq"]
    channel = await _get_channel()
    queue = await channel.declare_queue(
        cfg["queue_name"],
        durable=True,
        arguments={"x-max-priority": cfg.get("max_priority", 3)},
    )
    await channel.default_exchange.publish(
        aio_pika.Message(
            body=json.dumps(body).encode(),
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            priority=priority,
        ),
        routing_key=cfg["queue_name"],
    )
    logger.info("Published message to %s: %s", cfg["queue_name"], body)


async def close():
    global _connection, _channel
    if _connection and not _connection.is_closed:
        await _connection.close()
    _connection = None
    _channel = None
