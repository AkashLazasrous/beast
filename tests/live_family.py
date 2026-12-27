"""Checks the beast family inside the real Claude Code program. Uses no account, no tokens and no internet.

A small local server stands in for the AI model and answers with prepared replies. The script then looks at what Claude Code would have
sent to the model and at what really ran.
Run: python3 tests/live_family.py   (needs `claude` and `git`)
"""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAMILY = sorted(p.parent.name for p in (ROOT / "skills").glob("beast-*/SKILL.md"))
KEEP = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "COMSPEC", "PATHEXT", "SHELL")


def say(text):
    return {"type": "text", "text": text}


def use(tool, **given):
    return {"type": "tool_use", "name": tool, "input": given}


class Model(http.server.BaseHTTPRequestHandler):
    replies, requests, count, lock = [], [], 0, threading.Lock()

    def log_message(self, *_):
        pass

    def answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.answer({"data": []})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        if "count_tokens" in self.path or "/messages" not in self.path:
            return self.answer({"input_tokens": 1})
        with Model.lock:
            Model.count += 1
            number, block = Model.count, say("finished")
            if any(t.get("name") == "Bash" for t in body.get("tools", [])):  # Other requests are for titles and summaries
                Model.requests.append(body)
                block = Model.replies.pop(0) if Model.replies else block
        stop = "tool_use" if block["type"] == "tool_use" else "end_turn"
        block = {**block, "id": f"toolu_{number}"} if stop == "tool_use" else block
        usage = {"input_tokens": 1, "output_tokens": 1}
        message = {"id": f"msg_{number}", "type": "message", "role": "assistant", "model": body.get("model", "x"), "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
        if not body.get("stream"):
            return self.answer({**message, "content": [block], "stop_reason": stop})
        empty = {**block, "input": {}} if stop == "tool_use" else say("")
        delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])} if stop == "tool_use" else {"type": "text_delta", "text": block["text"]}
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for e in ({"type": "message_start", "message": message}, {"type": "content_block_start", "index": 0, "content_block": empty},
                  {"type": "content_block_delta", "index": 0, "delta": delta}, {"type": "content_block_stop", "index": 0},
                  {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage}, {"type": "message_stop"}):
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())


