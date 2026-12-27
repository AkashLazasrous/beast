"""Small message channels over TCP."""
from .channel import Channel
from .client import connect, connect_async as aopen
from .errors import ChannelClosed, TidewireError

__version__ = "0.8.2"
__all__ = ["connect", "aopen", "Channel", "TidewireError", "ChannelClosed", "__version__"]
