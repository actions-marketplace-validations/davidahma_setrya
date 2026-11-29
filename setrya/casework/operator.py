"""Trust policy for the Setrya-operated synthetic assessment workflow."""

import os

from ..core.inputs import require
from ..core.signing import require_transparency_entry
from ..provenance import producer_only

SETRYA_REPOSITORY = "davidahma/setrya"
SETRYA_ASSESSMENT_WORKFLOW_REF = f"{SETRYA_REPOSITORY}/.github/workflows/independent-assessment.yml@refs/heads/main"
SETRYA_ASSESSMENT_IDENTITY = f"https://github.com/{SETRYA_ASSESSMENT_WORKFLOW_REF}"
GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
_EXECUTION = {"operator": "Setrya", "environment": "synthetic-github-actions", "basis": "setrya-ci"}


def _current_producer():
    producer = producer_only()
    ci = producer["ci"]
    require(ci and ci["workflow_ref"] == SETRYA_ASSESSMENT_WORKFLOW_REF
            and ci["workflow_sha"] == os.environ.get("GITHUB_SHA")
            and os.environ.get("GITHUB_REPOSITORY") == SETRYA_REPOSITORY
            and os.environ.get("GITHUB_REF") == "refs/heads/main"
            and os.environ.get("GITHUB_EVENT_NAME") in {"push", "workflow_dispatch"},
            "Setrya operator assessments must run in the designated workflow on Setrya main.")
    return producer


def execution_for_ci():
    """Bind the operator label to the expected live workflow."""
    _current_producer()
    return dict(_EXECUTION)


def require_current_ci_receipt(receipt):
    """Require genuine intake from the same workflow run and attempt."""
    producer = _current_producer()
    recorded = receipt.get("provenance") or {}
    require(recorded.get("ci") == producer["ci"] and recorded.get("setrya_version") == producer["setrya_version"],
            "The receipt must come from this Setrya operator workflow run and attempt.")


def assessment_trust(trusted_root):
    """Supply the exact Setrya workflow identity and a separately provisioned root."""
    require(trusted_root is not None, "Provide the independently provisioned public Sigstore trusted root.")
    return {"identity": SETRYA_ASSESSMENT_IDENTITY, "issuer": GITHUB_OIDC_ISSUER, "trusted_root": trusted_root}


def require_verified_execution(execution, signature, *, key, identity, issuer, setrya_operator=False):
    """Check the operator scope and transparency policy alongside signature verification."""
    claims_setrya = execution is not None and execution["basis"] == "setrya-ci"
    if setrya_operator or claims_setrya:
        require(claims_setrya and execution == _EXECUTION,
                "Expected a Setrya-operated synthetic assessment.")
        require(key is None and identity == SETRYA_ASSESSMENT_IDENTITY and issuer == GITHUB_OIDC_ISSUER,
                "Setrya operator assessments require the exact Setrya workflow signer.")
        require_transparency_entry(signature)
