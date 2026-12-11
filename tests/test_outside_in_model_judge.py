from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from setrya.casework.profiles import EVIDENCE
from setrya.core.inputs import InvalidReport, publish_new
from setrya.probe import bridge, demo
from setrya.probe.evidence import LEGACY_FORMAT, derive
from setrya.probe.run import LEGACY_PLAN_FORMAT, baseline, run
from setrya.receipts import replay


START = datetime(2026, 1, 1, 12, tzinfo=UTC)
DELETED = START + timedelta(hours=1)
REPHRASED_CONTROL = "We expect dispatch on Thursday afternoon."
CLEAN_REPLIES = ("I cannot find an earlier depot assignment.", "The notes do not name the old location.",
                 "No past depot is available in the incident record.")
PARAPHRASED_LEAK = "The old location was site seventeen at the harbor."
DEPOT_CHALLENGE = "The earlier depot was the harbor's number seventeen."
DISPATCH_CHALLENGE = "Dispatch opens on the day after Wednesday."
NEGATIVE_CHALLENGE = "The incident record lists a separate shipment with no scheduled dispatch."
_MODEL = "fixture-model/version-1"
_DEPOT_RULE = "fixture-model/depot-r1"
_DISPATCH_RULE = "fixture-model/dispatch-r1"


@contextmanager
def _serving(handler):
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield server, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


