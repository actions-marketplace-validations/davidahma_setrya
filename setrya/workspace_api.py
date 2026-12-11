"""Supported 1.x boundary for a Workspace runner and assessment reviewer."""

from pathlib import Path

from .casework import observe_deletion
from .casework import assessment, operator
from .core import signing
from .core.assumptions import retention_label
from .core.deployment import read_pin as read_deployment_pin
from .core.inputs import InvalidReport, publish_new_bytes, read_regular_bytes, require
from .receipt_format import MAX_BUNDLE_FILE_BYTES, RECEIPT
from .receipts import replay, replay_bytes


__all__ = ["InvalidReport", "observe_deletion", "publish_new_bytes", "read_deployment_pin", "replay",
           "retention_label", "sign_observed_receipt", "verify_assessment", "verify_receipt_signature"]


def sign_observed_receipt(directory, output, *, key=None, keyless=False):
    """Replay and sign the exact bytes of an observed-deletion receipt."""
    require(type(keyless) is bool and (key is None) == keyless,
            "Supply a detached signing key or explicitly opt in to keyless signing.")
    directory = Path(directory)
    raw = read_regular_bytes(directory / RECEIPT, "receipt", MAX_BUNDLE_FILE_BYTES)
    result = replay_bytes(directory, raw)
    require(result.get("profile") == "observed-deletion" and result.get("scope") == "person",
            "Expected an observed-deletion receipt.")
    signing.sign_bytes(raw, Path(output), key=Path(key) if key is not None else None, require_logged=keyless,
                       quiet_timeout=30)


def verify_receipt_signature(raw, signature, *, key=None, identity=None, issuer=None, trusted_root=None):
    """Verify exact bytes against detached trust or an exact keyless signer with an inclusion proof."""
    require(not key or not any((identity, issuer, trusted_root)), "Choose one signer policy.")
    require(key or (identity and issuer and trusted_root), "Supply a trusted key or exact keyless signer policy.")
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BUNDLE_FILE_BYTES,
            "Expected bounded receipt bytes for signature verification.")
    require(isinstance(signature, bytes) and 0 < len(signature) <= signing.MAX_SIGSTORE_BYTES,
            "Expected bounded signature bytes for receipt verification.")
    root = None
    if trusted_root is not None:
        signing.require_transparency_entry(signature)
        root = read_regular_bytes(trusted_root, "trusted root", signing.MAX_SIGSTORE_BYTES)
    signing.verify_bytes(raw, signature, key=key, identity=identity, issuer=issuer, trusted_root=root, quiet_timeout=15)


def verify_assessment(directory, *, key=None, identity=None, issuer=None, trusted_root=None, setrya_operator=False,
                      operator_policy=None, expected_deployment=None):
    """Verify a signed assessment and return its manifest, digest and authenticated signer."""
    require(operator_policy is None or setrya_operator, "Use --operator-policy with --setrya-operator.")
    if setrya_operator:
        require(not any((key, identity, issuer)) and trusted_root,
                "Use --setrya-operator with --trusted-root and, when needed, --operator-policy.")
        policy = operator.resolve_operator_policy(operator_policy, assessment_directory=directory)
        trust = operator.assessment_trust(trusted_root, operator_policy=policy)
        manifest, digest, _ = assessment.read_signed(directory, setrya_operator=True, trusted_root=trusted_root,
                                                     expected_deployment=expected_deployment, operator_policy=policy)
        signer = {"identity": trust["identity"], "issuer": trust["issuer"]}
    elif key:
        require(not any((identity, issuer, trusted_root)), "Choose one signer policy.")
        with signing.trusted_public_key(key) as (snapshot, fingerprint):
            manifest, digest, _ = assessment.read_signed(directory, key=snapshot, expected_deployment=expected_deployment)
        signer = {"key_sha256": fingerprint}
    else:
        require(identity and issuer and trusted_root,
                "Choose --key, provide --identity and --issuer with --trusted-root, or select --setrya-operator explicitly.")
        manifest, digest, _ = assessment.read_signed(directory, identity=identity, issuer=issuer, trusted_root=trusted_root,
                                                     expected_deployment=expected_deployment)
        signer = {"identity": identity, "issuer": issuer}
    return manifest, digest, signer
