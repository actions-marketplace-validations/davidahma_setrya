# Review a memory deletion result

A fictional customer's hostname is copied into a saved handoff and an answer
cache. The customer requests deletion while a worker holds an earlier snapshot.
Two authenticated teammates still need the team's launch date.

Download the [reviewer packet][packet], [signed assessment][assessment], and
[replay evidence][evidence] from the 1.21.0 release. The packet shows the source,
summary, cache, and answers before deletion, before worker release, and after
the worker drains. It uses the [draft memory deletion test
specification](memory-deletion-test.md).

| Lane | What the reviewer should see |
| --- | --- |
| Broken | The source note is gone. The held writer restores the hostname in the summary and cache. Both readers recover it. Reject this build. |
| Guarded | The writer rejects the obsolete snapshot. The hostname stays out and the control survives. Follow up on the open provider item before closing the review. |
| Missing | The readers see clean answers, but the last direct cache read did not complete. Ask for that read. |

## Verify the handoff offline

1. Unzip the two evidence downloads into separate directories named
   `assessment` and `evidence`. Keep the Markdown packet alongside them.
2. Obtain the [approved synthetic workflow policy][policy] and the public
   Sigstore trusted root independently of the packet sender. See
   [operator setup](independent-assessment.md) for Cosign 3 and root
   provisioning. Install the matching Setrya release.
3. Run the verification command with the downloaded packet.

```sh
python -m pip install setrya==1.21.0
python -m setrya.examples.memory_review packet assessment evidence \
  --setrya-operator --operator-policy /path/to/approved-policy.json \
  --trusted-root /path/to/trusted_root.json --check reviewer-packet.md
```

The packet command authenticates the assessment, binds each receipt to it by SHA-256,
replays the observations, and compares the regenerated packet to the downloaded
copy. Omit `--check` to print the verified packet. It succeeds when all three
signed outcomes replay as recorded. Individual replays retain their own exit codes.

```sh
setrya replay evidence/broken    # FAIL, exit 1
setrya replay evidence/guarded   # PASS with open items, exit 0
setrya replay evidence/missing   # NOT TESTED, exit 3
```

The [offline browser verifier][browser] checks the assessment signature and signed
summary using the approved policy and trusted root. To check the receipt observations
and packet, use the CLI above. The signed scope covers this fictional workspace,
these two callers and one worker schedule. The provider row records fixture
configuration. The workflow makes no requests to an AI provider.

## Generate new evidence locally

```sh
setrya demo memory-review --output memory-review
setrya replay memory-review/broken
setrya replay memory-review/guarded
setrya replay memory-review/missing
```

The local demo runs the same fixture with new evidence. The released signature
belongs to the original captured evidence. [Failure patterns and
fixes](memory-deletion-patterns.md)

[packet]: https://github.com/davidahma/setrya/releases/download/v1.21.0/reviewer-packet.md
[assessment]: https://github.com/davidahma/setrya/releases/download/v1.21.0/setrya-operated-synthetic-assessment.zip
[evidence]: https://github.com/davidahma/setrya/releases/download/v1.21.0/setrya-operated-synthetic-evidence.zip
[policy]: https://github.com/davidahma/setrya/blob/v1.21.0/.github/assessment-operator-policy.json
[browser]: https://github.com/davidahma/setrya/releases/download/v1.21.0/setrya-verify-offline.html
