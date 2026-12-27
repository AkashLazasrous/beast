class TidewireError(Exception):
    """Every fault of this library."""


class ChannelClosed(TidewireError):
    """The channel was closed by the other side."""
