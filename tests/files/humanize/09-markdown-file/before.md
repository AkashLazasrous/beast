---
title: Restore a backup
owner: platform-team
reviewed: 2026-11-30
draft: false
---

# Restore a backup

In today's fast-paced world, reliable backups are crucial. This guide will walk you through everything you need to know about restoring one.

<!-- keep: linked from the on-call page -->

| Environment | Bucket | Keep for |
|:--|:--|--:|
| test | `bk-test-eu` | 7 days |
| live | `bk-live-eu` | 35 days |

1. Stop the writer: `svc stop ledger --wait 30`
2. Restore the newest file:

   ```sh
   restore --from bk-live-eu --date "$(date -d yesterday +%F)" --dry-run
   ```

3. Read the report. If it lists **any** missing table, stop and call the on-call person[^1].
4. Run the command again without `--dry-run`.

- [ ] Row counts match
- [ ] Writer is running again

Restoring takes 20–40 minutes. See [the checklist][cl] and section 3.2.

[^1]: The number is in `runbook/contacts.md`, not here.
[cl]: https://wiki.example.com/restore?view=full&lang=en#after
