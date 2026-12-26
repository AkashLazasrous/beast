import os

import psycopg

DATABASE = os.environ["STOCK_DATABASE_URL"]


def reserve(lines):
    with psycopg.connect(DATABASE) as db:
        for line in lines:
            db.execute("update stock set reserved = reserved + %s where article = %s", (line["quantity"], line["article"]))
