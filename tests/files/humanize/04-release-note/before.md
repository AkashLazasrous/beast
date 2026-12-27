## 4.8.0 (2 December 2026)

We're thrilled to unveil our most ambitious release yet! 🚀 Version 4.8.0 isn't just an update — it's a whole new way to think about billing.

- **Breaking:** the default `timeout` is now 10 seconds instead of 30. If your calls take longer, set `timeout` yourself before you upgrade.
- The `/v1/orders` endpoint will be removed on 31 March 2027. Until then it keeps working as before.
- Fixed duplicate invoices. This only affected accounts with more than one currency.
- Importing a 1.2 GB file took 4 minutes 10 seconds in our test, down from 10 minutes.

Run `migrate.sh` before you restart the service, not after. Once the migration has run, you cannot go back to 4.7.

Known issue: printing from the mobile app still cuts off the last column. Use the PDF export for now.
