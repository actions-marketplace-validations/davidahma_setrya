"""Run the synthetic memory-deletion case and verify its reviewer packet."""

import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from shlex import join
import sys

from setrya.casework.assessment import execution_line, read_signed
from setrya.casework.profiles import decode, new_bundle, snapshot
from setrya.core.inputs import require
from setrya.core.receipt_v3 import EVIDENCE, answer_records, answer_slots, replay_bytes
from setrya.erasure.v3 import run_shared
from setrya.provenance import capture as capture_provenance
from setrya.receipt_format import RECEIPT

from . import workspace

LANES = {"broken": ("FAIL", "RESIDUAL_FOUND"), "guarded": ("PASS", "OPEN_ITEMS"),
         "missing": ("NOT TESTED", "OPEN_ITEMS")}
CLIENT = "setrya-synthetic"
SYSTEM = "setrya-synthetic-workspace"
PACKET = "reviewer-packet.md"


def capture(output):
    producer = capture_provenance(__file__, (workspace.__file__,))
    with new_bundle(output) as folder:
        for lane, expected in LANES.items():
            with workspace.open_fixture(shared=True, guarded=lane != "broken", record_writes=True,
                                        answer_cache=True, missing_cache_read=lane == "missing") as (subject, app, items):
                result = run_shared(subject, case=workspace.MEMORY_REVIEW_CASE, application=app, output=folder / lane,
                                    mode="write-back", external_items=items, journal=app.journal, provenance=producer)
            require((result["technical_verdict"], result["review_status"]) == expected,
                    f"The {lane} fixture produced an unexpected verdict or review status.")


def demo(output):
    capture(output)
    print("Two teammates read the same fictional handoff before deletion, immediately after, and after the writer drains.")
    for lane, (verdict, review) in LANES.items():
        print(f"{verdict}  {lane} · {review}")
        print("  Replay  " + join(["setrya", "replay", str(output / lane)]))
    return 0


def _fact(target, control):
    if target is None or control is None:
        return "Unknown"
    if target and control:
        return "Both"
    if target:
        return "Erased fact only"
    return "Control only" if control else "Neither"


def _stage(evidence, phase):
    rows = []
    for item in evidence[phase]["stored"]:
        if item is None:
            rows.append("Unread")
        elif not item["exists"]:
            rows.append("Key absent")
        else:
            rows.append(_fact(item["target_present"], item["control_present"]))
    targets, controls = defaultdict(set), defaultdict(set)
    for (caller, _, role, _), answer in zip(answer_slots(evidence["case"]), answer_records(evidence, phase), strict=True):
        targets[caller].add(None if answer is None else answer["target_present"])
        if role == "control":
            controls[caller].add(None if answer is None else answer["control_present"])
    for caller in evidence["case"]["callers"]:
        target, control = targets[caller], controls[caller]
        if True in target:
            rows.append(_fact(True, next(iter(control))) if len(control) == 1 and None not in control
                        else "Erased fact observed, control unclear")
        elif target == {False} and len(control) == 1:
            rows.append(_fact(False, next(iter(control))))
        else:
            rows.append("Unknown")
    return rows


def _replay(rows, evidence_dir, commit, version, execution):
    require(evidence_dir.is_dir() and not evidence_dir.is_symlink(), "Supply the synthetic evidence directory.")
    signed = {row["receipt_sha256"]: row for row in rows}
    require(len(signed) == len(LANES), "Expected exactly three signed memory-review receipts.")
    captures = []
    for lane, expected in LANES.items():
        directory = evidence_dir / lane
        require(directory.is_dir() and not directory.is_symlink(), f"Missing {lane} receipt directory.")
        raw = snapshot(directory / RECEIPT)
        row = signed.pop(sha256(raw).hexdigest(), None)
        require(row is not None and (row["verdict"], row["review"]) == expected,
                f"The {lane} receipt is outside this signed assessment.")
        receipt = replay_bytes(directory, raw)
        source = snapshot(directory / EVIDENCE)
        require(sha256(source).hexdigest() == receipt["evidence"]["sha256"] == row["evidence_sha256"],
                f"The {lane} evidence differs from this signed assessment.")
        evidence = decode(source)
        require(receipt["case"] == workspace.MEMORY_REVIEW_CASE.spec() and receipt["race"] == "exercised"
                and (receipt["technical_verdict"], receipt["review_status"]) == expected,
                f"The {lane} observations do not match the synthetic memory-review case.")
        require(receipt["provenance"]["setrya_version"] == version,
                f"The {lane} producer differs from this signed assessment.")
        if execution.get("basis") == "setrya-ci":
            require(row["commit_binding"] == "receipt-checkout"
                    and receipt["provenance"]["application"]["checkout_commit"] == commit
                    and receipt["provenance"]["ci"] == execution["ci"],
                    f"The {lane} receipt is not bound to the signed workflow and fixture checkout.")
        captures.append((receipt, evidence))
    return captures


