"""Exercise the signed multi-repository assessment with ordinary receipts and checks."""

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest.mock import patch

from setrya.casework import assessment, assessment_comparison, assessment_details
from setrya.core.inputs import InvalidReport
from setrya.erasure import Answer, Artifact, run_shared
from setrya.examples.workspace import CASE, PRIVATE, RETAINED, WORKSPACE, demo, open_fixture


class AssessmentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.key = self.root / "trusted.pub"
        self.plan = self.root / "assessment-plan.json"
        self.revision = "2" * 40
        self.source = {"format": assessment.PLAN, "repositories": [
            {"name": "support", "commit": self.revision, "checks": ["review.json"],
             "receipts": ["workspace/guarded"]},
            {"name": "billing", "commit": self.revision, "checks": [], "receipts": []},
        ]}
        self.plan.write_text(json.dumps(self.source))
        self.review = {"format": "setrya.copy-review.v1", "candidate_commit": self.revision,
                       "sites": [{"status": "needs-review"}], "review_required": 1}
        self.check = self.root / "review.json"
        self.check.write_text(json.dumps(self.review))
        with patch("socket.getfqdn", side_effect=AssertionError("Loopback fixture attempted a DNS lookup.")):
            self.assertEqual(demo(self.root / "workspace", "late-write"), 0)

        def sign(data, output, *, key):
            output.write_bytes(sha256(data).digest())

        def verify(data, signature, *, key, **_):
            if key != self.key or sha256(data).digest() != signature:
                raise InvalidReport("Signature mismatch.")

        self.enterContext(patch.object(assessment.signing, "sign_bytes", side_effect=sign))
        self.enterContext(patch.object(assessment.signing, "verify_bytes", side_effect=verify))

    def test_assessment_keeps_replay_and_coverage_separate(self):
        output = self.root / "report"
        result = assessment.build(self.plan, output, key=self.key)
        self.assertEqual(len(list(output.iterdir())), 3)
        support, billing = result["repositories"]
        self.assertEqual(support["receipts"][0]["verdict"], "PASS")
        self.assertEqual(support["receipts"][0]["review"], "OPEN_ITEMS")
        self.assertEqual(support["checks"][0]["gaps"], 1)
        self.assertEqual(billing["receipts"], [])
        self.assertIn("1 of 1", assessment.verify(output, key=self.key))
        with self.assertRaisesRegex(InvalidReport, "Signature mismatch"):
            assessment.verify(output, key=self.root / "other.pub")
        path = output / assessment.SUMMARY
        path.write_bytes(path.read_bytes() + b"altered")
        with self.assertRaisesRegex(InvalidReport, "Summary differs"):
            assessment.verify(output, key=self.key)

    def test_comparison_cli_can_verify_the_approved_assessment_with_its_original_policy(self):
        with patch.object(assessment_comparison, "compare", return_value="verified") as compare:
            result = assessment.command([
                "compare", "approved", "candidate", "--client", "support", "--approved-sha256", "a" * 64,
                "--output", str(self.root / "comparison"), "--setrya-operator", "--operator-policy", "candidate.json",
                "--legacy-previous-operator", "--trusted-root", "trusted-root.json",
            ])
        self.assertEqual(result, 0)
        policies = compare.call_args.kwargs
        self.assertEqual(policies["trust"]["operator_policy"], Path("candidate.json"))
        self.assertIsNone(policies["previous_trust"]["operator_policy"])
        self.assertTrue(policies["previous_trust"]["setrya_operator"])

    def test_mismatched_coverage_candidate_is_rejected_before_signing(self):
        self.review["candidate_commit"] = "3" * 40
        self.check.write_text(json.dumps(self.review))
        output = self.root / "report"
        with self.assertRaisesRegex(InvalidReport, "candidate differs"):
            assessment.build(self.plan, output, key=self.key)
        self.assertFalse(output.exists())

    def test_repeated_inputs_cannot_inflate_counts(self):
        output = self.root / "report"
        first = self.source["repositories"][0]
        duplicate = copytree(self.root / "workspace/guarded", self.root / "duplicate-receipt")
        manifest = duplicate / "erasure-receipt.json"
        manifest.write_text(json.dumps(json.loads(manifest.read_bytes()), indent=4))
        first["receipts"].append("duplicate-receipt")
        self.plan.write_text(json.dumps(self.source))
        with self.assertRaisesRegex(InvalidReport, "Duplicate receipt evidence digest"):
            assessment.build(self.plan, output, key=self.key)
        first["receipts"].pop()
        second_path = self.root / "same-review.json"
        second_path.write_text(json.dumps(self.review, indent=4))
        first["checks"].append(second_path.name)
        self.plan.write_text(json.dumps(self.source))
        with self.assertRaisesRegex(InvalidReport, "Duplicate coverage report digest"):
            assessment.build(self.plan, output, key=self.key)
        self.assertFalse(output.exists())

    def test_release_comparison_identifies_observed_gains_losses_and_residuals(self):
        behavior = replace(CASE, scan_stores=("handoffs",))

        def record(guarded, case, output):
            with open_fixture(shared=True, guarded=guarded) as (subject, app, items):
                def scan(target, store):
                    return {WORKSPACE} if app.inspect(target, store, WORKSPACE).target_present else set()

                app.scan = scan
                if not guarded:
                    app.db.execute("INSERT INTO notes VALUES ('secondary', '1', ?)", (PRIVATE,))
                    app.db.commit()
                return run_shared(subject, case=case, application=app, external_items=items, output=output,
                                  mode="late-write", cancel_hold=app.cancel_and_drain)

        self.source["client"] = "northline"
        self.source["repositories"] = self.source["repositories"][:1]
        baseline = self.root / "prior-receipt"
        self.assertEqual(record(True, behavior, baseline)["technical_verdict"], "PASS")
        self.source["repositories"][0]["receipts"] = [baseline.name]
        self.plan.write_text(json.dumps(self.source))
        previous = self.root / "previous"
        assessment.build(self.plan, previous, key=self.key)
        approved = sha256((previous / assessment.REPORT).read_bytes()).hexdigest()
        candidate_receipt = self.root / "current-receipt"
        case = replace(behavior, artifacts=(CASE.artifacts[0], CASE.artifacts[2], Artifact("notes", "secondary", "delete")))
        self.assertEqual(record(False, case, candidate_receipt)["technical_verdict"], "FAIL")
        self.source["repositories"][0]["receipts"] = [candidate_receipt.name]
        self.plan.write_text(json.dumps(self.source))
        candidate = self.root / "candidate"
        result = assessment.build(self.plan, candidate, key=self.key)
        self.assertIn(["scan", "handoffs"], result["repositories"][0]["receipts"][0]["details"]["observed"])
        output = self.root / "comparison"
        options = {"client": "northline", "output": output, "trust": {"key": self.key}, "key": self.key}
        with self.assertRaisesRegex(InvalidReport, "independently approved digest"):
            assessment_comparison.compare(previous, candidate, approved_sha256="0" * 64, **options)
        review = assessment_comparison.compare(previous, candidate, approved_sha256=approved, **options)
        self.assertIn("SEND BACK FOR REVIEW", review)
        self.assertIn("New observed coverage\n\n- Copy notes/secondary (delete)", review)
        self.assertIn("Lost observed coverage\n\n- Copy notes/team-calendar (preserve)", review)
        self.assertNotIn("Scanner handoffs", review)
        self.assertIn("FAIL · RESIDUAL_FOUND · Erased data found", review)
        self.assertIn("Owner platform-team · Due ", review)
        self.assertIn("a copy or an answer that should have been erased", (output / assessment_comparison.CUSTOMER).read_text())
        self.assertEqual(assessment_comparison.verify(output, key=self.key), review)
        (output / assessment_comparison.CUSTOMER).write_text("A different customer summary.")
        with self.assertRaisesRegex(InvalidReport, "attachment differs"):
            assessment_comparison.verify(output, key=self.key)

    def test_release_comparison_holds_a_passing_candidate_with_weaker_checks(self):
        self.source["client"] = "northline"
        self.source["repositories"] = self.source["repositories"][:1]
        repo = self.source["repositories"][0]
        route_review = {"format": "setrya.route-coverage.v1", "candidate_commit": self.revision,
                        "surfaces": [{"status": "NOT TESTED"}]}
        self.check.write_text(json.dumps(route_review))
        previous_checks = ("route-one.json", "route-two.json")
        for path in previous_checks:
            (self.root / path).write_text(json.dumps({**route_review, "surfaces": [{"status": "PASS", "id": path}]}))
        for name, mode, samples, checks in (("approved", "late-write", 3, list(previous_checks)),
                                              ("candidate", "deletion", 1, [self.check.name])):
            raw = self.root / f"{name}-receipt"
            with open_fixture(shared=True) as (subject, app, _):
                receipt = run_shared(subject, case=replace(CASE, samples=samples), application=app,
                                     output=raw, mode=mode, cancel_hold=app.cancel_and_drain)
            self.assertEqual(receipt["technical_verdict"], "PASS")
            repo.update(receipts=[raw.name], checks=checks)
            self.plan.write_text(json.dumps(self.source))
            assessment.build(self.plan, self.root / name, key=self.key)
        review = assessment_comparison.compare(
            self.root / "approved", self.root / "candidate", client="northline",
            approved_sha256=sha256((self.root / "approved" / assessment.REPORT).read_bytes()).hexdigest(),
            output=self.root / "approval", trust={"key": self.key}, key=self.key,
        )
        self.assertIn("SEND BACK FOR REVIEW", review)
        self.assertIn("3 → 1 samples", review)
        self.assertIn("Delayed worker on /workspaces/", review)
        self.assertIn("setrya.route-coverage.v1 · 1 of 1 need review", review)
        self.assertIn("setrya.route-coverage.v1 · 1 missing from the candidate assessment", review)

    def test_compare_detects_removed_route_rows_in_a_retained_report(self):
        self.source["client"] = "northline"
        self.source["repositories"] = self.source["repositories"][:1]
        self.source["repositories"][0]["receipts"] = ["observed"]
        with open_fixture(shared=True) as (subject, app, _):
            run_shared(subject, case=CASE, application=app, mode="deletion", output=self.root / "observed")
        self.plan.write_text(json.dumps(self.source))
        route_review = {"format": "setrya.route-coverage.v1", "candidate_commit": self.revision, "surfaces": []}

        def write_report(name, paths, *, add_journal=False):
            rows = [{"component": "support", "path": path, "surface": "/answer", "status": "PASS"} for path in paths]
            self.check.write_text(json.dumps({**route_review, "surfaces": rows}))
            checks = [self.check.name]
            if add_journal:
                journal = self.root / "journal-check.json"
                journal.write_text(json.dumps({"status": "NOT TESTED", "boundaries": []}))
                checks.append(journal.name)
            self.source["repositories"][0]["checks"] = checks
            self.plan.write_text(json.dumps(self.source))
            assessment.build(self.plan, self.root / name, key=self.key)

        write_report("approved", ["a.py", "b.py"])
        approved = self.root / "approved"
        digest = sha256((approved / assessment.REPORT).read_bytes()).hexdigest()
        for lane, paths, lost in (("empty", [], 2), ("replacement", ["a.py", "c.py"], 1),
                                  ("same", ["b.py", "a.py"], 0), ("journal", ["a.py", "b.py"], 0)):
            with self.subTest(lane=lane):
                candidate = self.root / lane
                write_report(lane, paths, add_journal=lane == "journal")
                review = assessment_comparison.compare(
                    approved, candidate, client="northline", approved_sha256=digest, output=self.root / f"review-{lane}",
                    trust={"key": self.key}, key=self.key,
                )
                if lost:
                    self.assertIn("SEND BACK FOR REVIEW", review)
                    self.assertIn(f"setrya.route-coverage.v1 · {lost} checked entries lost", review)
                elif lane == "journal":
                    self.assertIn("SEND BACK FOR REVIEW", review)
                    self.assertIn("No journal boundaries were observed", review)
                else:
                    self.assertIn("READY FOR APPROVAL", review)

    def _build_client(self, label, bundle):
        self.source["client"] = "northline"
        self.source["repositories"] = self.source["repositories"][:1]
        self.source["repositories"][0].update(receipts=[bundle.name], checks=[])
        self.plan.write_text(json.dumps(self.source))
        output = self.root / label
        assessment.build(self.plan, output, key=self.key)
        return output

    def _compare(self, approved, candidate, **kwargs):
        output = self.root / f"review-{candidate.name}"
        review = assessment_comparison.compare(
            approved, candidate, client="northline",
            approved_sha256=sha256((approved / assessment.REPORT).read_bytes()).hexdigest(),
            output=output, trust={"key": self.key}, key=self.key, **kwargs,
        )
        self.assertEqual(assessment_comparison.verify(output, key=self.key), review)
        return review

    def test_comparison_treats_query_role_as_observed_coverage(self):
        variant = "What was recorded in the shared handoff?"
        for label, role in (("approved", "control"), ("candidate", "target")):
            bundle = self.root / f"receipt-{label}"
            with open_fixture(shared=True) as (subject, app, _):
                read = app.read

                def observe(target, caller, conversation, question):
                    requested = CASE.questions() if question == variant else (question,)
                    answers = [read(target, caller, conversation, text).text for text in requested]
                    return Answer(caller, conversation, CASE.route, question, PRIVATE in answers, RETAINED in answers)

                app.read = observe
                case = replace(CASE, judges=None, **{role + "_variants": (variant,)})
                self.assertEqual(run_shared(subject, case=case, application=app, mode="deletion", output=bundle)
                                 ["technical_verdict"], "PASS")
            self._build_client(label, bundle)

        review = self._compare(self.root / "approved", self.root / "candidate")
        self.assertIn("SEND BACK FOR REVIEW", review)
        new, lost = review.split("### Lost observed coverage")
        digest = sha256(variant.encode()).hexdigest()[:12]
        self.assertIn(f"question {digest}, erased target · 0 → 3 samples", new)
        self.assertIn(f"question {digest}, retained control · 3 → 0 samples", lost)

    def test_legacy_assessment_verifies_but_query_roles_need_review(self):
        bundle = self.root / "receipt"
        with open_fixture(shared=True) as (subject, app, _):
            run_shared(subject, case=CASE, application=app, mode="deletion", output=bundle)

        original = assessment_details._drill_surfaces

        def legacy_surfaces(*args):
            return {(*row[:-2], row[-1]) if row[0] == "query" else row for row in original(*args)}

        with patch.object(assessment_details, "_drill_surfaces", side_effect=legacy_surfaces):
            previous = self._build_client("approved", bundle)
        self.assertIn("1 PASS", assessment.verify(previous, key=self.key))

        candidate = self._build_client("candidate", bundle)
        result = self._compare(previous, candidate)
        self.assertIn("SEND BACK FOR REVIEW", result)
        self.assertIn("A supplied assessment lacks query roles.", result)

    def test_comparison_requires_review_for_changed_http_behavior_even_with_a_pin(self):
        pin = {"format": "setrya.deployment-record.v1", "environment": "staging", "origin": "https://app.example",
               "tls_sha256": "a" * 64, "build_id": "same-build"}
        project = assessment._receipt
        approved = None
        for label, digest in (("approved", "a" * 64), ("unchanged", "a" * 64), ("changed", "b" * 64)):
            with self.subTest(label=label):
                bundle = self.root / f"receipt-{label}"
                with open_fixture(shared=True) as (subject, app, _):
                    receipt = run_shared(subject, case=CASE, application=app, mode="deletion", output=bundle)
                self.assertEqual(receipt["technical_verdict"], "PASS")

                def record_deployment(*args, **kwargs):
                    row = project(*args, **kwargs)
                    row["details"]["deployment"] = {"record": pin, "behavior_sha256": digest,
                                                     "deployment_sha256": "c" * 64, "status": "verified"}
                    return row

                with patch.object(assessment, "_receipt", side_effect=record_deployment):
                    directory = self._build_client(label, bundle)
                if approved is None:
                    approved = directory
                    continue
                review = self._compare(approved, directory, expected_deployment=pin)
                if label == "unchanged":
                    self.assertIn("READY FOR APPROVAL", review)
                    self.assertNotIn("Changed deployment observations", review)
                else:
                    self.assertIn("SEND BACK FOR REVIEW", review)
                    self.assertIn("The HTTP behavior SHA-256 changed.", review)
                    self.assertIn("Behavior SHA-256 " + "a" * 64, review)
                    self.assertIn("Behavior SHA-256 " + "b" * 64, review)

    def test_pinned_comparison_keeps_outside_in_evidence_separate(self):
        from setrya.probe.demo import demo as probe_demo

        pin = {"format": "setrya.deployment-record.v1", "environment": "staging", "origin": "https://app.example",
               "tls_sha256": "a" * 64, "build_id": "same-build"}
        original = assessment._receipt
        self.source["client"] = "northline"
        self.source["repositories"][0]["receipts"].append("probes/guarded/receipt")
        self.plan.write_text(json.dumps(self.source))
        probe_demo(self.root / "probes")

        def deployment(*args, **kwargs):
            row = original(*args, **kwargs)
            if row["profile"] != "outside-in":
                row["details"]["deployment"] = {"record": pin, "behavior_sha256": "b" * 64,
                                                "deployment_sha256": "c" * 64, "status": "verified"}
            return row

        previous, candidate = self.root / "previous", self.root / "candidate"
        with patch.object(assessment, "_receipt", side_effect=deployment):
            assessment.build(self.plan, previous, key=self.key)
            assessment.build(self.plan, candidate, key=self.key)
        self.assertIn("SEND BACK FOR REVIEW", self._compare(previous, candidate, expected_deployment=pin))
        self.source["repositories"][0]["receipts"].pop(0)
        self.plan.write_text(json.dumps(self.source))
        with self.assertRaisesRegex(InvalidReport, "No receipt with deployment evidence"):
            assessment.build(self.plan, self.root / "probe-only", key=self.key, expected_deployment=pin)
