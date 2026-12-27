#!/usr/bin/env python3
"""Common business sums, each with its formula and the numbers filled in. No network, nothing is saved.

customer  what a customer brings until he leaves, against what it costs to win one
price     how many customers may leave after a price change before it costs money
payback   months until a one-time cost has come back
runway    months until the money is used up
sample    how many people each version of a test needs
"""
import argparse
import math
import re
import sys
from fractions import Fraction

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


def number(text):
    """19, 1,250.50, 5.70, 0,125, 12% (as 0.12). An exact fraction, so that no rounding error moves a limit by one."""
    raw = text.strip().replace(" ", "")
    if re.fullmatch(r"[-+]?(0,[0-9]+|[0-9]+,([0-9]{1,2}|[0-9]{4,})|[0-9]{1,3}(\.[0-9]{3})+,[0-9]+)%?", raw):  # A decimal comma: 12,5 or 1.250,50
        raw = raw.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[-+]?[0-9]{1,3}(,[0-9]{2,3})*,[0-9]{3}(\.[0-9]*)?%?", raw):  # 1,250.50 or 12,50,000
        raw = raw.replace(",", "")
    if len(raw) > 40 or not re.fullmatch(r"[-+]?([0-9]+(\.[0-9]*)?|\.[0-9]+)%?", raw):
        raise argparse.ArgumentTypeError(f"not a number: {text}")
    value = Fraction(raw.rstrip("%").rstrip("."))
    return value / 100 if raw.endswith("%") else value


def share(text):
    value = number(text)
    if not 0 < value < 1:
        raise argparse.ArgumentTypeError(f"give a share between 0% and 100%, such as 12%: {text}")
    return value


def money(x):
    x = float(x)
    return f"{x:,.2f}".rstrip("0").rstrip(".") if x == round(x) else f"{x:,.2f}"


def percent(x):
    return f"{float(x) * 100:.1f}".rstrip("0").rstrip(".") + "%"


def given(x):
    """A share as the user wrote it. Rounded, it would stand beside a result that belongs to another share."""
    return f"{round(float(x) * 100, 6):.10g}%"


def customer(a):
    left = a.price - a.cost
    print(f"Left per customer and month: {money(a.price)} - {money(a.cost)} = {money(left)}")
    if left <= 0:
        print("Every customer costs money each month. More customers make it worse.")
        return 1
    value = left / a.churn
    print(f"Stays on average: 1 / {given(a.churn)} = {float(1 / a.churn):.1f} months")
    print(f"Brings until he leaves: {money(left)} / {given(a.churn)} = {money(value)}")
    if a.win is None:
        print(f"Winning one may cost less than {money(value)}. A third of it, {money(value / 3)}, is a common safety margin.")
        return 0
    print(f"Winning one costs: {money(a.win)}. Difference: {money(value)} - {money(a.win)} = {money(value - a.win)}")
    if value <= a.win:
        print(f"Each new customer loses {money(a.win - value)}. It breaks even at a monthly loss of customers of {percent(left / a.win)}, or at {money(value)} to win one.")
        return 1
    months = math.log(1 - a.win * a.churn / left) / math.log(1 - a.churn)
    print(f"The cost is back after about {math.ceil(months)} months, counting those who leave on the way.")
    return 0


def price(a):
    old, new = a.now - a.cost, a.new - a.cost
    print(f"Left per customer and month: before {money(old)}, after {money(new)}")
    if new <= 0:
        print("At the new price every customer costs money.")
        return 1
    if old <= 0:
        print("At the old price every customer costs money, so there is nothing to lose by asking more.")
        return 0
    limit = 1 - old / new
    if a.new > a.now:
        print(f"Turning point: 1 - {money(old)} / {money(new)} = {percent(limit)}. It pays off as long as fewer than {float(Fraction(math.ceil(limit * 1000), 10)):g} of 100 customers leave because of it.")
    else:
        print(f"Turning point: {money(old)} / {money(new)} - 1 = {percent(old / new - 1)}. It pays off only if more than {float(old / new - 1) * 100:.1f} customers come for every 100 you have.")
    if a.customers:
        n = a.customers
        print(f"With {float(n):g} customers: {money(n * old)} a month now, {money(n * new)} if nobody leaves, " + (f"{math.floor(n * limit)} may leave." if a.new > a.now else f"{math.ceil(n * (old / new - 1))} more are needed."))
    print("Not counted: new customers who do not come because of the price, and those who would have left anyway.")
    return 0


def payback(a):
    if a.gain <= 0:
        print("It never comes back, because it brings nothing each month.")
        return 1
    print(f"{money(a.cost)} / {money(a.gain)} a month = {float(a.cost / a.gain):.1f} months")
    return 0


def runway(a):
    net = a.out - a.income
    print(f"Used up each month: {money(a.out)} - {money(a.income)} = {money(net)}")
    if net <= 0:
        print("No money is used up at these numbers.")
        return 0
    print(f"{money(a.cash)} / {money(net)} = {float(a.cash / net):.1f} months")
    return 0


def sample(a):
    other = a.base + a.change
    if not 0 < other < 1:
        sys.exit("The share after the change has to lie between 0% and 100%.")
    middle = (a.base + other) / 2
    middle, base, second = float(middle), float(a.base), float(other)
    n = math.ceil((1.96 * math.sqrt(2 * middle * (1 - middle)) + 0.8416 * math.sqrt(base * (1 - base) + second * (1 - second))) ** 2 / float(a.change) ** 2)
    print(f"To tell {given(a.base)} from {given(other)} (95% sure, found in 4 of 5 cases): {n:,} people for each version, {2 * n:,} together.")
    if a.visitors:
        print(f"At {float(a.visitors):g} a day that takes {math.ceil(2 * n / a.visitors)} days.")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)

    def add(name, work, needed, optional=()):
        s = sub.add_parser(name, help=work.__doc__)
        for flag, kind, text in needed:
            s.add_argument("--" + flag, type=kind, required=True, help=text)
        for flag, kind, text in optional:
            s.add_argument("--" + flag, type=kind, help=text)
        s.set_defaults(work=work)
    add("customer", customer, [("price", number, "price per month"), ("cost", number, "cost per customer and month"), ("churn", share, "share that leaves each month, such as 12%%")], [("win", number, "cost to win one customer")])
    add("price", price, [("now", number, "price today"), ("new", number, "price afterwards"), ("cost", number, "cost per customer and month")], [("customers", number, "how many you have")])
    add("payback", payback, [("cost", number, "one-time cost"), ("gain", number, "what it brings each month")])
    add("runway", runway, [("cash", number, "money in the bank"), ("out", number, "spent each month"), ("income", number, "earned each month")])
    add("sample", sample, [("base", share, "share that does it today, such as 4%%"), ("change", number, "change you want to notice, such as 1%%")], [("visitors", number, "people a day")])
    line = []
    for word in sys.argv[1:]:  # argparse takes the -1% of "--change -1%" for an option
        if line and re.fullmatch(r"--[a-z]+", line[-1]) and re.match(r"-[\d.,]", word):
            line[-1] += "=" + word
        else:
            line.append(word)
    a = p.parse_args(line)
    if a.what == "sample" and not a.change:
        p.error("the change must not be zero")
    return a.work(a)


if __name__ == "__main__":
    sys.exit(main())
