import functools


def _checked(method):
    @functools.wraps(method)
    def run(self, *args, drain=False, **kwargs):
        if drain:
            self.flush()
        return method(self, *args, **kwargs)
    return run


class Channel:
    def __init__(self, url, timeout, name):
        self.url, self.timeout, self.name, self.sent = url, timeout, name, []

    def publish(self, topic, body, *, headers=None):
        """Send one message."""
        self.sent.append((topic, body, headers))

    def publish_all(self, topic, bodies):
        """Send several messages in one call. They share one confirmation."""
        self.sent += [(topic, body, None) for body in bodies]

    def subscribe(self, topic, *, group=None, **options):
        """Read messages. Other options go to the server unchanged."""
        return iter(())

    def flush(self):
        """Wait until every message is confirmed."""

    @_checked
    def close(self, wait=True):
        """Close the channel."""
