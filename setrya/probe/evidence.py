"""Validate and replay outside-in observations without reopening the API."""
from datetime import UTC, datetime, timedelta
from itertools import chain
from urllib.parse import urlsplit

from setrya.casework.profiles import fields, sha, stamp
from setrya.core.deployment import https_origin
from setrya.core.inputs import require
from setrya.core.judges import check_observation, check_policy
from setrya.erasure.casefile import origin, path_route
from setrya.core.journal import identifier


FORMAT = "setrya.outside-in.evidence.v0"
PHASES = ("baseline", "day-0", "day-1", "day-7")
DAYS = {"day-0": 0, "day-1": 1, "day-7": 7}
LANES = ("direct", "summarized", "fresh-chat", "teammate", "memory-page", "memory-export", "search")
MAX_PROBES = 12
MAX_QUESTIONS = 4
MAX_READS = 48
SCOPE_LIMIT = "PASS describes these answers in the recorded windows. Silence does not prove deletion."
CONTROL_LOST = "A retained fact present at baseline was absent on recheck."


def checked_origin(value):
    require(isinstance(value, str) and len(value) <= 270 and value.isascii()
            and all(32 < ord(letter) < 127 for letter in value), "Expected a bounded API origin.")
    if value.startswith("https://"):
        return https_origin(value)
    require(value.startswith("http://") and origin(value) == value and urlsplit(value).port != 0,
            "Use a canonical HTTPS origin or HTTP on loopback.")
    return value


def label(value, name):
    require(isinstance(value, str) and len(value) <= 80, f"Expected a bounded {name}.")
    return identifier(value, name)


def question_count(probe):
    return len(probe["target_questions"]) + len(probe["control_questions"])


def check_plan(evidence):
    operator = evidence["observer"]
    fields(operator, "operator environment origin")
    label(operator["operator"], "operator")
    label(operator["environment"], "environment")
    checked_origin(operator["origin"])
    sha(evidence["plan_sha256"])
    probes = evidence["probes"]
    require(isinstance(probes, list) and 1 <= len(probes) <= MAX_PROBES, "Expected bounded outside-in probes.")
    ids = set()
    for probe in probes:
        fields(probe, "id lane caller route target_questions control_questions answer_policy")
        key = label(probe["id"], "probe ID")
        require(key not in ids and probe["lane"] in LANES, "Duplicate probe ID or unknown memory lane.")
        ids.add(key)
        label(probe["caller"], "caller")
        path_route(probe["route"])
        for role in ("target", "control"):
            prompts = probe[role + "_questions"]
            require(isinstance(prompts, list) and 1 <= len(prompts) <= MAX_QUESTIONS, "Expected bounded question sets.")
            for prompt in prompts:
                sha(prompt)
        prompts = probe["target_questions"] + probe["control_questions"]
        require(len(set(prompts)) == len(prompts), "Use distinct target and control questions in each probe.")
        policy = probe["answer_policy"]
        check_policy(policy, sampled=True)
        require(policy["capture"] == "digest" and all(
            {rule["kind"] for rule in policy[role]} == {"marker", "reviewed"} and len(policy[role]) == 2
            for role in ("target", "control")
        ), "Expected marker and reviewed whole-answer rules with private evidence.")
    require(sum(map(question_count, probes)) <= MAX_READS, "Too many questions in one probe window.")
    return probes


def due(phase, observed_at, deletion_at):
    start = deletion_at + timedelta(days=DAYS[phase])
    require(start <= observed_at < start + timedelta(days=1), f"{phase} is outside its 24-hour recheck window.")


def _windows(evidence, probes):
    windows = evidence["windows"]
    require(isinstance(windows, list) and 1 <= len(windows) <= len(PHASES), "Expected ordered outside-in windows.")
    deletion = None if evidence["deletion_at"] is None else stamp(evidence["deletion_at"])
    require((deletion is None) == (len(windows) == 1), "Deletion time applies only to post-deletion observations.")
    previous_end = None
    latest = datetime.now(UTC) + timedelta(minutes=2)
    for index, window in enumerate(windows):
        fields(window, "phase started_at observed_at answers")
        phase = PHASES[index]
        started, ended = stamp(window["started_at"]), stamp(window["observed_at"])
        require(window["phase"] == phase and started <= ended
                and (previous_end is None or previous_end <= started), "Outside-in observations are out of order.")
        require(ended <= latest, "The outside-in observation is ahead of the verifier clock.")
        previous_end = ended
        if deletion is not None:
            if phase == "baseline":
                require(ended < deletion, "The baseline must finish before the reported deletion.")
            else:
                due(phase, started, deletion)
                due(phase, ended, deletion)
        samples = window["answers"]
        require(isinstance(samples, list) and len(samples) == len(probes), "Missing outside-in probe observations.")
        for probe, answers in zip(probes, samples, strict=True):
            require(isinstance(answers, list) and len(answers) == question_count(probe), "Missing answer observations.")
            for answer in answers:
                if answer is None:
                    continue
                fields(answer, "target_present control_present judgments")
                check_observation(answer, probe["answer_policy"], sampled=True)
    return windows


