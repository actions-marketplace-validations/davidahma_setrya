# Verify a Setrya-operated assessment

The [Independent assessment operator workflow](https://github.com/davidahma/setrya/actions/workflows/independent-assessment.yml) runs the synthetic broken and guarded workspace cases using a checked-out Setrya revision. The same workflow verifies its newly signed assessment offline before publishing the artifact. The artifact identifies Setrya as the operator and GitHub Actions as the synthetic test environment. It covers the demo app and its fixtures.

Download the `setrya-operated-synthetic-assessment` artifact from a successful run. Provision the public Sigstore trusted root independently from the artifact. With Cosign 3, `cosign initialize` uses Sigstore's TUF repository to retrieve that root. Keep a copy with the reviewer's trust configuration for offline use. [Sigstore CI quickstart](https://docs.sigstore.dev/quickstart/quickstart-ci/)

```sh
setrya assess verify ./setrya-operated-synthetic-assessment \
  --setrya-operator --trusted-root /path/to/trusted_root.json
```

The verifier checks the signed assessment, the exact workflow identity `https://github.com/davidahma/setrya/.github/workflows/independent-assessment.yml@refs/heads/main`, the issuer `https://token.actions.githubusercontent.com`, and the included public log proof. Each included receipt comes from the same GitHub Actions run and attempt. A vendor can sign its own assessment under its own trust policy and identify the vendor as the operator. The Setrya workflow label requires the Setrya workflow signature.

Download `setrya-operated-synthetic-evidence` from the same run to replay the original observations. Compare the SHA-256 of each `erasure-receipt.json` with its `receipt_sha256` in the verified assessment. Replay verifies the evidence digest referenced by the receipt.

```sh
setrya replay ./setrya-operated-synthetic-evidence/broken    # FAIL, exit 1
setrya replay ./setrya-operated-synthetic-evidence/guarded   # PASS, exit 0
```

Sigstore records public signing metadata, including the workflow identity and the artifact digest. The signed assessment and test evidence are distributed separately. This workflow takes only synthetic cases checked into Setrya. Use the approved runner and an independently configured verification policy for a customer's actual system. [Sigstore bundle format](https://docs.sigstore.dev/about/bundle/)
