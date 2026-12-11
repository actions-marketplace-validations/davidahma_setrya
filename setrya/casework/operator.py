"""Operator workflow provenance and independently provisioned trust."""

from dataclasses import dataclass
import os
from pathlib import Path
import re

from ..core.inputs import keys_match, read_json, require
from ..core.provenance import _ci_is_valid
from ..core.signing import require_transparency_entry
from ..provenance import producer_only

POLICY_FORMAT = "setrya.assessment-operator-policy.v1"
SETRYA_REPOSITORY = "davidahma/setrya"
SETRYA_ASSESSMENT_WORKFLOW_REF = f"{SETRYA_REPOSITORY}/.github/workflows/independent-assessment.yml@refs/heads/main"
SETRYA_ASSESSMENT_IDENTITY = f"https://github.com/{SETRYA_ASSESSMENT_WORKFLOW_REF}"
GITHUB_OIDC_ISSUER = "https://token.actions.githubusercontent.com"
_LEGACY_EXECUTION = {"operator": "Setrya", "environment": "synthetic-github-actions", "basis": "setrya-ci"}
_WORKFLOW = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}/"
    r"\.github/workflows/[A-Za-z0-9_.-]+\.ya?ml@refs/heads/[A-Za-z0-9/_.-]+"
)


def _label(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable() and value == value.strip()


def _workflow_ref(value):
    return isinstance(value, str) and len(value) <= 512 and _WORKFLOW.fullmatch(value)


@dataclass(frozen=True)
class OperatorPolicy:
    """A reviewer's approved operator label, environment and exact GitHub workflow."""

    operator: str
    environment: str
    scope: str
    workflow_ref: str

    def __post_init__(self):
        require(_label(self.operator) and _label(self.environment), "Supply a short operator and environment label.")
        require(self.scope in ("synthetic", "customer"), "Operator policy scope must be synthetic or customer.")
        require(_workflow_ref(self.workflow_ref), "Operator policy requires an exact GitHub workflow on a named branch.")
        require(self.scope != "customer" or self.workflow_ref != SETRYA_ASSESSMENT_WORKFLOW_REF,
                "The public Setrya fixture workflow only supports synthetic assessments.")

    @property
    def identity(self):
        return f"https://github.com/{self.workflow_ref}"


PUBLIC_SYNTHETIC_POLICY = OperatorPolicy("Setrya", "synthetic-github-actions", "synthetic", SETRYA_ASSESSMENT_WORKFLOW_REF)


def read_operator_policy(path):
    """Load a local policy obtained independently of the assessment bundle."""
    value, _ = read_json(path, "assessment operator policy")
    require(keys_match(value, ("format", "operator", "environment", "scope", "workflow_ref"))
            and value["format"] == POLICY_FORMAT, "Invalid assessment operator policy.")
    return OperatorPolicy(value["operator"], value["environment"], value["scope"], value["workflow_ref"])


def resolve_operator_policy(policy, *, assessment_directory=None):
    if policy is None or isinstance(policy, OperatorPolicy):
        return policy
    if assessment_directory is not None:
        policy = Path(os.path.realpath(policy))
        require(not policy.is_relative_to(Path(os.path.realpath(assessment_directory))),
                "Obtain the operator policy independently of the assessment bundle.")
    return read_operator_policy(policy)


def _current_producer(policy=None):
    workflow = policy.workflow_ref if policy is not None else SETRYA_ASSESSMENT_WORKFLOW_REF
    repo = workflow.split("/.github/workflows/", 1)[0]
    ref = workflow.split("@", 1)[1]
    producer = producer_only()
    ci = producer["ci"]
    require(ci and ci["workflow_ref"] == workflow
            and ci["workflow_sha"] == os.environ.get("GITHUB_SHA")
            and os.environ.get("GITHUB_REPOSITORY") == repo
            and os.environ.get("GITHUB_REF") == ref
            and os.environ.get("GITHUB_EVENT_NAME") in {"push", "workflow_dispatch"},
            "Setrya operator assessments must run in the designated workflow and branch.")
    return producer


def execution_for_ci(policy=None):
    """Bind the operator label to the expected live workflow."""
    producer = _current_producer(policy)
    if policy is None:
        return dict(_LEGACY_EXECUTION)
    return {"operator": policy.operator, "environment": policy.environment, "basis": "setrya-ci",
            "scope": policy.scope, "ci": producer["ci"]}


def require_current_ci_receipt(receipt, *, policy=None, execution=None):
    """Require genuine intake from the same workflow run and attempt."""
    producer = _current_producer(policy)
    recorded = receipt.get("provenance") or {}
    require((policy is None or execution is not None and execution["ci"] == producer["ci"])
            and recorded.get("ci") == producer["ci"] and recorded.get("setrya_version") == producer["setrya_version"],
            "The receipt must come from this Setrya operator workflow run and attempt.")


def assessment_trust(trusted_root, *, operator_policy=None):
    """Supply an exact Setrya workflow identity and a separately provisioned root."""
    require(trusted_root is not None, "Provide the independently provisioned public Sigstore trusted root.")
    policy = resolve_operator_policy(operator_policy)
    return {"identity": policy.identity if policy is not None else SETRYA_ASSESSMENT_IDENTITY,
            "issuer": GITHUB_OIDC_ISSUER, "trusted_root": trusted_root}


def validate_execution(execution):
    if execution == _LEGACY_EXECUTION:
        return
    require(keys_match(execution, ("operator", "environment", "basis", "scope", "ci"))
            and execution["basis"] == "setrya-ci"
            and _ci_is_valid(execution["ci"]), "Invalid operator workflow execution.")
    OperatorPolicy(execution["operator"], execution["environment"], execution["scope"], execution["ci"]["workflow_ref"])


def require_verified_execution(execution, signature, *, key, identity, issuer, setrya_operator=False, policy=None):
    """Check the operator scope and transparency policy alongside signature verification."""
    claims_setrya = execution is not None and execution["basis"] == "setrya-ci"
    if setrya_operator or claims_setrya:
        if policy is None:
            require(claims_setrya and execution == _LEGACY_EXECUTION,
                    "Expected a Setrya-operated synthetic assessment. For a custom workflow, supply its approved operator policy.")
        else:
            require(claims_setrya and "ci" in execution and execution["ci"]["workflow_ref"] == policy.workflow_ref
                    and execution["operator"] == policy.operator and execution["environment"] == policy.environment
                    and execution["scope"] == policy.scope,
                    "Assessment execution differs from the approved operator policy.")
        expected_identity = policy.identity if policy is not None else SETRYA_ASSESSMENT_IDENTITY
        require(key is None and identity == expected_identity and issuer == GITHUB_OIDC_ISSUER,
                "Setrya operator assessments require the exact Setrya workflow signer.")
        require_transparency_entry(signature)