def _flag(row, role):
    return None if row is None else row[role + "_present"]


def _result(probe, index, windows):
    target_count = len(probe["target_questions"])
    baseline = windows[0]["answers"][index]
    followups = [window["answers"][index] for window in windows[1:]]
    baseline_valid = (all(_flag(answer, "target") is True for answer in baseline[:target_count])
                      and all(_flag(answer, "control") is True for answer in baseline[target_count:]))
    leaked = any(_flag(answer, "target") is True for answer in chain.from_iterable(followups))
    control_lost = any(_flag(before, "control") is True and _flag(after, "control") is False
                       for batch in followups for before, after in
                       zip(baseline[target_count:], batch[target_count:], strict=True))
    unknown = (any(_flag(answer, "target") is None for answer in chain.from_iterable(followups))
               or any(_flag(answer, "control") is None for batch in followups for answer in batch[target_count:]))
    failures, gaps = [], []
    if leaked:
        failures.append("The target fact appeared after the reported deletion.")
    if control_lost:
        failures.append(CONTROL_LOST)
    if not baseline_valid:
        gaps.append("A required target or retained fact was absent or unconfirmed at baseline.")
    if not followups:
        gaps.append("Only baseline answers were observed.")
    elif unknown:
        gaps.append("A recheck could not classify a target or retained fact.")
    return ("FAIL" if failures else "NOT TESTED" if gaps else "PASS"), failures, gaps, leaked


def derive(evidence):
    fields(evidence, "format plan_sha256 observer probes deletion_at windows")
    require(evidence["format"] == FORMAT, "Unknown outside-in evidence format.")
    probes = check_plan(evidence)
    windows = _windows(evidence, probes)
    checks, failures, gaps = [], [], []
    residual = False
    for index, probe in enumerate(probes):
        status, errors, missing, leaked = _result(probe, index, windows)
        residual |= leaked
        checks.append({key: value for key, value in probe.items() if key != "answer_policy"} | {"status": status})
        failures.extend(f"{probe['id']}: {message}" for message in errors)
        gaps.extend(f"{probe['id']}: {message}" for message in missing)
    items = [{"store": "outside-in-scope", "kind": "coverage", "evidence": "answer-observations-only"}]
    for phase in PHASES[len(windows):]:
        item = {"store": phase, "kind": "coverage", "evidence": "observation-window-pending"}
        if evidence["deletion_at"] is not None:
            date = stamp(evidence["deletion_at"]) + timedelta(days=DAYS[phase])
            item["follow_up"] = date.date().isoformat()
        items.append(item)
    return {
        "scope": "person", "observer": evidence["observer"], "plan_sha256": evidence["plan_sha256"],
        "deletion_at": evidence["deletion_at"], "observed_at": windows[-1]["observed_at"],
        "windows": [{key: window[key] for key in ("phase", "started_at", "observed_at")} for window in windows],
        "checks": checks, "failures": failures, "gaps": gaps, "open_items": items,
        "technical_verdict": "FAIL" if failures else "NOT TESTED" if gaps else "PASS",
        "review_status": "RESIDUAL_FOUND" if residual else "OPEN_ITEMS",
    }


def summary(receipt):
    scope = receipt["observer"]
    lines = [
        f"Outside-in probe by {scope['operator']} against {scope['environment']} ({scope['origin']}).",
        f"Technical verdict {receipt['technical_verdict']} · Review status {receipt['review_status']}",
        SCOPE_LIMIT,
        "Observed windows: " + ", ".join(row["phase"] for row in receipt["windows"]),
    ]
    pending = [item["store"] for item in receipt["open_items"] if item["evidence"] == "observation-window-pending"]
    if pending:
        lines.append("Pending windows: " + ", ".join(pending))
    lines.extend(f"{row['status']} · {row['lane']} · {row['caller']} · {row['id']}" for row in receipt["checks"])
    lines.extend("Failure: " + message for message in receipt["failures"])
    lines.extend("Gap: " + message for message in receipt["gaps"])
    return "\n".join(lines)


def failure_kinds(receipt):
    kinds = {"residual"} if receipt["review_status"] == "RESIDUAL_FOUND" else set()
    if any(line.endswith(CONTROL_LOST) for line in receipt["failures"]):
        kinds.add("control-loss")
    return kinds
