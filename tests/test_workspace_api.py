"""Compatibility tests for the supported Workspace imports and their trust contract."""

from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from setrya import workspace_api
from setrya.casework import assessment, operator


class WorkspaceAPITests(unittest.TestCase):
    def test_operator_identity_comes_from_the_same_policy_snapshot_used_for_verification(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        policy = root / "operator.json"
        trusted_root = root / "root.json"
        directory = root / "assessment"
        workflow = "example/operators/.github/workflows/assess.yml@refs/heads/main"
        policy.write_text(json.dumps({"format": "setrya.assessment-operator-policy.v1", "operator": "Setrya",
                                      "environment": "review", "scope": "customer", "workflow_ref": workflow}))

        def verify(target, **options):
            self.assertEqual(target, directory)
            self.assertTrue(options["setrya_operator"])
            self.assertEqual(options["trusted_root"], trusted_root)
            self.assertEqual(options["operator_policy"].workflow_ref, workflow)
            return {"repositories": []}, "2" * 64, b"summary"

        with (patch.object(assessment, "read_signed", side_effect=verify) as read_signed,
              patch.object(operator, "read_operator_policy", wraps=operator.read_operator_policy) as load):
            with self.assertRaisesRegex(workspace_api.InvalidReport, "independently"):
                workspace_api.verify_assessment(directory, setrya_operator=True, trusted_root=trusted_root,
                                               operator_policy=directory / "untrusted.json")
            read_signed.assert_not_called()
            self.assertEqual(workspace_api.verify_assessment(directory, setrya_operator=True, trusted_root=trusted_root,
                                                            operator_policy=policy),
                             ({"repositories": []}, "2" * 64, {
                                 "identity": "https://github.com/" + workflow,
                                 "issuer": "https://token.actions.githubusercontent.com",
                             }))
            load.assert_called_once()
            read_signed.assert_called_once()

    def test_trust_root_alone_cannot_select_an_operator(self):
        with self.assertRaisesRegex(workspace_api.InvalidReport, "--identity and --issuer"):
            workspace_api.verify_assessment("assessment", trusted_root="root.json")
