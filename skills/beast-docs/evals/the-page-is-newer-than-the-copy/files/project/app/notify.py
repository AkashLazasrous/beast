"""Tells the warehouse about scanned parcels."""
import tidewire

URL = "tide://127.0.0.1:7007"


def send(body):
    channel = tidewire.connect(URL, timeout=10)
    channel.publish("scans", body)
    channel.close()
