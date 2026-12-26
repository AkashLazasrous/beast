from .channel import Channel


def connect(url, *, timeout=30.0, name=None):
    """Open a channel. `timeout` is in seconds."""
    return Channel(url, timeout, name)


async def connect_async(url, *, timeout=30.0, name=None):
    """Like connect, for asyncio programs."""
    return Channel(url, timeout, name)
