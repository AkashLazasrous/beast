"""Sends an order on its way."""


def send(order, bus):
    bus.publish("order-placed", {"id": order["id"], "lines": order["lines"]})