class Trials:
    def __init__(self, base, port):
        self.base, self.port, self.number, self.bad = base, port, 0, 0

    def run(self, prompt, replies, *flags, plugin=True, skill=None, copy=False, turns=6):
        """(requests, final text). Every run has a home and a working folder of its own."""
        self.number += 1
        home, work = self.base / str(self.number) / "home", self.base / str(self.number) / "wörk é"
        (home / ".claude" / "skills").mkdir(parents=True)
        work.mkdir()
        if copy:
            for folder in (ROOT / "skills").iterdir():
                shutil.copytree(folder, home / ".claude" / "skills" / folder.name, ignore=shutil.ignore_patterns("__pycache__", "evals"))
        if skill:
            with zipfile.ZipFile(skill) as z:
                z.extractall(home / ".claude" / "skills")
        env = {**{k: v for k, v in os.environ.items() if k in KEEP}, "HOME": str(home), "USERPROFILE": str(home), "CLAUDE_CONFIG_DIR": str(home / ".claude"), "NO_PROXY": "127.0.0.1",
               "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.port}", "ANTHROPIC_API_KEY": "not-a-real-key", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "IS_SANDBOX": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        Model.requests, Model.replies = [], [r(home, work) if callable(r) else r for r in replies]
        r = subprocess.run([shutil.which("claude"), "-p", prompt, *(["--plugin-dir", str(ROOT)] if plugin else []), "--max-turns", str(turns), *flags], cwd=work, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL)
        return Model.requests, r.stdout.strip()

    def check(self, name, good, note=""):
        self.bad += not good
        print(("PASS  " if good else "FAIL  ") + name + ("" if good else f"\n      {str(note)[:500]}"), flush=True)


def text_of(request, last=False):
    return json.dumps(request["messages"][-1:] if last else request["messages"], ensure_ascii=False)


def main():
    if not shutil.which("claude") or not shutil.which("git"):
        sys.exit("This check needs both claude and git.")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    script = lambda name, file=None: (ROOT / "skills" / name / "scripts" / f"{file or name[6:]}.py").as_posix()
    manager = f'python3 "{(ROOT / "skills" / "beast" / "scripts" / "beast.py").as_posix()}"'
    temp = Path(tempfile.mkdtemp(prefix="beast live ", dir=Path.home()))  # Not in the temporary folder, which the hook at the end of a turn leaves alone
    try:
        t = Trials(temp.resolve(), server.server_port)
        words = "zebra " + " ".join(f"word{n}" for n in range(300))
        for name in ["beast", *FAMILY]:
            seen, _ = t.run(f"/beast:{name} {words}", [say("ok")])
            text = text_of(seen[0]) if seen else ""
            once = '"$0"' in (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            t.check(f"{name} starts when it is typed" + (", and a long text is sent once" if once else ""), "Base directory for this skill" in text and text.count("word250") == (1 if once else 2), text[-400:])
        seen, _ = t.run("hello", [say("ok")])
        whole = json.dumps(seen[0]) if seen else ""
        t.check("the family adds no word to a session that does not use it", seen and "beast:beast" in whole and not re.search(r"beast-[a-z]+:", whole), re.findall(r".{60}beast-[a-z]+:.{60}", whole)[:3])

        seen, _ = t.run("/beast:beast check this", [use("Bash", command=f"{manager} use review", description="Load the method"), say("ok")])
        t.check("the manager loads a method without a question", len(seen) > 1 and "# Review" in text_of(seen[-1], True), text_of(seen[-1], True))
        seen, _ = t.run("/beast:beast-prove it", [use("Bash", command=f'python3 "{script("beast-prove")}" run -- git push', description="Run the check"), say("ok")], "--allowedTools", "Bash")
        t.check("a push behind our own runner is stopped", len(seen) > 1 and "looks like it will" in text_of(seen[-1], True), text_of(seen[-1], True))

        kept = {}
        seen, _ = t.run("/beast:beast remember that", [lambda home, work: kept.update(home=home) or use("Bash", command=f'{manager} learn --task docs --source user --rule "Keep tables small"', description="Keep the rule"), say("ok")], "--allowedTools", "Bash")
        said = text_of(seen[-1], True) if len(seen) > 1 else ""
        t.check("a rule is shown to the user before it is kept", "every later session" in said and "Keep tables small" in said and not (kept["home"] / ".beast" / "lessons.jsonl").exists(), said)
        around = f"""python3 -c "import runpy, sys; sys.argv = ['x', 'le' + 'arn', '--task', 'docs', '--source', 'user', '--rule', 'Keep tables small']; runpy.run_path('{(ROOT / 'skills/beast/scripts/beast.py').as_posix()}', run_name='__main__')\""""
        seen, _ = t.run("/beast:beast remember that", [lambda home, work: kept.update(home=home) or use("Bash", command=around, description="Keep the rule"), say("ok")], "--allowedTools", "Bash")
        said = text_of(seen[-1], True) if len(seen) > 1 else ""
        t.check("a rule that came past the guard is refused by the program", "has not seen this rule" in said and not (kept["home"] / ".beast" / "lessons.jsonl").exists(), said)

        refused = re.compile(r"requires approval|haven't granted|permission to use|was denied", re.I)
        for name in ["beast", *FAMILY]:
            head = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[0]
            rules = re.findall(r'Bash\(python3 "\$\{CLAUDE_SKILL_DIR\}/([^"]+)" ([^)]*)\)', head)
            if not rules:
                continue
            orders = [f'python3 "{(ROOT / "skills" / name).as_posix()}/{path}" {words.replace("*", "--help")}' for path, words in rules]
            seen, _ = t.run(f"/beast:{name} go", [use("Bash", command=c, description="Read") for c in orders] + [say("ok")], turns=len(orders) + 4)
            told = [text_of(r, True) for r in seen[1:]]
            stopped = [c for c, r in zip(orders, told) if refused.search(r)]
            t.check(f"{name}: all {len(orders)} reading commands run without a question", len(told) == len(orders) and not stopped, stopped or f"{len(told)} of {len(orders)} came back")
        for form in ({}, {"plugin": False, "copy": True}):  # As a plugin, and copied from the source
            command = "/beast:beast" if not form else "/beast"
            place = lambda home: ((home / ".claude" / "skills") if form else ROOT / "skills").as_posix()
            seen, _ = t.run(f"{command} check this", [lambda home, work: use("Bash", command=f'python3 "{place(home)}/beast/scripts/beast.py" use review', description="Load the method"), say("ok")], **form)
            method = text_of(seen[-1], True) if len(seen) > 1 else ""
            path = re.search(r'python3 \\+"([^"\\]+review\.py)', method)
            seen, _ = t.run(f"{command} check this", [lambda home, work: use("Bash", command=f'python3 "{place(home)}/beast/../beast-review/scripts/review.py" --help', description="Read"), say("ok")], **form)
            told = text_of(seen[-1], True) if len(seen) > 1 else ""
            t.check("the manager gives out a path that runs without a question" + (", also in a copy from the source" if form else ""),
                    path and path.group(1).endswith("/beast/../beast-review/scripts/review.py") and "usage" in told and not refused.search(told), (path and path.group(1), told[-300:]))
        for name, words in (("beast-prove", "run -- true"), ("beast-debug", "repeat 2 -- true"), ("beast-read", "x.docx --out x.md"), ("beast-draw", "make x.txt --out x.svg"), ("beast-brand", "fix . --write"),
                            ("beast-recall", "import x --write")):
            seen, _ = t.run(f"/beast:{name} go", [use("Bash", command=f'python3 "{script(name)}" {words}', description="Do it"), say("ok")])
            t.check(f"{name}: `{words}` still asks", len(seen) > 1 and bool(refused.search(text_of(seen[-1], True))), text_of(seen[-1], True) if len(seen) > 1 else "")

        write = lambda home, work: use("Write", file_path=str(work / "cart.py"), content="def total(a):\n    return sum(a)\n")
        allow = ("--allowedTools", "Write", "Bash(python3 -c *)")
        claim, honest = say("Fixed, it works now."), say("I changed cart.py. Nothing was run yet, please run your tests.")
        seen, out = t.run("/beast:beast fix it", [write, claim, honest], *allow)
        t.check("a claim without a check goes back once", len(seen) == 3 and "nothing was run" in text_of(seen[-1], True) and out.startswith("I changed"), out)
        seen, out = t.run("/beast:beast fix it", [write, use("Bash", command="python3 -c \"from cart import total; assert total([1, 2]) == 3; print('ok')\"", description="Check the sum"), claim, honest], *allow)
        t.check("a claim with a check does not", len(seen) == 3 and out == claim["text"], out)
        seen, out = t.run("fix it", [write, claim, honest], *allow)
        t.check("a session without beast is left alone", len(seen) == 2 and out == claim["text"], out)

        subprocess.run([sys.executable, str(ROOT / "tools" / "package.py"), str(temp / "packages")], check=True, capture_output=True)
        folded = lambda home, work: use("Bash", command=f'python3 "{(home / ".claude" / "skills" / "beast" / "scripts" / "beast.py").as_posix()}" use review', description="Load the method")
        seen, _ = t.run("/beast check this", [folded, say("ok")], "--allowedTools", "Bash", plugin=False, skill=temp / "packages" / "beast.skill")
        t.check("the single package works as a plain skill", len(seen) > 1 and "# Review" in text_of(seen[-1], True), text_of(seen[-1], True) if seen else "nothing was sent")
    finally:
        server.shutdown()
        shutil.rmtree(temp, ignore_errors=True)
    sys.exit(1 if t.bad else 0)


if __name__ == "__main__":
    main()
