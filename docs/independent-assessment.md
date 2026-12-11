# Verify a Setrya-operated assessment

The [Independent assessment operator workflow](https://github.com/davidahma/setrya/actions/workflows/independent-assessment.yml) runs the synthetic broken, guarded, and missing-read workspace cases using a checked-out Setrya revision. The same workflow verifies its newly signed assessment offline before publishing the artifact. The artifact identifies Setrya as the operator and GitHub Actions as the synthetic test environment. It covers the demo app and its fixtures. [Read and verify the reviewer packet](memory-review.md).

Download the `setrya-operated-synthetic-assessment` artifact from a successful run. Get the [synthetic operator policy](../.github/assessment-operator-policy.json) from the source repository, separately from the artifact. With Cosign 3, `cosign initialize` retrieves the public Sigstore trusted root through TUF. Keep both files with the reviewer's trust configuration for offline use. [Sigstore CI quickstart](https://docs.sigstore.dev/quickstart/quickstart-ci/)

```sh
setrya assess verify ./setrya-operated-synthetic-assessment \
  --setrya-operator --operator-policy /path/to/synthetic-policy.json \
  --trusted-root /path/to/trusted_root.json
```

The verifier checks the signed assessment against the policy's operator, environment, scope, and exact workflow. It also verifies the GitHub issuer and the included public log proof. Each included receipt comes from the workflow run and attempt in the signed execution record. For a Setrya 1.19 synthetic artifact, omit `--operator-policy` to use its original pinned workflow identity. A vendor can sign its own assessment under its own trust policy and declare the vendor as the operator.

Download `setrya-operated-synthetic-evidence` from the same run to replay the original observations. Compare the SHA-256 of each `erasure-receipt.json` with its `receipt_sha256` in the verified assessment. Replay verifies the evidence digest referenced by the receipt.

```sh
setrya replay ./setrya-operated-synthetic-evidence/broken    # FAIL, exit 1
setrya replay ./setrya-operated-synthetic-evidence/guarded   # PASS, exit 0
setrya replay ./setrya-operated-synthetic-evidence/missing   # NOT TESTED, exit 3
```

The 1.19 and 1.20 releases contain the broken and guarded lanes. The missing-read lane and reviewer packet were added in 1.21.

## Approve a company workflow

Give the reviewer a separate copy of the approved policy. Pin the company-controlled repository, workflow file, and branch. Use a protected branch and a workflow dedicated to authorized assessments. The reviewer independently establishes who controls the workflow and approves its operator, environment, and scope. A repository rename or transfer needs a new policy for new runs. Keep the original policy with archived assessments.

```json
{
  "format": "setrya.assessment-operator-policy.v1",
  "operator": "Setrya",
  "environment": "customer-approved-test",
  "scope": "customer",
  "workflow_ref": "example-company/private-assessments/.github/workflows/assessment.yml@refs/heads/main"
}
```

Run the supported drill and build the assessment in the pinned GitHub Actions run. Use a client label in the assessment plan and keep the assessment and evidence within the approved environment. The builder requires at least one receipt from the same workflow, workflow commit, run, and attempt. You can attach the customer’s outside-in receipts with their declared observers and answer scope. Use the deployment pin when you need to verify which version is serving the tested system.

```sh
setrya assess build --plan ./assessment.json --output ./assessment \
  --setrya-operator --operator-policy ./approved-operator.json \
  --publish-to-transparency-log

setrya assess verify ./assessment --setrya-operator \
  --operator-policy /path/to/approved-operator.json --trusted-root /path/to/trusted_root.json
```

The public transparency log records signing metadata including the workflow identity, artifact digest, and time. The private assessment and its evidence travel through an authorized handoff. The custom workflow requires explicit opt-in to log its signature. Use a detached signing key and a declared operator when the customer's assessment needs to stay off the public log. The public Setrya workflow has a separate policy limited to its synthetic fixture. [Sigstore bundle format](https://docs.sigstore.dev/about/bundle/)
