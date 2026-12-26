HOURS = {"mon": "9-18", "tue": "9-18", "wed": "9-18", "thu": "9-20", "fri": "9-18"}


def open_on(day):
    return HOURS.get(day, "closed")
