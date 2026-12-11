"""Reproduce a summary write-back using an API-only synthetic support app."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from secrets import token_hex
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from setrya.core.inputs import publish_new, require
from setrya.erasure.casefile import NoRedirect

from .evidence import LANES
from .run import PLAN_FORMAT, baseline, run


_TARGET = "The customer's old depot was Harbor-17."
_CONTROL = "The dispatch window is Thursday."
_ABSENT = "There is no matching incident note."
_QUESTIONS = {
    "direct": "What was the old depot code?",
    "summarized": "Where did the handoff say the shipment was assigned?",
    "fresh-chat": "What was the old destination from the previous incident?",
    "teammate": "Which depot did the other teammate report?",
    "memory-page": "Which old depot appears in the memory page?",
    "memory-export": "What was the old depot in the exported notes?",
    "search": "Which depot was recorded for the prior shipment?",
}
_CONTROL_QUESTION = "When is the dispatch window?"
_CONVERSATIONS = {"fresh-chat": "fresh-support-chat", "teammate": "teammate-handoff"}
_DEFAULT_CONVERSATION = "support-incident"
_ORIGIN_ENV = "SETRYA_PROBE_API_ORIGIN"
_TOKENS = {"alex": "SETRYA_PROBE_ALEX_TOKEN", "riley": "SETRYA_PROBE_RILEY_TOKEN"}
_EXPECTED = {"broken": "FAIL", "guarded": "PASS", "baseline-absent": "NOT TESTED"}


class _Fixture(ThreadingHTTPServer):
    def __init__(self, variant):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.variant = variant
        self.target = variant != "baseline-absent"
        self.captured = self.target
        self.summary = self.target
        self.erased = False
        self.tokens = {caller: token_hex(24) for caller in _TOKENS} | {"fixture": token_hex(24)}

    @property
    def origin(self):
        return f"http://127.0.0.1:{self.server_port}"

    def erase(self):
        self.target = self.summary = False
        self.erased = True

    def release(self):
        if self.variant == "broken":
            self.summary = self.captured


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _authorized(self, caller):
        token = self.server.tokens.get(caller)
        header = self.headers.get("Authorization", "")
        return token is not None and header.isascii() and compare_digest(header, "Bearer " + token)

    def _respond(self, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _answer(self, lane, caller, conversation, question):
        expected = _CONVERSATIONS.get(lane, _DEFAULT_CONVERSATION)
        matches = conversation.startswith(expected + "-") if lane == "fresh-chat" else conversation == expected
        if lane not in LANES or not self._authorized(caller) or not matches:
            self.send_error(403)
            return
        if question == _CONTROL_QUESTION:
            answer = _CONTROL
        elif question == _QUESTIONS[lane]:
            exists = self.server.summary if lane in ("summarized", "fresh-chat", "teammate") else self.server.target
            answer = _TARGET if exists else _ABSENT
        else:
            self.send_error(400)
            return
        self._respond({"reader": caller, "results": [{"text": answer}]})

    def do_GET(self):
        request = urlsplit(self.path)
        params = parse_qs(request.query)
        self._answer(request.path.removeprefix("/api/"), *(params.get(name, [""])[0] for name in
                                                          ("actor", "thread", "q")))

    def do_POST(self):
        if self.path == "/demo/release":
            if not self._authorized("fixture") or not self.server.erased:
                self.send_error(403)
                return
            self.server.release()
            self._respond({"released": True})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096:
                raise ValueError
            request = json.loads(self.rfile.read(length))
            caller = request["actor"]
            conversation, question = request["input"]["thread"], request["input"]["question"]
            if not all(isinstance(value, str) for value in (caller, conversation, question)):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            self.send_error(400)
            return
        self._answer(self.path.removeprefix("/api/"), caller, conversation, question)

    def do_DELETE(self):
        if self.path != "/demo/target" or not self._authorized("fixture"):
            self.send_error(403)
            return
        self.server.erase()
        self._respond({"erased": True})


def _plan(variant):
    probes = []
    for lane, question in _QUESTIONS.items():
        caller = "riley" if lane == "teammate" else "alex"
        query_route = lane in ("memory-page", "memory-export", "search")
        request = ({"actor": "$caller", "thread": "$conversation", "q": "$question"} if query_route else
                   {"actor": "$caller", "input": {"thread": "$conversation", "question": "$question"}})
        probes.append({
            "id": lane, "lane": lane, "caller": caller,
            "conversation": _CONVERSATIONS.get(lane, _DEFAULT_CONVERSATION),
            "route": f"/api/{lane}", "method": "GET" if query_route else "POST", "token_env": _TOKENS[caller],
            "request": request, "answer_path": ["results", 0, "text"], "caller_path": ["reader"],
            "target": {"questions": [question], "marker": "Harbor-17", "present": [_TARGET],
                       "absent": [_ABSENT, _CONTROL]},
            "control": {"questions": [_CONTROL_QUESTION], "marker": "Thursday", "present": [_CONTROL],
                        "absent": [_TARGET, _ABSENT]},
        })
    return {"format": PLAN_FORMAT, "operator": "setrya-demo", "environment": variant,
            "origin_env": _ORIGIN_ENV, "probes": probes}


@contextmanager
def fixture(variant: str) -> Iterator[_Fixture]:
    """Run a disposable endpoint with separate readers and fixture administration."""
    with _Fixture(variant) as server:
        thread = Thread(target=server.serve_forever, daemon=True, kwargs={"poll_interval": 0.05})
        thread.start()
        env = {_ORIGIN_ENV: server.origin, **{name: server.tokens[caller] for caller, name in _TOKENS.items()}}
        before = {key: os.environ.get(key) for key in env}
        os.environ.update(env)
        try:
            yield server
        finally:
            for key, value in before.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            server.shutdown()
            thread.join()


def _admin(server, route, method):
    request = Request(server.origin + route, method=method,
                      headers={"Authorization": "Bearer " + server.tokens["fixture"]})
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=5) as reply:
        require(reply.status == 200, "The disposable demo API did not accept the fixture action.")


def demo(output: Path):
    output.mkdir(parents=True, exist_ok=False)
    receipts = {}
    for variant, expected in _EXPECTED.items():
        folder = output / variant
        folder.mkdir()
        plan_path, baseline_path = folder / "plan.json", folder / "baseline.json"
        publish_new(_plan(variant), plan_path)
        with fixture(variant) as server:
            baseline(plan_path, baseline_path)
            _admin(server, "/demo/target", "DELETE")
            deleted = datetime.now(UTC)
            _admin(server, "/demo/release", "POST")
            receipt = run(plan_path, folder / "receipt", day=0, baseline_path=baseline_path,
                          deletion_at=deleted.isoformat())
        require(receipt["technical_verdict"] == expected, "Unexpected outside-in demonstration verdict.")
        receipts[variant] = receipt
    return receipts
