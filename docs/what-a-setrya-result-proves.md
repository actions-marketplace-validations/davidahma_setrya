# What a Setrya result proves

A vendor and its customer can ask different questions about the same deletion. Record both answers when approving an AI memory workflow.

| Evidence | Who can run it and where | What a reviewer can conclude |
| --- | --- | --- |
| Declared-store receipt | The vendor or an assessor runs the application's declared deletion flow and checks the listed stores, answer routes, and background writes. The assessment states the operator and environment. | A pass covers the checks in the receipt. A missing required read leaves that part untested. |
| Outside-in probe | The customer or assessor uses authorized accounts and reads the deployed application's ordinary API. | A post-deletion hit shows that the application returned the test fact. No hit covers only those accounts, questions, and observation times. The result leaves stores, backups, and other read paths open. |

## Review one deployment

1. Match the assessment to the system and environment being approved. Read the operator line and verify the issuer using a key or workflow identity obtained separately. A valid signature authenticates the issuer. Operator and environment labels supplied by that issuer remain declarations unless the verification policy binds them to a known workflow.
2. Check the vendor's evidence for the copies it declared. Start with the original record, derived summaries, indexes, caches, traces, and any delayed writer that held the data across deletion. Note any store or route the receipt leaves open.
3. Confirm the customer probe saw the test fact and a distinct retained fact before deletion. After deletion, check that the retained fact still appears. Use the same probe plan on day 0, day 1, and day 7. Review the declared judge and sample count for variable answers. A missing baseline or inconclusive answer is `NOT TESTED` unless another observation establishes a failure.
4. Assign follow-ups for open items. A stated provider setting such as zero data retention is configuration evidence. Record its owner and follow-up date and establish separately what the agreement or provider API covers.

The Setrya-operated sample uses synthetic data in a named GitHub Actions workflow. Its trust policy binds the workflow identity and requires a public transparency-log entry. Use the vendor receipt and the customer-run probes to make a decision about your own deployment. [Verify a Setrya-operated assessment](independent-assessment.md) · [Run outside-in probes](outside-in.md) · [Combine the evidence](assessment.md)
