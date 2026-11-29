import json
from pathlib import Path

import pytest

from setrya.casework import operator
from setrya.casework import assessment
from setrya.cli import main
from setrya.core.inputs import InvalidReport
from setrya.core import signing
from setrya.provenance import producer_only


def trusted_environment(monkeypatch):
    values = {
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
    for key, value in values.items():
        monkeypatch.setenv(key, value)


@pytest.mark.parametrize(("key", "value"), [
    ("GITHUB_ACTIONS", "false"),
    ("GITHUB_REPOSITORY", "fork/setrya"),
    ("GITHUB_REF", "refs/pull/2/merge"),
    ("GITHUB_EVENT_NAME", "pull_request_target"),
    ("GITHUB_WORKFLOW_REF", "davidahma/setrya/.github/workflows/other.yml@refs/heads/main"),
    ("GITHUB_WORKFLOW_SHA", "b" * 40),
])
def test_operator_execution_rejects_other_workflows(monkeypatch, key, value):
    trusted_environment(monkeypatch)
    monkeypatch.setenv(key, value)
    with pytest.raises(InvalidReport, match="designated workflow"):
        operator.execution_for_ci()


def test_operator_execution_requires_current_run_and_attempt(monkeypatch):
    trusted_environment(monkeypatch)
    assert operator.execution_for_ci() == {
        "operator": "Setrya", "environment": "synthetic-github-actions", "basis": "setrya-ci",
    }
    receipt = {"provenance": producer_only()}
    operator.require_current_ci_receipt(receipt)
    receipt["provenance"]["ci"]["run_attempt"] = "2"
    with pytest.raises(InvalidReport, match="workflow run and attempt"):
        operator.require_current_ci_receipt(receipt)


def test_operator_claim_requires_exact_signer_and_log_proof(monkeypatch, tmp_path):
    trusted_environment(monkeypatch)
    execution = operator.execution_for_ci()
    identity = {"key": None, "identity": operator.SETRYA_ASSESSMENT_IDENTITY, "issuer": operator.GITHUB_OIDC_ISSUER}
    # The policy check validates the required bundle shape. Cosign verifies the proof.
    signature = json.dumps({"verificationMaterial": {"tlogEntries": [
        {"inclusionProof": {"checkpoint": {"envelope": "test-proof"}}},
    ]}}).encode()
    operator.require_verified_execution(execution, signature, **identity, setrya_operator=True)
    for bad in ({"key": tmp_path / "local.pub"}, {"identity": "https://github.com/vendor/project"},
                {"issuer": "https://oidc.example.invalid"}):
        with pytest.raises(InvalidReport, match="exact Setrya workflow signer"):
            operator.require_verified_execution(execution, signature, **{**identity, **bad})
    with pytest.raises(InvalidReport, match="transparency log"):
        operator.require_verified_execution(execution, b'{"verificationMaterial":{"tlogEntries":[]}}', **identity)
    with pytest.raises(InvalidReport, match="synthetic assessment"):
        operator.require_verified_execution({**execution, "basis": "declared"}, signature, **identity, setrya_operator=True)


def test_workflow_assessment_binds_to_demo_run(monkeypatch, tmp_path):
    trusted_environment(monkeypatch)
    fixture = tmp_path / "fixture"
    assert main(["demo", "--output", str(fixture)]) == 0
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"format": "setrya.assessment-input.v1", "client": "setrya-synthetic", "repositories": [{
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
            assert command[command.index("--certificate-identity") + 1] == operator.SETRYA_ASSESSMENT_IDENTITY
            assert "--insecure-ignore-tlog=false" in command
        stages.append(command[1])

    monkeypatch.setattr(signing, "_cosign", cosign)
    output = tmp_path / "assessment"
    result = assessment.build(plan, output, setrya_operator=True)
    rows = {row["verdict"]: row["details"] for row in result["repositories"][0]["receipts"]}
    assert set(rows) == {"FAIL", "PASS"}
    assert rows["FAIL"]["residual"] and rows["PASS"]["open_items"]
    root = tmp_path / "trusted-root.json"
    root.write_text("{}", encoding="utf-8")
    verified, _, _ = assessment.read_signed(output, setrya_operator=True, trusted_root=root)
    assert verified == result
    assert stages == ["sign-blob", "verify-blob"]
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    with pytest.raises(InvalidReport, match="workflow run and attempt"):
        assessment.build(plan, tmp_path / "wrong-attempt", setrya_operator=True)
    assert not (tmp_path / "wrong-attempt").exists()
