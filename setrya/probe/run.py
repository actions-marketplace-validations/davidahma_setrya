"""Run explicitly configured outside-in answer requests with a small JSON adapter."""
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
from secrets import token_hex
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from setrya.casework import profiles
from setrya.core.inputs import InvalidReport, read_regular_bytes, require, publish_new, unique_fields
from setrya.core.judges import AnswerJudges, Marker, ReviewedAnswers, consensus
from setrya.erasure.casefile import NoRedirect, envname, path_route, strings
from setrya.receipt_format import RECEIPT

from . import PROFILE
from .evidence import FORMAT, LANES, MAX_PROBES, MAX_QUESTIONS, PHASES, check_plan, checked_origin, derive, due, label


PLAN_FORMAT = "setrya.outside-in.plan.v0"
_PLAN_LIMIT = 65536
_BODY_LIMIT = 131072
_HTTP_TIMEOUT = 5
_SUBSTITUTIONS = ("$question", "$conversation", "$caller")


def _stamp(value):
    try:
        return profiles.stamp(value).astimezone(UTC)
    except (ValueError, OverflowError):
        raise InvalidReport("Supply an ISO timestamp with a timezone for reported deletion.") from None


def _hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _fact(value):
    profiles.fields(value, "questions marker present absent")
    questions = strings(value["questions"], "outside-in questions", maximum=MAX_QUESTIONS)
    present, absent = (strings(value[key], f"reviewed {key} replies") for key in ("present", "absent"))
    marker = value["marker"]
    require(isinstance(marker, str) and 0 < len(marker) <= 1024 and all(marker not in reply for reply in absent),
            "Use a bounded marker that is absent from every reviewed negative reply.")
    return questions, (Marker(marker), ReviewedAnswers(present, absent))


def _template(value, bindings, depth=0):
    require(depth <= 8, "Request mapping is too deeply nested.")
    if isinstance(value, dict):
        return {key: _template(child, bindings, depth + 1) for key, child in value.items()}
    if isinstance(value, list):
        return [_template(child, bindings, depth + 1) for child in value]
    return bindings.get(value, value) if isinstance(value, str) else value


def _members(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from _members(child)
    elif isinstance(value, list):
        for child in value:
            yield from _members(child)
    else:
        yield value


def _decode(raw):
    def reject_constant(_):
        raise ValueError("Non-finite JSON value.")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields, parse_constant=reject_constant)


def _token(token_env):
    if token_env is None:
        return None
    value = os.environ.get(envname(token_env))
    require(isinstance(value, str) and 0 < len(value) <= 4096 and value.isascii()
            and all(32 < ord(char) < 127 for char in value), "A configured probe bearer token is missing or invalid.")
    return value


@dataclass(frozen=True)
class Probe:
    record: dict
    target: tuple
    control: tuple
    judges: AnswerJudges
    conversation: str
    method: str
    request: dict
    answer_path: list
    caller_path: list
    token: str | None


def _response_path(path):
    require(isinstance(path, list) and 1 <= len(path) <= 8 and all(
        isinstance(key, str) and 0 < len(key) <= 80 or type(key) is int and 0 <= key < 256 for key in path
    ), "Use a bounded JSON response path.")
    return path


def _prepare(row):
    profiles.fields(row, "id lane caller conversation route method request answer_path caller_path target control", ("token_env",))
    probe_id = label(row["id"], "probe ID")
    caller = label(row["caller"], "caller")
    conversation = label(row["conversation"], "conversation")
    route = path_route(row["route"])
    require(row["lane"] in LANES and row["method"] in ("GET", "POST"), "Unknown probe lane or read method.")
    template = row["request"]
    require(isinstance(template, dict), "Use a JSON request mapping.")
    _template(template, {})
    require(row["lane"] in ("memory-page", "memory-export") or "$question" in _members(template),
            "Map the $question into a question-driven API request.")
    if row["method"] == "GET":
        require(all(isinstance(value, (str, int, bool)) for value in template.values()),
                "Use flat query parameter mappings for a GET probe.")
    answer_path, caller_path = _response_path(row["answer_path"]), _response_path(row["caller_path"])
    require(answer_path != caller_path, "Map the serving caller separately from the answer.")
    target, target_judges = _fact(row["target"])
    control, control_judges = _fact(row["control"])
    require(all(judge[0].value not in question for judge in (target_judges, control_judges)
                for question in target + control), "Keep the fact markers out of the probe questions.")
    judges = AnswerJudges(target_judges, control_judges)
    record = {
        "id": probe_id, "lane": row["lane"], "caller": caller, "route": route, "answer_policy": judges.spec(),
        "target_questions": list(map(_hash, target)), "control_questions": list(map(_hash, control)),
    }
    return Probe(record, target, control, judges, conversation, row["method"], template, answer_path, caller_path,
                 _token(row.get("token_env")))


def load(path):
    raw = read_regular_bytes(path, "outside-in plan", _PLAN_LIMIT)
    try:
        plan = _decode(raw)
    except (ValueError, RecursionError):
        raise InvalidReport("Use bounded JSON with unique fields for the outside-in plan.") from None
    profiles.fields(plan, "format operator environment origin_env probes")
    require(plan["format"] == PLAN_FORMAT and isinstance(plan["probes"], list)
            and 1 <= len(plan["probes"]) <= MAX_PROBES, "Choose a supported plan with a bounded probe list.")
    observer = {"operator": label(plan["operator"], "operator"),
                "environment": label(plan["environment"], "environment"),
                "origin": checked_origin(os.environ.get(envname(plan["origin_env"])))}
    probes = [_prepare(row) for row in plan["probes"]]
    evidence = {"format": FORMAT, "plan_sha256": sha256(raw).hexdigest(), "observer": observer,
                "probes": [probe.record for probe in probes], "deletion_at": None, "windows": []}
    check_plan(evidence)
    return evidence, probes


