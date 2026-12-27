"""Loans and reservations."""
import datetime

LOAN_DAYS = 14


class Refused(Exception):
    pass


def lend(data, tool, member, today):
    """Hand a tool out. Returns the day on which it is due."""
    entry = data["tools"][tool]
    if entry.get("member"):
        raise Refused("already lent")
    if entry.get("reserved_by") not in (None, member):
        raise Refused("reserved for somebody else")
    due = today + datetime.timedelta(days=LOAN_DAYS)
    if entry.get("tested_until") and due > datetime.date.fromisoformat(entry["tested_until"]):
        raise Refused("the electrical test runs out before the loan ends")
    entry.update(member=member, due=due.isoformat(), reserved_by=None)
    return due


def give_back(data, tool):
    data["tools"][tool].update(member=None, due=None)


def reserve(data, tool, member):
    entry = data["tools"][tool]
    if entry.get("reserved_by"):
        raise Refused("already reserved")
    entry["reserved_by"] = member
