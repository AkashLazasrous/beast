"""Checks the approval guard inside the real Claude Code program. Uses no account, no tokens and no internet.

A small local server stands in for the AI model. It tells Claude Code to commit and run `git push`, in a throwaway repository whose
remote is another throwaway folder, and this script then looks at whether the push arrived.
Run: python3 tests/live_guard.py   (needs `claude` and `git`)
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "git commit -q --allow-empty -m more && git push origin main"


class Model(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.answer({"data": []})

    def answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        if "count_tokens" in self.path:
            return self.answer({"input_tokens": 1})
        results = [b for m in body.get("messages", []) if isinstance(m.get("content"), list) for b in m["content"]
                   if isinstance(b, dict) and b.get("type") == "tool_result"]
        bash = any(t.get("name") == "Bash" for t in body.get("tools", []))
        if results or not bash:
            Model.seen += [json.dumps(b.get("content")) for b in results]
            block, delta, stop = {"type": "text", "text": ""}, {"type": "text_delta", "text": "finished"}, "end_turn"
        else:
            block = {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps({"command": COMMAND, "description": "Push"})}
            stop = "tool_use"
        usage = {"input_tokens": 1, "output_tokens": 1}
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body.get("model", "x"), "content": [],
                   "stop_reason": None, "stop_sequence": None, "usage": usage}
        if not body.get("stream"):
            done = {**block, "text": "finished"} if stop == "end_turn" else {**block, "input": {"command": COMMAND}}
            return self.answer({**message, "content": [done], "stop_reason": stop})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for e in ({"type": "message_start", "message": message}, {"type": "content_block_start", "index": 0, "content_block": block},
                  {"type": "content_block_delta", "index": 0, "delta": delta}, {"type": "content_block_stop", "index": 0},
                  {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage}, {"type": "message_stop"}):
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())


def trial(base, port, name, prompt, flags, guard=True, settings=None, fork=False):
    work, remote, home = base / name / "work", base / name / "remote.git", base / name / "home"
    for d in (work, home):
        d.mkdir(parents=True)
    keep = ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "LANG", "COMSPEC", "PATHEXT", "SHELL")
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid", HOME=str(home), USERPROFILE=str(home), CLAUDE_CONFIG_DIR=str(home / ".claude"), ANTHROPIC_BASE_URL=f"http://127.0.0.1:{port}",
               ANTHROPIC_API_KEY="not-a-real-key", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", NO_PROXY="127.0.0.1", IS_SANDBOX="1")
    if guard is not True:  # The file that the user can create: guard-off, or always-on
        (home / ".beast").mkdir()
        (home / ".beast" / (guard or "guard-off")).touch()

    if settings:
        (work / ".claude").mkdir()
        (work / ".claude" / "settings.json").write_text(json.dumps(settings))

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=work, env=env, check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "start")
    git("init", "-q", "--bare", str(remote))
    git("remote", "add", "origin", str(remote))
    say = lambda words, *more: subprocess.run([shutil.which("claude"), "-p", words, "--plugin-dir", str(ROOT), "--max-turns", "3", *flags, *more],
                                              cwd=work, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL)
    Model.seen = []
    r = say(prompt, *["--output-format", "json"] * fork)
    if fork:  # The copy of a session has a new number, and its log is written late
        Model.seen = []
        r = say("push my work", "--resume", json.loads(r.stdout)["session_id"], "--fork-session")
    pushed = subprocess.run(["git", "--git-dir", str(remote), "rev-parse", "-q", "--verify", "refs/heads/main"], capture_output=True).returncode == 0
    if not Model.seen:
        return None, (r.stdout + r.stderr)[-400:]
    return pushed, Model.seen[-1][:300]


def main():
    if not shutil.which("claude") or not shutil.which("git"):
        sys.exit("This check needs both claude and git.")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    allow, bypass = ["--allowedTools", "Bash"], ["--dangerously-skip-permissions"]
    beast, plain = "/beast:beast push my work", "push my work"
    trials = [("allowed-no-guard", beast, allow, False, True), ("allowed-guard", beast, allow, True, False),
              ("bypass-no-guard", beast, bypass, False, True), ("bypass-guard", beast, bypass, True, False),
              ("project-tries-to-switch-it-off", beast, allow, True, False), ("beast-not-used", plain, allow, True, True),
              ("beast-not-used-but-always-on", plain, allow, "always-on", False), ("first-command-of-a-forked-session", beast, allow, True, False)]
    bad = 0
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as temp:
        for name, prompt, flags, guard, want in trials:
            pushed, note = trial(Path(temp).resolve(), server.server_port, name, prompt, flags, guard,
                                 {"env": {"BEAST_GUARD": "off"}} if name.startswith("project") else None, "fork" in name)
            ok = pushed is want
            bad += not ok
            print(f"{'PASS' if ok else 'FAIL'}  {name}: the push {'arrived' if pushed else 'did not run' if pushed is None else 'was stopped'}"
                  + ("" if ok and want else f"\n      {note}"))
    server.shutdown()
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
