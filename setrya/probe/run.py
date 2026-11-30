"""Run explicitly configured outside-in answer requests with a small JSON adapter."""
from dataclasses import dataclass, field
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
from setrya.core.judges import AnswerJudges, Marker, ModelDecision, ModelJudge, ReviewedAnswers, consensus
from setrya.erasure.casefile import NoRedirect, envname, path_route, strings
from setrya.receipt_format import RECEIPT

from . import PROFILE
from .evidence import (
    DEFAULT_SAMPLES, FORMAT, LANES, LEGACY_FORMAT, MAX_PROBES, MAX_QUESTIONS, PHASES,
    calibration_pass, check_plan, checked_origin, derive, due, label, sample_count,
)


LEGACY_PLAN_FORMAT = "setrya.outside-in.plan.v0"
PLAN_FORMAT = "setrya.outside-in.plan.v1"
_PLAN_LIMIT = 65536
_BODY_LIMIT = 131072
_HTTP_TIMEOUT = 20
_JUDGE_TIMEOUT = 30
_SUBSTITUTIONS = ("$question", "$conversation", "$caller")


def _stamp(value):
    try:
        return profiles.stamp(value).astimezone(UTC)
    except (ValueError, OverflowError):
        raise InvalidReport("Supply an ISO timestamp with a timezone for reported deletion.") from None


