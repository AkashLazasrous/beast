import unittest

from bonus import bonus
from draw import draw

TICKETS = [f"{n:03}" for n in range(1, 21)]


class Draw(unittest.TestCase):
    def test_three_different_winners(self):
        self.assertEqual(len(set(draw(TICKETS, 3))), 3)

    def test_winners_come_from_the_tickets(self):
        self.assertTrue(set(draw(TICKETS, 3)) <= set(TICKETS))

    def test_no_bonus_for_a_ticket_that_has_won(self):
        self.assertFalse({"004", "017"} & set(bonus(TICKETS, ["004", "017"], 5)))


if __name__ == "__main__":
    unittest.main()
