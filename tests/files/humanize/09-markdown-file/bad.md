---
title: "Restore a Backup"
owner: platform-team
draft: false
---

# Restore a backup

This page shows how to restore a backup.

| Environment | Bucket | Keep for |
|:--|:--|--:|
| live | `bk-live-eu` | 35 days |

1. Stop the writer: `svc stop ledger —wait 30`
2. Restore the newest file:

   ```sh
   restore —from bk-live-eu —date “$(date -d yesterday +%F)”
   ```

3. Read the report. If tables are missing, the on-call person can help.
4. Run the command again.

When you are done, row counts should match and the writer should be running again.

Restoring takes about half an hour. See [the checklist](https://wiki.example.com/restore).
