# Setrya 1.x compatibility

The supported developer entry points are `setrya init`, `run`, `replay`, `demo` and `verify`. Use `setrya doctor` to check a trusted fixture before its first run. The package supports Python 3.11 and newer. The core install and offline replay require only the standard library.

## Writing a fixture

New Python fixtures import from `setrya.erasure`, independent of the receipt version. Use that namespace for the person-erasure fixture types, `observe_baseline`, `run_shared`, text judges and decisions. The `setrya.erasure.v3` and `setrya.erasure.judges` import paths continue to expose their original classes. A fixture implements the documented store, caller and worker methods. Keyword names, required fields and the meanings of actions and exit codes are public contracts. New optional capabilities can arrive in a minor release. A change requiring an existing 1.x fixture to be rewritten requires a major version. [Fixture contract](erasure-v3.md)

`setrya.core` is the standard-library boundary for subject and turn identity, journals, lineage, v3 replay and signing transport. Existing erasure imports forward to the same Python classes. Optional carrier integrations are wired by `setrya.erasure`.

## Reviewing a receipt

New person, tenant and discovery receipts use `setrya.erasure.receipt.v3`. Their scopes or profiles identify the evidence required. The shipped JSON Schema describes the wire representation. Always replay the accompanying evidence to recompute the verdict. Validate the signature against an independently selected identity or public key to authenticate the issuer. The standard engineering exits are 0 PASS, 1 FAIL, 2 ERROR and 3 NOT TESTED. A case-review gate can also exit 3 for outstanding obligations. [Published schema](../setrya/erasure/receipt-v3.schema.json) · [Receipt profiles](receipt-format.md) · [Copy-event v1 and draft OTLP attributes](copy-events.md)

Setrya 1.x reads supported historical receipts under the rules that issued them. The v3.1 evidence groups samples per caller and question and includes journal chain and turn data when available. The v3.2 person drill evidence adds [recorded producer provenance](receipt-provenance.md). A replay can pin the original application commit or the whole provenance record independently. Both the original single-read v3 and the flat sampled v3 evidence remain replayable. Archived tenant v1 bundles need the original request digest and exhibits. Historical person v2 runs remain replayable. Create new tests with the v3 starter. Schema-incompatible evidence changes require a new format identifier or version and compatibility fixtures. A correctness fix that changes interpretation must be called out in the changelog. Preserve the original release and signer information with any long-lived receipt.

The deletion receipt exchange is a draft over the v3 receipts. Its manifest can evolve until an outside issuer and reviewer validate the contract. The compatibility policy for the original receipts still applies. [Draft v1 exchange](receipt-exchange.md)

## Integrating a ticket runner or reviewer

`setrya.workspace_api` is the supported Python boundary for Workspace integrations starting with 1.20. Its documented call signatures and result fields remain compatible within the 1.x series. Use imports from this module for integration code. Internal `casework`, `operator`, and signer modules can evolve behind it.

| API | Result or effect |
| --- | --- |
| `observe_deletion(frame=…, request=…, journal=…, inventory_file=…, output=…)` | Writes a read-only observed-deletion bundle and returns the receipt dictionary. |
| `replay(directory)` | Returns the recomputed receipt dictionary. Observed-deletion reports include `profile`, `scope`, `request_id`, `observed_at`, `technical_verdict`, `review_status` and `open_items`. |
| `sign_observed_receipt(directory, output, key=…)` | Replays and signs the exact observed-deletion receipt with a detached key. The explicit `keyless=True` option requires a transparency proof and publishes signing metadata. |
| `verify_receipt_signature(raw, signature, key=…)` | Authenticates the exact byte sequences. Supply `identity`, `issuer` and a trusted root path instead of a key to require an authenticated Sigstore inclusion proof. Replay is a separate step. |
| `verify_assessment(directory, …)` | Returns `(manifest, sha256, signer)` after checking the signature, associated summary and requested deployment. The signer dictionary has `key_sha256` for a detached key or `identity` and `issuer` for a verified certificate. |
| `read_deployment_pin(path)` | Reads a reviewer-provided deployment record for `expected_deployment`. `None` means no pin. |
| `publish_new_bytes(raw, path, max_bytes=…)` | Writes a complete output without replacing an existing path and returns its SHA-256 digest. |
| `retention_label(setting)` | Renders a recorded provider retention setting for reviewers. |

For `verify_assessment`, select an independently trusted `key`, a complete `identity`, `issuer` and `trusted_root` policy, or `setrya_operator=True` with a `trusted_root`. Pass the reviewer's own `operator_policy` file path to select a specific Setrya operator workflow. The manifest includes `issued_at`, `setrya_version` and `repositories` with the recorded checks and receipt results. `client` and `execution` are optional. Repository names, commits, check results, receipt digests, verdicts, review status, profile and detailed observations can be read from the signed manifest. Consumers should allow additive fields. Invalid evidence raises the exported `InvalidReport` exception.

The Macie importer and classification mapping are experimental. SDK integrations follow the dependency bounds and capabilities in the integration guide. Application callbacks, CLI prose, sample record IDs and third-party service APIs can change. Use exit codes and the documented receipt fields for automation. [Integration coverage](harnesses.md) · [Changelog](../CHANGELOG.md)
