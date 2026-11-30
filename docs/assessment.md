# Sign a deletion assessment

Use `setrya assess` to combine results from several repositories. The report records the supplied commit for each repository, the digest and gap count of each coverage check, and the verdict and evidence digest of each replayed receipt. It creates a signed JSON report and a short Markdown summary.

## Build the report

Generate scan and coverage reports with the [copy-site check](copy-coverage.md), `route-coverage --json` or `coverage-drift --json`. Use an empty list where an input is unavailable. List paths relative to the plan or use absolute paths. Use full Git commit IDs.

```json
{
  "format": "setrya.assessment-input.v1",
  "execution": {"operator": "support-platform-team", "environment": "staging"},
  "repositories": [
    {
      "name": "support",
      "commit": "2222222222222222222222222222222222222222",
      "checks": ["support-copy-review.json", "support-journal-coverage.json"],
      "receipts": ["support-receipt"]
    },
    {
      "name": "billing",
      "commit": "3333333333333333333333333333333333333333",
      "checks": ["billing-routes.json"],
      "receipts": []
    }
  ]
}
```

```sh
setrya assess build --plan assessment-plan.json --output assessment --key issuer.key
setrya assess verify assessment --key trusted-issuer.pub
```

Cosign 3 signs the exact `assessment.json` bytes. The report binds `summary.md` to those bytes by digest. For keyless signing, omit `--key` on build. The CLI verifier takes the already trusted `--identity`, `--issuer`, and `--trusted-root`. Keep the inputs separately if a reviewer needs to reproduce the assessment. Share them only with people authorized to see the underlying evidence.

Copy scans and coverage exports describe what their input files report. A map entry identifies work to test. The builder replays receipt contents without contacting the application. A clean recorded checkout or commit-bearing coverage export that differs from the plan blocks the build. Older receipts, dirty checkouts, and unpinned checks carry no checkout binding. The signature authenticates the report's issuer. The issuer's controls establish which inputs and runner it trusted.

The optional `execution` field states who ran the assessment and in which environment. The summary identifies these declarations and any receipt with its own recorded observer. Unattributed receipts stay visible. Provider retention assumptions are listed with their owners and dates. To verify that Setrya ran a synthetic assessment in its designated workflow, use the [Setrya operator trust policy](independent-assessment.md).

## Compare a client release with its approved baseline

Add a `client` label to both assessment plans. This keeps the scope with the signed report and includes replayed person drills, read-only deletion observations, and [outside-in probes](outside-in.md). Outside-in checks remain scoped to the probe plan and public API. Supply the approved assessment digest from your review system. If the candidate should match a particular deployed build, supply a deployment record obtained independently of the candidate issuer.

```sh
setrya assess compare approved-assessment candidate-assessment \
  --client acme --approved-sha256 "$APPROVED_ASSESSMENT_SHA256" \
  --key trusted-assessor.pub --sign-key comparison.key \
  --expect-deployment approved-deployment.json --output approval
setrya assess verify-comparison approval --key trusted-comparison.pub
```

Attach `approval.md` and `customer.md` to the existing approval ticket. Keep `comparison.json` and `comparison.sig` with the attachments so reviewers can authenticate both files. The comparison records gains and losses among observed copies, queries, scans, and write-back checks. Query coverage includes the caller, route, question digest, role, and sample count. Reassigning a question from retained control to erased target loses coverage of the original control. The comparison also lists residual findings and each candidate follow-up with its owner and due date.

The comparison sends a candidate back for review when it loses coverage, reports a coverage gap or an open item, finds a residual, or changes the observed environment, origin, or HTTP behavior digest. It uses stable scope identifiers to detect individual route, copy-review and journal entries that disappear from retained reports. A changed Git release needs a clean checkout binding or the independently supplied deployment pin. A changed deployed build or certificate needs the deployment pin. The pin confirms the deployment identity. If the HTTP behavior SHA-256 changed, review the test file that produced the new digest before approving the release.

An assessment can include a deployment-pinned drill alongside outside-in answers. The pin applies to the drill. The probe records its own origin, callers, sampling and windows. A probe-only assessment has no deployment pin. To verify a Setrya operator claim in a comparison, verify the original assessment with the operator trust policy. During a signing workflow migration, `assess compare --setrya-operator --operator-policy CANDIDATE.json --previous-operator-policy APPROVED.json --trusted-root ROOT.json` pins the two source identities separately. Use `--legacy-previous-operator` in place of the previous policy for a historical synthetic assessment.

The command accepts Cosign public-key or keyless trust. It uses the same independently supplied verification policy for both input assessments unless you pin the previous operator separately. Older assessments and comparison attachments still verify against their signed contents. If an assessment lacks query roles, rebuild it from the recorded receipts with the current Setrya release before using the comparison for approval.

## Verify without installing tools

Download the [offline verifier](https://github.com/davidahma/setrya/releases/download/v1.20.0/setrya-verify-offline.html) independently of the sender and open it in a browser. Select all files from one assessment or draft receipt exchange.

- For detached signatures, select the trusted Cosign P-256 PEM public key from your organization's approved channel. Confirm the displayed key fingerprint against your trust record.
- For keyless signatures, select an independently provisioned Sigstore trust root and enter the exact expected certificate identity and OIDC issuer. For a custom assessment workflow, select the independently approved operator policy JSON and the trust root. The page checks the signing certificate, operator scope, and transparency-log proof.
- For receipt exchanges, enter any independently supplied ticket, export digest, deployment record, or expected app commit you need to check.

The page runs locally and shows the outcome of each verification step. The issuer's technical verdict appears with its replay status. Use the CLI for full evidence replay and to verify signed comparison attachments. [Receipt exchange](receipt-exchange.md)
