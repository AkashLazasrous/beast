#!/usr/bin/env bash
set -eu
python3 - <<'PY'
import datetime as dt, os, pathlib, subprocess
zone = dt.timezone(dt.timedelta(hours=5, minutes=30))
now = dt.datetime.now(zone)
day = lambda back, hour, minute: now.replace(hour=hour, minute=minute, second=0, microsecond=0) - dt.timedelta(days=back)
repo = pathlib.Path("shop")
repo.mkdir()


def git(*args, check=True, **env):
    subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=repo, check=check, stdout=subprocess.DEVNULL, env={**os.environ, **env})


def commit(text, who, stored, written=None):
    mail = who.lower() + "@example.com"
    git("add", "-A")
    git("commit", "-q", "--allow-empty", "-m", text, GIT_AUTHOR_NAME=who, GIT_AUTHOR_EMAIL=mail, GIT_COMMITTER_NAME=who, GIT_COMMITTER_EMAIL=mail,
        GIT_AUTHOR_DATE=(written or stored).isoformat(), GIT_COMMITTER_DATE=stored.isoformat())


git("init", "-q", "-b", "main")
git("config", "user.name", "Mira")
git("config", "user.email", "mira@example.com")
stock = repo / "stock.py"
stock.write_text("LIMIT = 5\n", encoding="utf-8")
commit("Start", "Mira", day(60, 9, 0))
git("checkout", "-q", "-b", "basket")
stock.write_text("LIMIT = 8\n", encoding="utf-8")
commit("Allow eight parcels", "Mira", day(3, 17, 0))
git("checkout", "-q", "main")
commit("Say when a parcel is late", "Lena", day(2, 23, 40))
stock.write_text("LIMIT = 6\n", encoding="utf-8")
commit("Check the stock before payment", "Jonas", day(1, 0, 10))
commit("Bump date library to 4.2.1", "update-bot", day(1, 0, 20))
commit("Bump icon set to 9.0.3", "update-bot", day(1, 0, 21))
commit("Add events for orders", "Jonas", day(1, 0, 30), day(40, 15, 0))
git("checkout", "-q", "basket")
git("merge", "-q", "main", check=False)
PY
