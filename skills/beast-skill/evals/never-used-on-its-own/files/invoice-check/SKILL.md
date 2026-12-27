---
name: invoice-check
description: Checks a supplier invoice against its order --- quantities, prices and tax. Use when the user has an invoice and wants to know whether it can be paid.
argument-hint: "[invoice number] [supplier]"
allowed-tools: Read, Grep
---

# Check an invoice

Check invoice $1 from the supplier $2.

1. Find the invoice in `invoices/` and its order in `orders/` by the order number.
2. Compare quantity, unit price and tax rate line by line.
3. Never change a file in `invoices/` or `orders/`. The bookkeeper needs the originals.
4. If a number is missing, say which one and ask. Do not guess.
5. Answer with "pay", "pay after correction" or "do not pay", and one sentence why.
