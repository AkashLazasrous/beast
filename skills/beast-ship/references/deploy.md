# Deployment

For a change that goes to a running system. Each step that changes something needs its own yes.

**Before the yes,** show:
- the target: system, environment, account
- the version that runs there now, the one that replaces it, and what its users will notice
- the way back: the exact command, how long it takes, and what it does not undo, such as a changed table, a sent message or a replaced key. If none is known, that comes first. Before a migration, a copy of the data.

**After it:**
1. Wait for the run of exactly this commit, not for the newest one: `gh run list --commit SHA`, then `gh run watch ID --exit-status`. In Azure DevOps `az pipelines runs list --branch BRANCH`, then `az pipelines runs show --id ID`. A green run says that the deployment ran, not that the system works.
2. Look at the system itself. Does it report the new version? Does the changed function work once, called as its user calls it? Are there new errors in its log since that minute?
3. Compare with before: errors, waiting messages, response time, as far as they can be read. If the first real use comes later, such as a timer or a nightly run, say what has to be looked at then, and when.

**If it is broken,** offer the way back first, with its command, and wait for the yes. Look for the cause afterwards: the users are waiting.
