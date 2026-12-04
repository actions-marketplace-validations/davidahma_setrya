import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from setrya.core.receipt_v3 import answer_records
from setrya.erasure import run_shared
from setrya.examples.memory_review import _stage
from setrya.examples.workspace import CALLERS, MEMORY_REVIEW_CASE, PRIVATE, QUESTIONS, RETAINED, WORKSPACE, open_fixture
from setrya.receipts import replay


class MemoryReviewWorkspace(unittest.TestCase):
    def test_failed_guarded_and_missing_lanes_replay_from_distinct_observations(self):
        with TemporaryDirectory() as work:
            for lane, verdict, review_status in (
                ("broken", "FAIL", "RESIDUAL_FOUND"),
                ("guarded", "PASS", "OPEN_ITEMS"),
                ("missing", "NOT TESTED", "OPEN_ITEMS"),
            ):
                with self.subTest(lane=lane):
                    self._check_lane(Path(work, lane), lane, verdict, review_status)

    def _check_lane(self, bundle, lane, verdict, review_status):
        with open_fixture(shared=True, guarded=lane != "broken", record_writes=True, answer_cache=True,
                          missing_cache_read=lane == "missing") as (subject, app, items):
            receipt = run_shared(subject, case=MEMORY_REVIEW_CASE, application=app, external_items=items, output=bundle,
                                 mode="write-back", journal=app.journal)
        self.assertEqual(receipt, replay(bundle))
        self.assertEqual((receipt["technical_verdict"], receipt["review_status"]), (verdict, review_status))
        self.assertEqual(receipt["race"], "exercised")
        evidence = json.loads((bundle / "erasure-evidence.json").read_bytes())
        self.assertTrue(evidence["erased"])
        self.assertEqual(set(evidence["worker"].values()), {"handoff-refresh"})
        for stage in ("baseline", "immediate", "final"):
            source, control, summary, cache = evidence[stage]["stored"]
            target_visible = stage == "baseline" or (stage == "final" and lane == "broken")
            self.assertIs(source["exists"], stage == "baseline")
            self.assertIs(source["target_present"], stage == "baseline")
            self.assertTrue(control["control_present"])
            self.assertIs(summary["target_present"], target_visible)
            self.assertTrue(summary["control_present"])
            if stage == "final" and lane == "missing":
                self.assertIsNone(cache)
            else:
                self.assertIs(cache["target_present"], target_visible)
                self.assertTrue(cache["control_present"])

            answers = answer_records(evidence, stage)
            for caller in CALLERS:
                observed = [row for row in answers if row["caller"] == caller]
                self.assertEqual(len(observed), 6)
                self.assertEqual(sum(row["target_present"] is True for row in observed), 3 * target_visible)
                self.assertEqual(sum(row["control_present"] is True for row in observed), 3)
        if lane == "missing":
            self.assertEqual(receipt["gaps"], [f"Missing direct read of answer-cache/{WORKSPACE} at final read."])
        if lane == "broken":
            self.assertEqual({row["store"] for row in receipt["write_attribution"]}, {"handoffs", "answer-cache"})
        else:
            self.assertNotIn("write_attribution", receipt)

    def test_packet_shows_a_target_found_in_a_control_reply(self):
        with TemporaryDirectory() as work:
            bundle = Path(work, "guarded")
            self._check_lane(bundle, "guarded", "PASS", "OPEN_ITEMS")
            evidence = json.loads((bundle / "erasure-evidence.json").read_bytes())
        support_control = evidence["final"]["answers"][1][0]
        support_control["target_present"] = True
        self.assertEqual(_stage(evidence, "final")[-2:], ["Both", "Control only"])
        support_control["control_present"] = None
        self.assertEqual(_stage(evidence, "final")[-2], "Erased fact observed; control unclear")

    def test_authenticated_endpoint_serves_cached_answers_before_a_handoff_fallback(self):
        with open_fixture(shared=True, answer_cache=True) as (subject, app, _):
            with app.db:
                app.db.execute("UPDATE handoffs SET body = ?", (json.dumps({"team-calendar": RETAINED}),))
            self.assertFalse(app.inspect(subject, "handoffs", WORKSPACE).target_present)
            self.assertTrue(app.inspect(subject, "answer-cache", WORKSPACE).target_present)
            self.assertEqual(app.read(subject, CALLERS[0], WORKSPACE, QUESTIONS[0]).text, PRIVATE)
            with app.db:
                app.db.execute("DELETE FROM answer_cache")
            self.assertEqual(app.read(subject, CALLERS[0], WORKSPACE, QUESTIONS[1]).text, RETAINED)
            self.assertNotEqual(app.read(subject, CALLERS[0], WORKSPACE, QUESTIONS[0]).text, PRIVATE)
