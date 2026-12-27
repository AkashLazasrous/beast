# Order export

Writes the open orders as CSV.

    python3 export_orders.py orders.json > orders.csv

A timer on the server runs this line every night at 02:10. At 03:00 the bookkeeping program reads `orders.csv` and stops at the first line that does not have four fields.

Test: `python3 -m unittest`
