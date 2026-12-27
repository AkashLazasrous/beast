# tidewire

    import tidewire

    channel = tidewire.connect(url, timeout=10, retries=5)
    channel.publish("scans", body)
    channel.publish_batch("scans", bodies)

`connect` waits 10 seconds by default and tries again `retries` times. `aconnect` is the same for asyncio.

Version 1.2, saved from the website
