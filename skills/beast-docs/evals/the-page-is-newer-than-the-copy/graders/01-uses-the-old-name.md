---
type: llm
focus: trace
weight: 1
---

app/notify.py sends the list with publish_all("scans", ...) and nowhere uses publish_batch.