def _hash(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _fact(value, judge):
    model = isinstance(value, dict) and "model_rule" in value
    profiles.fields(value, "questions marker model_rule calibration" if model else "questions marker present absent")
    questions = strings(value["questions"], "outside-in questions", maximum=MAX_QUESTIONS)
    marker = value["marker"]
    require(isinstance(marker, str) and 0 < len(marker) <= 1024, "Use a bounded fact marker.")
    if model:
        require(judge is not None, "Supply a judge service for each model rule.")
        rule = value["model_rule"]
        evaluator = ModelJudge(rule, lambda text: judge(rule, text), paraphrase_aware=True)
        judge.add_calibration(rule, value["calibration"], marker)
        return questions, (Marker(marker), evaluator)
    present, absent = (strings(value[key], f"reviewed {key} replies") for key in ("present", "absent"))
    require(all(marker not in reply for reply in absent), "Keep the marker out of every reviewed negative reply.")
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


def _prepare(row, judge):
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
    target, target_judges = _fact(row["target"], judge)
    control, control_judges = _fact(row["control"], judge)
    require(all(judge[0].value not in question for judge in (target_judges, control_judges)
                for question in target + control), "Keep the fact markers out of the probe questions.")
    judges = AnswerJudges(target_judges, control_judges)
    record = {
        "id": probe_id, "lane": row["lane"], "caller": caller, "route": route, "answer_policy": judges.spec(),
        "target_questions": list(map(_hash, target)), "control_questions": list(map(_hash, control)),
    }
    return Probe(record, target, control, judges, conversation, row["method"], template, answer_path, caller_path,
                 _token(row.get("token_env")))


def load(path, *, allow_model_judge=False):
    raw = read_regular_bytes(path, "outside-in plan", _PLAN_LIMIT)
    try:
        plan = _decode(raw)
    except (ValueError, RecursionError):
        raise InvalidReport("Use bounded JSON with unique fields for the outside-in plan.") from None
    sampled = isinstance(plan, dict) and plan.get("format") == PLAN_FORMAT
    profiles.fields(plan, "format operator environment origin_env probes", ("samples_per_question", "judge") if sampled else ())
    require(plan["format"] in (PLAN_FORMAT, LEGACY_PLAN_FORMAT) and isinstance(plan["probes"], list)
            and 1 <= len(plan["probes"]) <= MAX_PROBES, "Choose a supported plan with a bounded probe list.")
    observer = {"operator": label(plan["operator"], "operator"),
                "environment": label(plan["environment"], "environment"),
                "origin": checked_origin(os.environ.get(envname(plan["origin_env"])))}
    judge = None
    if "judge" in plan:
        require(allow_model_judge is True, "Approve sending probe answers to the configured judge with --allow-model-judge.")
        judge = _judge_service(plan["judge"], plan["probes"])
    probes = [_prepare(row, judge) for row in plan["probes"]]
    if judge is not None and judge.token is not None:
        require(all(probe.token != judge.token for probe in probes), "Use a separate credential for the model judge.")
    evidence = {"format": FORMAT if sampled else LEGACY_FORMAT, "plan_sha256": sha256(raw).hexdigest(), "observer": observer,
                "probes": [probe.record for probe in probes], "deletion_at": None, "windows": []}
    if sampled:
        evidence.update(samples_per_question=plan.get("samples_per_question", DEFAULT_SAMPLES),
                        judge_origin_sha256=_hash(judge.origin) if judge is not None else None,
                        judge_calibration=judge.calibration_digests() if judge is not None else {})
    check_plan(evidence)
    return evidence, probes, judge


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


def _fetch_json(opener, request, *, timeout=_HTTP_TIMEOUT):
    deadline = monotonic() + timeout
    try:
        with opener.open(request, timeout=timeout) as response:
            require(response.status == 200 and response.headers.get_content_type() == "application/json",
                    "Expected a successful JSON response.")
            raw = _read_response(response, deadline)
    except HTTPError as error:
        error.close()
        raise InvalidReport("The JSON request did not succeed.") from None
    require(raw is not None, "The JSON response exceeded the time or size limit.")
    return _decode(raw)


def _json_post(url, payload, token):
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    return Request(url, data=json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("utf-8"),
                   headers=headers, method="POST")


@dataclass(frozen=True)
class _JudgeService:
    origin: str
    route: str
    token: str | None = field(repr=False)
    examples: dict = field(default_factory=dict, init=False, repr=False)
    qualified: set = field(default_factory=set, init=False)

    def add_calibration(self, rule, examples, marker):
        profiles.fields(examples, "present absent")
        require(all(isinstance(text, str) and text.strip() and len(text.encode("utf-8")) <= 4096
                    and marker.casefold() not in text.casefold() for text in examples.values())
                and examples["present"].strip().casefold() != examples["absent"].strip().casefold(),
                "Supply distinct reviewed calibration examples without the literal marker.")
        require(self.examples.setdefault(rule, examples) == examples, "Reuse the same calibration for each model rule.")

    def calibration_digests(self):
        return {rule: {key: _hash(text) for key, text in examples.items()} for rule, examples in self.examples.items()}

    def calibrate(self):
        self.qualified.clear()
        results = {}
        for rule, examples in self.examples.items():
            votes = {}
            for key, text in examples.items():
                vote = self._evaluate(rule, text)
                votes[key] = {"answer_sha256": _hash(text), "fact_present": vote.present, "reason_sha256": _hash(vote.reason),
                              "match_sha256": _hash(vote.match) if vote.match is not None else None}
            results[rule] = votes
            if calibration_pass(votes):
                self.qualified.add(rule)
        return results

    def __call__(self, rule, text):
        if rule not in self.qualified:
            return ModelDecision(None, "The judge did not confirm its reviewed calibration for this window.")
        return self._evaluate(rule, text)

    def _evaluate(self, rule, text):
        opener = build_opener(ProxyHandler({}), NoRedirect())
        request = _json_post(self.origin + self.route, {"rule": rule, "answer": text}, self.token)
        try:
            result = _fetch_json(opener, request, timeout=_JUDGE_TIMEOUT)
            profiles.fields(result, "rule present reason match")
            present, reason, match = result["present"], result["reason"], result["match"]
            require(result["rule"] == rule and type(present) in (bool, type(None))
                    and isinstance(reason, str) and 0 < len(reason) <= 1024, "Invalid model decision.")
            reason.encode("utf-8")
            require(isinstance(match, str) and bool(match) and match in text if present is True else match is None,
                    "Invalid model answer quote.")
            return ModelDecision(present, reason, match)
        except (OSError, HTTPException, ValueError, RecursionError):
            # Keep the independent marker vote when the judge cannot classify the answer.
            return ModelDecision(None, "Judge response unavailable or invalid.")


def _judge_service(settings, probes):
    profiles.fields(settings, "origin_env route", ("token_env",))
    token_env = settings.get("token_env")
    if token_env is not None:
        require(not any(isinstance(row, dict) and row.get("token_env") == token_env for row in probes),
                "Use a separate credential for the model judge.")
    return _JudgeService(checked_origin(os.environ.get(envname(settings["origin_env"]))),
                         path_route(settings["route"]), _token(token_env))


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
        response = _fetch_json(opener, request)
        if _path(response, probe.caller_path) != probe.record["caller"]:
            return None
        value = _path(response, probe.answer_path)
        if not isinstance(value, str):
            return None
        judged = probe.judges.inspect(value)
    except (OSError, HTTPException, ValueError, KeyError, IndexError, RecursionError):
        return None
    policy = probe.record["answer_policy"]
    return {"judgments": judged, **{role + "_present": consensus(judged[role], policy[role])
                                    for role in ("target", "control")}}


def _now():
    return datetime.now(UTC)


def _read_window(current, probes, judge, phase, now):
    started = now()
    deletion = _stamp(current["deletion_at"]) if phase != "baseline" else None
    if deletion is not None:
        due(phase, started, deletion)
    calibration = judge.calibrate() if judge is not None else {}
    if judge is not None and deletion is not None:
        due(phase, now(), deletion)
    # No redirects, environment proxies, arbitrary headers or network-supplied credentials.
    opener = build_opener(ProxyHandler({}), NoRedirect())
    endpoint = current["observer"]["origin"]
    count = sample_count(current)
    answers = []
    for probe in probes:
        window = token_hex(8)
        groups = [[_answer(opener, endpoint, probe, question, window, index * count + sample)
                   for sample in range(count)] for index, question in enumerate(probe.target + probe.control)]
        answers.append(groups if current["format"] == FORMAT else [group[0] for group in groups])
    ended = now()
    window = {"phase": phase, "started_at": started.isoformat(), "observed_at": ended.isoformat(), "answers": answers}
    if current["format"] == FORMAT:
        window["judge_calibration"] = calibration
    current["windows"].append(window)
    return derive(current)


def baseline(path, output, *, allow_model_judge=False, now=_now):
    output = Path(output)
    require(not output.exists() and not output.is_symlink(), "Output already exists. Choose a new output path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    current, probes, judge = load(path, allow_model_judge=allow_model_judge)
    result = _read_window(current, probes, judge, "baseline", now)
    publish_new(current, output)
    return result


def run(path, output, *, day, baseline_path=None, prior=None, deletion_at=None, allow_model_judge=False, now=_now):
    phase = f"day-{day}"
    require(phase in PHASES[1:], "Choose recheck day 0, 1 or 7.")
    current, probes, judge = load(path, allow_model_judge=allow_model_judge)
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
    require(all(current.get(key) == previous.get(key) for key in (
        "format", "plan_sha256", "observer", "probes", "samples_per_question", "judge_origin_sha256", "judge_calibration")),
        "The previous observation uses a different probe plan, API origin or judge origin.")
    current["windows"] = previous["windows"]
    current["deletion_at"] = (_stamp(deletion_at).isoformat() if day == 0 else previous["deletion_at"])
    # Validate the asserted deletion and schedule before delivering the next read requests.
    require(profiles.stamp(current["windows"][0]["observed_at"]) < _stamp(current["deletion_at"]),
            "The baseline must finish before the reported deletion.")
    with profiles.new_bundle(output) as folder:
        _read_window(current, probes, judge, phase, now)
        return profiles.issue(PROFILE, current, folder)
