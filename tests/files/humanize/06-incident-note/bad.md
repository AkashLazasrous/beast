## Payment outage, 17 November 2026

At 02:14 a faulty build stopped the payment queue, and 312 payments were delayed by 47 minutes. Some customers may have been charged twice.

Build 2291 caused the problem. We rolled it back at 02:51 and restarted the broker node, which fixed it.

Teodor has added an alert for old messages and will finish the root cause analysis by 24 November. This will not happen again.
