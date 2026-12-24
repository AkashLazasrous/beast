import time


def publish(client, message, attempts=3, sleep=time.sleep):
    """Send a message. Raises the last error if every attempt fails."""
    for n in range(attempts):
        try:
            return client.send(message)
        except ConnectionError:
            if n == attempts - 1:
                raise
            sleep(2 ** n)
