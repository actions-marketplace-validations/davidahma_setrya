import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from setrya.casework import assessment, operator
from setrya.cli import main
from setrya.core import signing
from setrya.core.inputs import InvalidReport
from setrya.provenance import producer_only


class OperatorTests(unittest.TestCase):
    def setUp(self):
        environment = {
            "GITHUB_ACTIONS": "true",
            "GITHUB_REPOSITORY": operator.SETRYA_REPOSITORY,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_SHA": "a" * 40,
            "GITHUB_WORKFLOW_SHA": "a" * 40,
            "GITHUB_WORKFLOW_REF": operator.SETRYA_ASSESSMENT_WORKFLOW_REF,
            "GITHUB_RUN_ID": "42",
            "GITHUB_RUN_ATTEMPT": "1",
        }
        self.enterContext(patch.dict(os.environ, environment))
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def test_operator_execution_rejects_other_workflows(self):
        for key, value in (
            ("GITHUB_ACTIONS", "false"),
            ("GITHUB_REPOSITORY", "fork/setrya"),
            ("GITHUB_REF", "refs/pull/2/merge"),
            ("GITHUB_EVENT_NAME", "pull_request_target"),
            ("GITHUB_WORKFLOW_REF", "davidahma/setrya/.github/workflows/other.yml@refs/heads/main"),
            ("GITHUB_WORKFLOW_SHA", "b" * 40),
        ):
            with self.subTest(variable=key), patch.dict(os.environ, {key: value}):
                with self.assertRaisesRegex(InvalidReport, "designated workflow"):
                    operator.execution_for_ci()

    def test_operator_execution_requires_current_run_and_attempt(self):
        self.assertEqual(operator.execution_for_ci(), {
            "operator": "Setrya", "environment": "synthetic-github-actions", "basis": "setrya-ci",
        })
        receipt = {"provenance": producer_only()}
        operator.require_current_ci_receipt(receipt)
        receipt["provenance"]["ci"]["run_attempt"] = "2"
        with self.assertRaisesRegex(InvalidReport, "workflow run and attempt"):
            operator.require_current_ci_receipt(receipt)

    def test_operator_claim_requires_exact_signer_and_log_proof(self):
        execution = operator.execution_for_ci()
        identity = {"key": None, "identity": operator.SETRYA_ASSESSMENT_IDENTITY, "issuer": operator.GITHUB_OIDC_ISSUER}
        # The policy check validates the required bundle shape. Cosign verifies the proof.
        signature = json.dumps({"verificationMaterial": {"tlogEntries": [
            {"inclusionProof": {"checkpoint": {"envelope": "test-proof"}}},
        ]}}).encode()
        operator.require_verified_execution(execution, signature, **identity, setrya_operator=True)
        for bad in ({"key": self.root / "local.pub"}, {"identity": "https://github.com/vendor/project"},
                    {"issuer": "https://oidc.example.invalid"}):
            with self.subTest(policy=bad), self.assertRaisesRegex(InvalidReport, "exact Setrya workflow signer"):
                operator.require_verified_execution(execution, signature, **{**identity, **bad})
        with self.assertRaisesRegex(InvalidReport, "transparency log"):
            operator.require_verified_execution(execution, b'{"verificationMaterial":{"tlogEntries":[]}}', **identity)
        with self.assertRaisesRegex(InvalidReport, "synthetic assessment"):
            operator.require_verified_execution({**execution, "basis": "declared"}, signature, **identity, setrya_operator=True)

    def test_workflow_assessment_binds_to_demo_run(self):
        fixture = self.root / "fixture"
        self.assertEqual(main(["demo", "--output", str(fixture)]), 0)
        plan = self.root / "plan.json"
        plan.write_text(json.dumps({"format": assessment.PLAN, "client": "setrya-synthetic", "repositories": [{
            "name": "setrya-synthetic-workspace", "commit": "a" * 40, "checks": [],
            "receipts": ["fixture/broken", "fixture/guarded"],
        }]}), encoding="utf-8")
        stages = []
        mock_bundle = b'{"verificationMaterial":{"tlogEntries":[{"inclusionProof":{"checkpoint":{"envelope":"fixture"}}}]}}'

        def cosign(command):
            bundle = command[command.index("--bundle") + 1]
            if command[1] == "sign-blob":
                Path(bundle).write_bytes(mock_bundle)
            else:
                self.assertEqual(command[command.index("--certificate-identity") + 1], operator.SETRYA_ASSESSMENT_IDENTITY)
                self.assertIn("--insecure-ignore-tlog=false", command)
            stages.append(command[1])

        self.enterContext(patch.object(signing, "_cosign", side_effect=cosign))
        output = self.root / "assessment"
        result = assessment.build(plan, output, setrya_operator=True)
        rows = {row["verdict"]: row["details"] for row in result["repositories"][0]["receipts"]}
        self.assertEqual(set(rows), {"FAIL", "PASS"})
        self.assertTrue(rows["FAIL"]["residual"])
        self.assertTrue(rows["PASS"]["open_items"])
        root = self.root / "trusted-root.json"
        root.write_text("{}", encoding="utf-8")
        verified, _, _ = assessment.read_signed(output, setrya_operator=True, trusted_root=root)
        self.assertEqual(verified, result)
        self.assertEqual(stages, ["sign-blob", "verify-blob"])
        with patch.dict(os.environ, GITHUB_RUN_ATTEMPT="2"), self.assertRaisesRegex(InvalidReport, "workflow run and attempt"):
            assessment.build(plan, self.root / "wrong-attempt", setrya_operator=True)
        self.assertFalse((self.root / "wrong-attempt").exists())
