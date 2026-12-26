import json
import os

import requests

from queueing import publish

STOCK = os.environ.get("STOCK_URL", "http://stock:8000")


def create_order(order):
    answer = requests.post(f"{STOCK}/reserve", json=order["lines"], timeout=5)
    answer.raise_for_status()
    publish("orders.created", json.dumps(order))
    return {"id": order["id"], "state": "accepted"}
