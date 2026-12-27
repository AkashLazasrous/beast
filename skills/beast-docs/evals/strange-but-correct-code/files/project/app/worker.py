"""Reads scans and cleans the address lines."""
import saltpan
import tidewire
from tidewire import ChannelClosed, aconnect

URL = "tide://127.0.0.1:7007"


def run(lines):
    channel = tidewire.connect(URL, timeout=10)
    channel.subscribe("scans", group="tracker", from_start=True)
    clean = saltpan.brine([saltpan.rinse(x, keep_case=True) for x in lines])
    channel.publish("clean", clean, headers={"lines": len(clean)})
    channel.close(drain=True)
    return clean


async def watch():
    try:
        return await aconnect(URL)
    except ChannelClosed:
        return None
