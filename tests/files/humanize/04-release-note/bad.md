## 4.8.0 (2 December 2026)

This release makes billing faster and more reliable.

- The default `timeout` is now 10 seconds.
- The old `/v1/orders` endpoint will be removed in early 2027.
- Fixed duplicate invoices for all accounts.
- Imports are now more than twice as fast.

Restart the service, then run `migrate.sh`. If something goes wrong, you can go back to 4.7 at any time.

We also fixed printing from the mobile app.
