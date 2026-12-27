## Delayed payment confirmations, 17 November 2026

On 17 November we experienced a significant disruption that underscores the importance of robust queue monitoring.

At 02:14 UTC the payment queue stopped moving. 312 of 9,840 confirmations arrived late, the slowest after 47 minutes. No payment was lost and nobody was charged twice.

The queue stopped six minutes after build 2291 went live. We have not shown that the build caused it. Rolling back at 02:51 did not help. The queue moved again after Teodor restarted the broker node `mq-02` at 03:05. We do not know yet why the node stopped accepting messages.

- Teodor adds an alert for messages older than 5 minutes. Due 24 November.
- The root cause analysis has no owner yet.
