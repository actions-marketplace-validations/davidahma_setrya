# Export Setrya evidence as OSCAL Assessment Results

Use `setrya receipt export-oscal` to attach authenticated deletion observations to an assessment. The export uses the NIST OSCAL 1.2.0 Assessment Results format. The assessor makes the control determination. [NIST Assessment Results model](https://pages.nist.gov/OSCAL/learn/concepts/layer/assessment/assessment-results/) · [OSCAL 1.2.0 schemas](https://github.com/usnistgov/OSCAL/releases/tag/v1.2.0)

## Try the fictional governance ticket

Follow the [governance handoff](governance-handoff.md) to create the fictional exchange and provision the fixture's Cosign public key. Then create an Assessment Results file beside the verified exchange.

```sh
sample="$PWD/docs/examples/governance-handoff"
cp "$sample/oscal-assessment-plan.json" "$sample/oscal-control-mapping.json" "$scratch/reviewer/"
(
  cd "$scratch/reviewer" || exit 1
  "$setrya" receipt export-oscal exchange --key trusted-issuer.pub \
    --assessment-plan oscal-assessment-plan.json --mapping oscal-control-mapping.json \
    --ticket GOV-204 --output oscal-assessment-results.json
)
```

The sample result shows `PASS · OPEN_ITEMS`. It references the direct readings of the retained calendar and the overall synthetic erasure result. The provider follow-up remains open. The example controls are fictional, and the sample Assessment Plan contains a placeholder SSP link. Use the assessor's actual plan and SSP when exchanging evidence for a real assessment.

## Use your own Assessment Plan and mapping

1. Place the OSCAL 1.2.0 Assessment Plan JSON in the handoff directory. Use explicit whole-control IDs in its reviewed-controls selection. The exporter accepts ASCII IDs that start with a letter or underscore and continue with letters, numbers, underscores, periods, or hyphens. Setrya checks these IDs locally and respects the plan's exclusions. The assessor's OSCAL tooling resolves the plan's SSP and catalog.
2. Provide a [versioned control mapping](examples/governance-handoff/oscal-control-mapping.json). Each `supports` row binds a check to an exact framework, edition, reference and local OSCAL `control_id`. Include the applicability boundary and an HTTPS source citation. The [public draft](control-mappings/README.md) is available for review. Ask the assessor to approve the exact mapping and scope before relying on it in an assessment.
3. Use the independent issuer key or exact Sigstore identity, OIDC issuer and trusted root from your existing receipt review policy. For completed requests, preserve the reviewer's `--expect-ticket` and `--expect-frame` pins. A separate `--ticket` labels the governance destination. Use `--expect-plan-sha256` and `--expect-mapping-sha256` when the assessor has independently approved those exact files.

The exporter selects only mapped checks present in the verified result and included in the plan. Post-erasure mappings need a completed erase operation. Map `synthetic-erasure` to export the overall verdict of an incomplete person drill. A successful exit means the evidence file was written. Read the recorded verdict and status for the engineering outcome.

| Mapping check | Evidence referenced |
| --- | --- |
| `synthetic-erasure` | Overall replayed technical verdict from a person drill. |
| `artifact-delete`, `artifact-preserve`, `artifact-rewrite` | Recorded post-erasure reads for at least one artifact under the named rule. The export gives recorded and declared counts. |
| `endpoint-read`, `store-scan` | Post-erasure phases with recorded endpoint or scanner observations. |
| `write-back` | The recorded release and drain of the same deferred writer across erasure. |
| `read-only-observation` | Recorded direct-read outcomes for a completed deletion request. |
| `vendor-conformance` | Scoped backend fixture outcomes labelled as a vendor attestation. |
| `provider-readback` | The declared API observation after an operator-reported deletion. Provider-internal copies and retention remain outside that observation. |

Each observation carries the original technical verdict and review status. A mapped observation also gives its own outcome and counts of passing, failing, and untested checks, with the unit named in `check-unit`. For artifact rules, each required phase counts once. Maintenance counts show transient failures even if a later read passes. Endpoint counts use individual caller samples. When every required read in a mapped post-erasure check is missing, the export shows the untested slots next to the recorded results. The observation identifies the intended control without claiming support from the missing reads. The write-back observation gives the replayed drill result for a completed worker window. Provider readback counts only the declared API surface and lists uninspected surfaces separately.

The `check-outcome` is `FAIL` if any scoped check failed, `NOT TESTED` if evidence is missing or the observation has zero counted checks, and `PASS` when all counted checks passed. It can differ from the overall technical verdict. For example, a run can fail because the held record vanished during maintenance while its other checks passed. A technical `ERROR` remains visible when a replayed-drill count is reported as untested. These are evidence outcomes for an assessor to review.

## Attach and verify

Attach the Assessment Results JSON with the original four-file exchange and the intended Assessment Plan. Keep their relative paths intact, and use your governing SSP and catalog where applicable. Keep the detached or keyless trust policy with the reviewer. The export references the signed evidence and carries receipt, evidence, plan and map digests, the exchange signer, verification time, recorded verdict and open items. Unsigned map entries and ticket labels come from the reviewer. A control reference already bound to the receipt is identified separately.

A stated model-provider retention setting appears on the open-items observation as `stated-assumption` and `retention-setting`. Its owner and date remain visible. Review the configuration or agreement with that owner before drawing conclusions about provider retention.

Verify the underlying evidence with `setrya receipt verify-exchange`. The OSCAL document is a local export. Signature verification and technical replay apply to the original exchange. Setrya makes no network requests for the Assessment Plan or mapping citations. Review the export and original files for sensitive system names, ticket references and observations before sending them through an approved channel. [Offline receipt verification](receipt-exchange.md)

## Attachments for Vanta and Drata

For a control or audit request that accepts evidence files, start with the [governance handoff](governance-handoff.md). Give your reviewer the generated `ticket.json` and share the original signed exchange through an approved attachment or restricted link. The ticket includes the signer, verification time, receipt digest, and verdict. Verify the exchange under the reviewer's trusted signer policy.

- Vanta documents JSON and ZIP uploads and external evidence links for audit requests. It also documents outbound OSCAL for FedRAMP R5, NIST 800-53, and CMMC. The referenced intake docs describe evidence attachments. [Vanta audit request evidence](https://help.vanta.com/en/articles/12293647-managing-an-information-request-list-irl) · [Vanta OSCAL export](https://help.vanta.com/en/articles/11345422-product-updates)
- Drata documents JSON and ZIP uploads to its Evidence Library and linking the artifact to control IDs. Its FedRAMP Readiness Framework uses OSCAL for baseline parameters. [Drata Evidence API](https://developers.drata.com/openapi/reference/v2/tag/Evidence/) · [Drata FedRAMP Readiness Framework](https://help.drata.com/en/articles/9095570-a-guide-to-drata-s-fedramp-readiness-framework)

Native import of external OSCAL Assessment Results remains unverified for both platforms. The attachment paths leave interpretation and control association with the reviewer. Use the OSCAL export when your assessor explicitly requests that model.
