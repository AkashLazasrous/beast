import unittest
from publisher import publish


class Client:
    def __init__(self, fails):
        self.fails, self.sent = fails, []

    def send(self, m):
        if self.fails:
            self.fails -= 1
            raise ConnectionError("down")
        self.sent.append(m)
        return "ok"


class T(unittest.TestCase):
    def test_retry(self):
        c = Client(2)
        self.assertEqual(publish(c, {"id": 1}, sleep=lambda s: None), "ok")


if __name__ == "__main__":
    unittest.main()