def _path(value, segments):
    for segment in segments:
        if isinstance(segment, str) and isinstance(value, dict):
            value = value[segment]
        elif type(segment) is int and isinstance(value, list):
            value = value[segment]
        else:
            return None
    return value


def _read_response(response, deadline):
    # read1 yields after one underlying read, so a body that trickles data cannot
    # continually refresh the socket's inactivity timeout.
    raw = bytearray()
    while len(raw) <= _BODY_LIMIT and monotonic() < deadline:
        chunk = response.read1(min(8192, _BODY_LIMIT + 1 - len(raw)))
        if not chunk:
            return raw if monotonic() < deadline else None
        raw.extend(chunk)
    return None


def _answer(opener, endpoint, probe, question, window, index):
    conversation = probe.conversation
    if probe.record["lane"] == "fresh-chat":
        conversation = f"{conversation}-{window}-{index + 1}"
    values = dict(zip(_SUBSTITUTIONS, (question, conversation, probe.record["caller"]), strict=True))
    params = _template(probe.request, values)
    route = endpoint + probe.record["route"]
    body = None
    if probe.method == "GET" and params:
        route += "?" + urlencode(params)
    elif probe.method == "POST":
        body = json.dumps(params, ensure_ascii=True, allow_nan=False).encode("utf-8")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if probe.token is not None:
        headers["Authorization"] = "Bearer " + probe.token
    request = Request(route, data=body, headers=headers, method=probe.method)
    try:
        deadline = monotonic() + _HTTP_TIMEOUT
        with opener.open(request, timeout=_HTTP_TIMEOUT) as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                return None
            raw = _read_response(response, deadline)
        if raw is None:
            return None
        response = _decode(raw)
        if _path(response, probe.caller_path) != probe.record["caller"]:
            return None
        value = _path(response, probe.answer_path)
        if not isinstance(value, str):
            return None
        judged = probe.judges.inspect(value)
    except HTTPError as error:
        error.close()
        return None
    except (OSError, HTTPException, ValueError, KeyError, IndexError, RecursionError):
        return None
    policy = probe.record["answer_policy"]
    return {"judgments": judged, **{role + "_present": consensus(judged[role], policy[role])
                                    for role in ("target", "control")}}


def _now():
    return datetime.now(UTC)


def _read_window(current, probes, phase, now):
    started = now()
    deletion = _stamp(current["deletion_at"]) if phase != "baseline" else None
    if deletion is not None:
        due(phase, started, deletion)
    # No redirects, environment proxies, arbitrary headers or network-supplied credentials.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    endpoint = current["observer"]["origin"]
    window = token_hex(8)
    answers = [[_answer(opener, endpoint, probe, question, window, index)
                for index, question in enumerate(probe.target + probe.control)] for probe in probes]
    ended = now()
    current["windows"].append({"phase": phase, "started_at": started.isoformat(),
                               "observed_at": ended.isoformat(), "answers": answers})
    return derive(current)


def baseline(path, output, *, now=_now):
    current, probes = load(path)
    result = _read_window(current, probes, "baseline", now)
    publish_new(current, output)
    return result


def run(path, output, *, day, baseline_path=None, prior=None, deletion_at=None, now=_now):
    phase = f"day-{day}"
    require(phase in PHASES[1:], "Choose recheck day 0, 1 or 7.")
    current, probes = load(path)
    if day == 0:
        require(baseline_path is not None and prior is None and deletion_at is not None,
                "Day 0 needs --baseline and --deletion-at.")
        previous = _decode(profiles.snapshot(Path(baseline_path)))
    else:
        require(prior is not None and baseline_path is None and deletion_at is None,
                "Day 1 and day 7 need the previous receipt directory supplied with --prior.")
        prior = Path(prior)
        original = profiles.snapshot(prior / RECEIPT)
        manifest = _decode(original)
        require(isinstance(manifest, dict) and manifest.get("profile") == PROFILE, "Expected a prior outside-in receipt.")
        raw = profiles.snapshot(prior / profiles.EVIDENCE)
        previous = _decode(raw)
        expected = profiles.derive(PROFILE, previous, sha256(raw).hexdigest(), prior)
        require(json.dumps(manifest, sort_keys=True) == json.dumps(expected, sort_keys=True),
                "Prior outside-in receipt differs from its evidence.")
    derive(previous)
    require(PHASES[len(previous["windows"]):][:1] == (phase,), "Use the immediately preceding observation window.")
    require(all(current[key] == previous[key] for key in ("plan_sha256", "observer", "probes")),
            "The previous observation uses a different probe plan or API origin.")
    current["windows"] = previous["windows"]
    current["deletion_at"] = (_stamp(deletion_at).isoformat() if day == 0 else previous["deletion_at"])
    # Validate the asserted deletion and schedule before delivering the next read requests.
    require(profiles.stamp(current["windows"][0]["observed_at"]) < _stamp(current["deletion_at"]),
            "The baseline must finish before the reported deletion.")
    with profiles.new_bundle(output) as folder:
        _read_window(current, probes, phase, now)
        return profiles.issue(PROFILE, current, folder)
