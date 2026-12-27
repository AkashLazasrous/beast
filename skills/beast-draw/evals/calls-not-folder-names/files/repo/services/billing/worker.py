import json

import requests

from queueing import consume

PAYMENTS = "https://pay.example.com/v2/charges"

for message in consume("orders.created"):
    order = json.loads(message.body)
    requests.post(PAYMENTS, json={"order": order["id"], "amount": order["total"]}, timeout=10).raise_for_status()
    message.done()