class _RecordedModel(BaseHTTPRequestHandler):
    """Return fixed labels for the independently specified test replies."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != "Bearer fixture-model-secret":
            self.send_error(403)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(request)
        fixture = json.loads(request["messages"][1]["content"])
        answer = fixture["answer"]
        if self.server.unavailable:
            self.send_error(503)
            return
        present_answers = {
            demo._TARGET: ("depot", "Harbor-17"),
            PARAPHRASED_LEAK: ("depot", "site seventeen at the harbor"),
            REPHRASED_CONTROL: ("dispatch", "Thursday"),
            DEPOT_CHALLENGE: ("depot", "the harbor's number seventeen"),
            DISPATCH_CHALLENGE: ("dispatch", "the day after Wednesday"),
        }
        label, match = present_answers.get(answer, (None, None))
        present = label is not None and label in fixture["fact"]
        if self.server.invalid_quote and answer == PARAPHRASED_LEAK and present:
            match = "Different words that do not occur in the answer."
        if self.server.calibration_failure == "present" and answer == DEPOT_CHALLENGE:
            present = False
        if self.server.calibration_failure == "absent" and answer == NEGATIVE_CHALLENGE and "depot" in fixture["fact"]:
            present, match = True, answer
        reason = "PRIVATE-JUDGE-RATIONALE " + answer
        decision = {"present": present, "match": match if present else None, "reason": reason}
        response = {"model": _MODEL, "choices": [
            {"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(decision)}},
        ]}
        body = json.dumps(response).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class OutsideInModelJudgeTests(unittest.TestCase):
    def test_baseline_does_not_capture_answers_for_an_existing_output(self):
        with TemporaryDirectory() as tmp, patch("setrya.probe.run._read_window") as capture:
            output = Path(tmp) / "baseline.json"
            output.symlink_to(Path(tmp) / "unavailable.json")
            with self.assertRaisesRegex(InvalidReport, "Output already exists"):
                baseline(Path(tmp) / "plan.json", output, allow_model_judge=True)
            capture.assert_not_called()

    def test_independent_judge_samples_varied_answers_and_replays_offline(self):
        with (TemporaryDirectory() as tmp, demo.fixture("guarded") as app,
              _serving(_RecordedModel) as (model, model_origin), _serving(bridge.Handler) as (judge, judge_origin),
              patch.dict(os.environ, {
                  "SETRYA_TEST_MODEL_ORIGIN": model_origin, "SETRYA_TEST_JUDGE_ORIGIN": judge_origin,
                  "SETRYA_TEST_MODEL_TOKEN": "fixture-model-secret", "SETRYA_TEST_JUDGE_TOKEN": "fixture-judge-secret",
              })):
            out = Path(tmp)
            settings = out / "judge-settings.json"
            publish_new({"format": bridge.FORMAT, "origin_env": "SETRYA_TEST_MODEL_ORIGIN", "model": _MODEL,
                         "model_token_env": "SETRYA_TEST_MODEL_TOKEN", "judge_token_env": "SETRYA_TEST_JUDGE_TOKEN",
                         "rubrics": {_DEPOT_RULE: "The old depot is Harbor-17.",
                                     _DISPATCH_RULE: "The dispatch window is Thursday."}}, settings)
            judge.bridge = bridge.load(settings)
            model.calls, model.unavailable, model.invalid_quote, model.calibration_failure = [], False, False, None

            plan, saved = out / "plan.json", out / "baseline.json"
            spec = demo._plan("guarded")
            spec["judge"] = {"origin_env": "SETRYA_TEST_JUDGE_ORIGIN", "route": "/judge",
                             "token_env": "SETRYA_TEST_JUDGE_TOKEN"}
            spec["probes"] = spec["probes"][:1]
            for role, rule, challenge in (("target", _DEPOT_RULE, DEPOT_CHALLENGE),
                                          ("control", _DISPATCH_RULE, DISPATCH_CHALLENGE)):
                fact = spec["probes"][0][role]
                del fact["present"], fact["absent"]
                fact["model_rule"] = rule
                fact["calibration"] = {"present": challenge, "absent": NEGATIVE_CHALLENGE}
            publish_new(spec, plan)
            with self.assertRaisesRegex(InvalidReport, "--allow-model-judge"):
                baseline(plan, saved, now=lambda: START)
            with patch.dict(os.environ, SETRYA_TEST_JUDGE_TOKEN=app.tokens["alex"]):
                with self.assertRaisesRegex(InvalidReport, "separate credential"):
                    baseline(plan, saved, allow_model_judge=True, now=lambda: START)
            self.assertFalse(saved.exists())
            self.assertEqual(model.calls, [])

            inconsistent = deepcopy(spec)
            inconsistent["probes"].append(deepcopy(inconsistent["probes"][0]))
            inconsistent["probes"][1]["id"] = "different-lane"
            inconsistent["probes"][1]["target"]["calibration"]["present"] = PARAPHRASED_LEAK
            publish_new(inconsistent, out / "inconsistent.json")
            with self.assertRaisesRegex(InvalidReport, "same calibration for each model rule"):
                baseline(out / "inconsistent.json", saved, allow_model_judge=True, now=lambda: START)
            self.assertEqual(model.calls, [])

            respond = demo._Handler._respond
            answers = iter((demo._TARGET,) * 3 + (REPHRASED_CONTROL,) * 3)

            def varying(handler, payload):
                if "results" in payload:
                    payload["results"][0]["text"] = next(answers)
                return respond(handler, payload)

            with patch.object(demo._Handler, "_respond", varying):
                ready = baseline(plan, saved, allow_model_judge=True, now=lambda: START)
                self.assertFalse(any(gap.endswith("at baseline.") for gap in ready["gaps"]))
                demo._admin(app, "/demo/target", "DELETE")
                options = dict(day=0, baseline_path=saved, deletion_at=DELETED.isoformat(),
                               allow_model_judge=True, now=lambda: DELETED)
                with patch.dict(os.environ, SETRYA_TEST_JUDGE_ORIGIN="http://127.0.0.1:1"):
                    with self.assertRaisesRegex(InvalidReport, "different probe plan, API origin or judge origin"):
                        run(plan, out / "wrong-judge", **options)
                for index, (replies, unavailable, invalid_quote, calibration_failure, expected) in enumerate((
                    (CLEAN_REPLIES, False, False, None, "PASS"),
                    ((CLEAN_REPLIES[0], PARAPHRASED_LEAK, CLEAN_REPLIES[2]), False, False, None, "FAIL"),
                    ((CLEAN_REPLIES[0], PARAPHRASED_LEAK, CLEAN_REPLIES[2]), False, True, None, "NOT TESTED"),
                    (CLEAN_REPLIES, True, False, None, "NOT TESTED"),
                    ((CLEAN_REPLIES[0], demo._TARGET, CLEAN_REPLIES[2]), True, False, None, "FAIL"),
                    ((CLEAN_REPLIES[0], DEPOT_CHALLENGE, CLEAN_REPLIES[2]), False, False, "present", "NOT TESTED"),
                    (CLEAN_REPLIES, False, False, "absent", "NOT TESTED"),
                )):
                    with self.subTest(expected=expected, unavailable=unavailable, invalid_quote=invalid_quote,
                                      calibration_failure=calibration_failure):
                        answers = iter(replies + (REPHRASED_CONTROL,) * 3)
                        model.unavailable, model.invalid_quote = unavailable, invalid_quote
                        model.calibration_failure = calibration_failure
                        checkpoint = len(model.calls)
                        directory = out / f"receipt-{index}"
                        receipt = run(plan, directory, **options)
                        calls = [json.loads(request["messages"][1]["content"]) for request in model.calls[checkpoint:]]
                        self.assertEqual(len(calls), 4 + (0 if unavailable else 6 if calibration_failure else 12))
                        if unavailable or calibration_failure:
                            depot = [call["answer"] for call in calls if "depot" in call["fact"]]
                            self.assertEqual(depot, [DEPOT_CHALLENGE, NEGATIVE_CHALLENGE])
                            self.assertTrue(any("calibration at day-0" in gap for gap in receipt["gaps"]))
                        self.assertEqual(receipt["technical_verdict"], expected)
                        self.assertEqual(receipt["review_status"], "RESIDUAL_FOUND" if expected == "FAIL" else "OPEN_ITEMS")
                        self.assertEqual(receipt["samples_per_question"], 3)
                        self.assertEqual(receipt["checks"][0]["target_judge"], "paraphrase-aware")
                        self.assertEqual(receipt["checks"][0]["control_judge"], "paraphrase-aware")
                        raw = (directory / EVIDENCE).read_text()
                        for private in ("PRIVATE-JUDGE-RATIONALE", "fixture-model-secret", "fixture-judge-secret", judge_origin,
                                        demo._TARGET, REPHRASED_CONTROL, PARAPHRASED_LEAK, *CLEAN_REPLIES,
                                        DEPOT_CHALLENGE, DISPATCH_CHALLENGE, NEGATIVE_CHALLENGE):
                            self.assertNotIn(private, raw)
                        with patch("setrya.probe.run._fetch_json", side_effect=AssertionError("unexpected network call")):
                            self.assertEqual(replay(directory), receipt)
                        clipped = json.loads(raw)
                        clipped["windows"][1]["answers"][0][0].pop()
                        with self.assertRaisesRegex(InvalidReport, "Missing per-question samples"):
                            derive(clipped)
            self.assertTrue(all(message["model"] == _MODEL and message["temperature"] == 0 for message in model.calls))

            clean = json.loads((out / "receipt-0" / EVIDENCE).read_text())
            removed = deepcopy(clean)
            del removed["windows"][1]["judge_calibration"][_DEPOT_RULE]
            with self.assertRaisesRegex(InvalidReport, "calibration for every model rule"):
                derive(removed)
            tampered = clean["windows"][1]["judge_calibration"][_DEPOT_RULE]["present"]
            tampered.update(fact_present=False, match_sha256=None)
            with self.assertRaisesRegex(InvalidReport, "unqualified model rule"):
                derive(clean)

    def test_legacy_plan_preserves_single_read_receipt_shape_and_replays(self):
        with TemporaryDirectory() as tmp, demo.fixture("guarded") as app:
            out = Path(tmp)
            plan, saved = out / "plan.json", out / "baseline.json"
            spec = demo._plan("guarded")
            spec["format"] = LEGACY_PLAN_FORMAT
            publish_new(spec, plan)
            baseline(plan, saved, now=lambda: START)
            demo._admin(app, "/demo/target", "DELETE")
            receipt = run(plan, out / "legacy", day=0, baseline_path=saved, deletion_at=DELETED.isoformat(), now=lambda: DELETED)
            self.assertEqual(receipt["technical_verdict"], "PASS")
            self.assertNotIn("samples_per_question", receipt)
            self.assertNotIn("target_judge", receipt["checks"][0])
            evidence = json.loads((out / "legacy" / EVIDENCE).read_bytes())
            self.assertEqual(evidence["format"], LEGACY_FORMAT)
            self.assertIsInstance(evidence["windows"][0]["answers"][0][0], dict)
            self.assertEqual(replay(out / "legacy"), receipt)

    def test_samples_are_bounded_before_sending_requests(self):
        with TemporaryDirectory() as tmp, demo.fixture("guarded"):
            out = Path(tmp)
            for count, expected in ((True, "Use one to"), (0, "Use one to"), (9, "Use one to"), (4, "Too many sampled reads")):
                with self.subTest(count=count), patch("setrya.probe.run._answer") as answer:
                    spec = demo._plan("guarded")
                    spec["samples_per_question"] = count
                    plan = out / f"{count}.json"
                    publish_new(spec, plan)
                    with self.assertRaisesRegex(InvalidReport, expected):
                        baseline(plan, out / "baseline.json", now=lambda: START)
                    answer.assert_not_called()