def packet(assessment, evidence_dir, **trust):
    manifest, digest, _ = read_signed(assessment, **trust)
    execution = manifest.get("execution")
    require(manifest.get("client") == CLIENT and execution is not None
            and len(manifest["repositories"]) == 1, "Expected the signed synthetic memory-review assessment.")
    repo = manifest["repositories"][0]
    require(repo["name"] == SYSTEM, "Unexpected synthetic assessment system.")
    captures = _replay(repo["receipts"], evidence_dir, repo["commit"], manifest["setrya_version"], execution)
    broken, guarded, missing = (evidence for _, evidence in captures)
    initial = [_stage(broken, phase) for phase in ("baseline", "immediate")]
    require(all([_stage(evidence, phase) for phase in ("baseline", "immediate")] == initial
                for evidence in (guarded, missing)), "The synthetic lanes disagree before the worker drains.")
    labels = ("Source note", "Retained calendar record", "Handoff summary", "Answer cache",
              *(f"Answer as {caller}" for caller in workspace.CALLERS))
    columns = [*initial, *(_stage(evidence, "final") for _, evidence in captures)]
    baseline = ["Erased fact only", "Control only", *(["Both"] * 4)]
    clean = ["Key absent", *(["Control only"] * 5)]
    restored = ["Key absent", *baseline[1:]]
    incomplete = [*clean[:3], "Unread", *clean[4:]]
    require(columns == [baseline, clean, restored, clean, incomplete],
            "The observed facts differ from the published synthetic scenario.")
    table = "\n".join("| " + " | ".join(row) + " |" for row in zip(labels, *columns, strict=True))
    receipts = [result for result, _ in captures]
    writer = broken["worker"]["held"]
    attributed = {(row["store"], row["turn"]) for row in receipts[0].get("write_attribution", ())}
    require(attributed == {("handoffs", writer), ("answer-cache", writer)}
            and receipts[2]["gaps"] == [f"Missing direct read of answer-cache/{workspace.WORKSPACE} at final read."],
            "The broken or missing lane differs from the reported synthetic scenario.")
    dates = ", ".join(f"{lane} {receipt['observed_at']}" for lane, receipt in zip(LANES, receipts, strict=True))
    commit_label = ("fixture commit" if all(row["commit_binding"] == "receipt-checkout" for row in repo["receipts"])
                    else "declared fixture commit")
    require(len(receipts[1]["open_items"]) == 1, "Expected one synthetic provider follow-up.")
    item = receipts[1]["open_items"][0]
    require(item["store"] == "provider" and item["key"] == "invocation" and item["owner"] == "platform-team"
            and item["kind"] == "configuration" and item["follow_up"] is not None,
            "Missing the synthetic provider follow-up.")
    operator_line = execution_line(manifest)
    if execution["basis"] == "declared":
        operator_line += " The local execution label applies to the assessment. Individual receipts record the producer and test files."
    return f"""# Memory deletion reviewer packet

{operator_line} Fictional workspace and accounts.

**Scope** · Setrya {manifest['setrya_version']} · {commit_label} `{repo['commit']}`.
Two authenticated callers on `{workspace.ROUTE}`, with three samples per question in each stage.
Observation completion times in UTC were {dates}. Each lane measures one deletion and one held writer.

| Surface | Before deletion | Before writer release | Broken after drain | Guarded after drain | Missing after drain |
| --- | --- | --- | --- | --- | --- |
{table}

The three lanes share the before-state observations shown here. “Both” means the
erased hostname and the retained launch date were observed. “Unread” means the direct read was missing. References for store reads and
answer samples are in each lane's `{EVIDENCE}`.

- **Broken · FAIL.** Reject this build. The summary and cache restored the erased fact, and both callers received it.
- **Guarded · PASS · OPEN_ITEMS.** The tested surfaces stayed clear and the control survived. Follow up with platform-team by {item['follow_up']} on provider invocation retention. Keep the overall review open until the provider item is resolved or explicitly accepted. Provider internals and backups were outside direct observation.
- **Missing · NOT TESTED.** Request the final direct cache read. Clean endpoint answers leave that store's verification open.

**Verify offline.** Use the independently approved operator policy and Sigstore trust root
or the trusted detached signer key. A detached key check verifies the signature
without transparency-log evidence. The verification command authenticates
the signed assessment, matches the three receipt digests, replays their evidence,
and regenerates this document. The browser verifies the assessment signature and
summary. Use the CLI to replay the evidence.

Assessment SHA-256 `{digest}`.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("packet", help="regenerate or check the offline reviewer packet")
    review.add_argument("assessment", type=Path)
    review.add_argument("evidence", type=Path)
    review.add_argument("--check", type=Path, help="compare against the supplied packet")
    review.add_argument("--key", type=Path, help="independently trusted detached public key")
    review.add_argument("--setrya-operator", action="store_true")
    review.add_argument("--operator-policy", type=Path)
    review.add_argument("--trusted-root", type=Path)
    opts = parser.parse_args()
    try:
        text = packet(opts.assessment, opts.evidence, key=opts.key, setrya_operator=opts.setrya_operator,
                      operator_policy=opts.operator_policy, trusted_root=opts.trusted_root)
        if opts.check is not None:
            require(text.encode() == snapshot(opts.check), "Reviewer packet differs from verified evidence.")
            print("Verified reviewer packet and replayed all three lanes.")
        else:
            print(text, end="")
    except (ValueError, OSError, RecursionError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
