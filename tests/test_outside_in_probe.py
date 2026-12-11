from copy import deepcopy
from datetime import UTC, datetime, timedelta
from importlib.resources import files
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from setrya.casework import assessment
from setrya.casework.profiles import EVIDENCE
from setrya.casework.recheck import recheck
from setrya.core.inputs import InvalidReport, publish_new
from setrya.probe import demo
from setrya.probe.evidence import LANES, derive
from setrya.probe.run import baseline, run
from setrya.receipt_format import RECEIPT
from setrya.receipts import replay


START = datetime(2026, 1, 1, 12, tzinfo=UTC)
DELETED = START + timedelta(hours=1)


class OutsideInTests(unittest.TestCase):
    def test_cli_uses_only_the_local_api_and_replays_each_verdict(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            command = subprocess.run([sys.executable, "-m", "setrya", "probe", "demo", "--output", str(folder)],
                                     check=True, text=True, capture_output=True)
            schema = json.loads(files("setrya.erasure").joinpath("receipt-v3.schema.json").read_text())
            for variant, expected, code in (("broken", "FAIL", 1), ("guarded", "PASS", 0),
                                            ("baseline-absent", "NOT TESTED", 3)):
                self.assertIn(f"{variant} · {expected}", command.stdout)
                bundle = folder / variant / "receipt"
                result = replay(bundle)
                try:
                    from jsonschema import validate
                except ImportError:
                    pass
                else:
                    validate(result, schema)
                self.assertEqual(result["technical_verdict"], expected)
                self.assertEqual([row["lane"] for row in result["checks"]], list(LANES))
                self.assertEqual(result["observer"]["operator"], "setrya-demo")
                self.assertEqual(result["review_status"], "RESIDUAL_FOUND" if variant == "broken" else "OPEN_ITEMS")
                self.assertNotIn("Harbor-17", (bundle / EVIDENCE).read_text())
                self.assertNotIn("dispatch window is Thursday", (bundle / EVIDENCE).read_text())
                verified = subprocess.run([sys.executable, "-m", "setrya", "replay", str(bundle)], text=True,
                                          capture_output=True, check=False)
                self.assertEqual(verified.returncode, code, verified.stdout + verified.stderr)
                self.assertIn("Silence does not prove deletion.", verified.stdout)
            failed = replay(folder / "broken/receipt")
            self.assertEqual({row["lane"] for row in failed["checks"] if row["status"] == "FAIL"},
                             {"summarized", "fresh-chat", "teammate"})
            plan, output, key = (folder / name for name in ("assessment-plan.json", "assessment", "issuer.key"))
            plan.write_text(json.dumps({"format": assessment.PLAN, "client": "sample",
                                        "repositories": [{"name": "app", "commit": "2" * 40, "checks": [],
                                                          "receipts": ["broken/receipt", "guarded/receipt"]}]}))
            with patch.object(assessment.signing, "sign_bytes", side_effect=lambda data, path, **_: path.write_bytes(data)):
                report = assessment.build(plan, output, key=key)
            self.assertIn("setrya-demo in guarded (declared)", (output / "summary.md").read_text().splitlines()[0])
            broken, guarded = report["repositories"][0]["receipts"]
            self.assertTrue(broken["details"]["residual"])
            self.assertEqual(guarded["review"], "OPEN_ITEMS")
            self.assertEqual([window["phase"] for window in guarded["details"]["windows"]], ["baseline", "day-0"])
            self.assertIn("Store deletion", guarded["details"]["customer_summary"])
            self.assertEqual({row[0] for row in guarded["details"]["observed"]}, {"outside-in"})
            with self.assertRaisesRegex(InvalidReport, "setrya probe run"):
                recheck(folder / "guarded/receipt", output=folder / "incompatible-recheck")

    def test_recheck_requires_the_same_authentication_identity(self):
        with TemporaryDirectory() as tmp, demo.fixture("guarded") as server:
            out = Path(tmp)
            plan, saved = out / "plan.json", out / "baseline.json"
            publish_new(demo._plan("guarded"), plan)
            baseline(plan, saved, now=lambda: START)
            demo._admin(server, "/demo/target", "DELETE")
            respond = demo._Handler._respond

            def switched(handler, payload):
                return respond(handler, dict(payload, reader="different-reader"))

            with patch.object(demo._Handler, "_respond", switched):
                receipt = run(plan, out / "guarded", day=0, baseline_path=saved, deletion_at=DELETED.isoformat(),
                              now=lambda: DELETED)
            self.assertEqual(receipt["technical_verdict"], "NOT TESTED")

    def test_day_one_and_seven_extend_ordered_replayable_observations(self):
        with TemporaryDirectory() as tmp, demo.fixture("guarded") as server:
            out = Path(tmp)
            plan = out / "plan.json"
            baseline_path = out / "baseline.json"
            publish_new(demo._plan("guarded"), plan)
            baseline(plan, baseline_path, now=lambda: START)
            demo._admin(server, "/demo/target", "DELETE")
            day_0 = run(plan, out / "day-0", day=0, baseline_path=baseline_path, deletion_at=DELETED.isoformat(),
                        now=lambda: DELETED + timedelta(minutes=1))
            self.assertEqual(day_0["open_items"][1]["follow_up"], "2026-01-02")
            with patch("setrya.probe.run._answer") as read:
                with self.assertRaisesRegex(InvalidReport, "outside its 24-hour"):
                    run(plan, out / "early", day=1, prior=out / "day-0", now=lambda: DELETED)
                read.assert_not_called()
            self.assertFalse((out / "early").exists())
            with self.assertRaisesRegex(InvalidReport, "preceding observation"):
                run(plan, out / "skipped", day=7, prior=out / "day-0", now=lambda: DELETED + timedelta(days=7))
            day_1 = run(plan, out / "day-1", day=1, prior=out / "day-0", now=lambda: DELETED + timedelta(days=1))
            self.assertEqual([item["store"] for item in day_1["open_items"]], ["outside-in-scope", "day-7"])
            # A late reappearance remains a failure even though the day 0 and day 1 answers were clean.
            server.summary = True
            day_7 = run(plan, out / "day-7", day=7, prior=out / "day-1", now=lambda: DELETED + timedelta(days=7))
            self.assertEqual(day_7, replay(out / "day-7"))
            self.assertEqual(day_7["technical_verdict"], "FAIL")
            self.assertEqual([row["phase"] for row in day_7["windows"]], ["baseline", "day-0", "day-1", "day-7"])
            self.assertEqual([item["store"] for item in day_7["open_items"]], ["outside-in-scope"])

    def test_recheck_rejects_swapped_case_and_disagrees_with_tampered_receipt(self):
        with TemporaryDirectory() as tmp, demo.fixture("guarded") as server:
            out = Path(tmp)
            initial = out / "plan.json"
            baseline_path = out / "baseline.json"
            spec = demo._plan("guarded")
            publish_new(spec, initial)
            baseline(initial, baseline_path, now=lambda: START)
            demo._admin(server, "/demo/target", "DELETE")
            day0_path = out / "day-0"
            receipt = run(initial, day0_path, day=0, baseline_path=baseline_path, deletion_at=DELETED.isoformat(),
                          now=lambda: DELETED)
            evidence = json.loads((day0_path / EVIDENCE).read_bytes())
            future = datetime.now(UTC) + timedelta(days=365)
            shift = future - DELETED
            evidence["deletion_at"] = future.isoformat()
            for window in evidence["windows"]:
                for name in ("started_at", "observed_at"):
                    window[name] = (datetime.fromisoformat(window[name]) + shift).isoformat()
            with self.assertRaisesRegex(InvalidReport, "ahead of the verifier clock"):
                derive(evidence)
            switched = out / "switched.json"
            publish_new(dict(spec, operator="different-operator"), switched)
            with patch("setrya.probe.run._answer") as read:
                with self.assertRaisesRegex(InvalidReport, "different probe plan"):
                    run(switched, out / "swapped", day=1, prior=day0_path, now=lambda: DELETED + timedelta(days=1))
                changed = deepcopy(receipt)
                changed["technical_verdict"] = "FAIL"
                (day0_path / RECEIPT).write_text(json.dumps(changed))
                with self.assertRaisesRegex(InvalidReport, "differs from its evidence"):
                    run(initial, out / "tampered", day=1, prior=day0_path, now=lambda: DELETED + timedelta(days=1))
                read.assert_not_called()
            with self.assertRaisesRegex(InvalidReport, "differs from its read-only evidence"):
                replay(day0_path)

    def test_ambiguous_api_reply_cannot_pass_and_retained_loss_fails(self):
        with TemporaryDirectory() as tmp, demo.fixture("guarded") as server:
            out = Path(tmp)
            plan, saved = out / "plan.json", out / "baseline.json"
            publish_new(demo._plan("guarded"), plan)
            baseline(plan, saved, now=lambda: START)
            demo._admin(server, "/demo/target", "DELETE")
            for reply, verdict in (("Try somewhere else", "NOT TESTED"), (demo._ABSENT, "FAIL")):
                with patch("setrya.probe.demo._CONTROL", reply):
                    receipt = run(plan, out / verdict, day=0, baseline_path=saved, deletion_at=DELETED.isoformat(),
                                  now=lambda: DELETED)
                self.assertEqual(receipt["technical_verdict"], verdict)
                self.assertEqual(receipt["review_status"], "OPEN_ITEMS")

    def test_known_control_loss_is_a_failure_even_if_target_was_missing_at_baseline(self):
        with TemporaryDirectory() as tmp, demo.fixture("baseline-absent") as server:
            out = Path(tmp)
            plan, saved = out / "plan.json", out / "baseline.json"
            publish_new(demo._plan("baseline-absent"), plan)
            baseline(plan, saved, now=lambda: START)
            demo._admin(server, "/demo/target", "DELETE")
            with patch("setrya.probe.demo._CONTROL", demo._ABSENT):
                receipt = run(plan, out / "failed", day=0, baseline_path=saved, deletion_at=DELETED.isoformat(),
                              now=lambda: DELETED)
            self.assertEqual(receipt["technical_verdict"], "FAIL")
            self.assertEqual(receipt["review_status"], "OPEN_ITEMS")
            self.assertTrue(all("retained fact" in line for line in receipt["failures"]))


if __name__ == "__main__":
    unittest.main()
