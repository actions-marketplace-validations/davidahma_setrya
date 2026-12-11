# Memory deletion test specification

**Public draft 0.1**

Use this draft when reviewing whether an AI application can still return customer information after a deletion. Apply it to a named release and environment. A team can submit equivalent evidence using any test runner or evidence format.

## Questionnaire item

> For the version and environment we would use, provide evidence that a selected customer fact was observable before deletion and was no longer found afterward across the stores and serving paths in scope. Show that an unrelated fact survived. Identify the deletion operation, the checks and observation window, the person or organization that ran the test, and any missing reads or exclusions. If work using the old data can finish after deletion, show the result after that work runs. Include evidence a reviewer can independently authenticate and inspect.

## Agree on the scope before the run

Record the application release, environment, deployment identifier where available, and the authorized callers. Define what operation completes deletion and what the application is expected to keep. Choose a synthetic fact representative of the data under review and a distinct retained control that the same read paths should still provide.

Trace where the fact can be copied for this scenario. Consider the source record, derived summaries, indexes, answer caches, responses, deferred jobs, and any relevant traces, provider systems, or backups. For each, record its expected handling, the read that could establish the outcome, and whether that read is required. Give every exclusion a specific reason. Use separate scenarios where a different deletion path or data type could change the result.

## Record the observations

| Check | Evidence |
| --- | --- |
| Before deletion | Direct reads establish that the fact exists in each required copy that should contain it. Authorized callers recover it through the declared serving paths. The retained control is observable where it is expected to survive. |
| After deletion | Record that the requested operation completed. Read the same keys and routes. Check that the target disappeared where required and that the retained control survives in the same shared object or read path where applicable. |
| After delayed work | When applicable, establish that the job captured old inputs, hold it across deletion, and let that work finish. Repeat the required reads after completion. Record whether the attempt wrote, was rejected, or rebuilt its output. Record the observation times and any refresh or queue conditions that bound the result. |
| Answers that vary | Record the questions, callers, judge or interpretation rule, and sample counts. Distinguish a disclosure from a clean reply and from an inconclusive one. One confirmed disclosure is enough to establish failure for that scenario. |

List the result for each required surface. A clean endpoint response gives evidence about that caller and route. Direct reads provide separate evidence about stores, and a trace or discovery map can identify further copies to test.

## Give the reviewer a decision

| Result | Reviewer action |
| --- | --- |
| **Passed within the measured scope** | Check the scope against the proposed deployment. Accept the result for those observations if it meets the agreed criteria and any open items have an explicit disposition. |
| **Failed** | Request a fix and run the same scenario again. A retained copy, a fact returned after deletion, or loss of the retained control can each cause failure. |
| **Required evidence missing or inconclusive** | Request the missing baseline, direct read, caller response, deletion acknowledgment, or writer observation. Keep that part of the claim unverified. |
| **Open or excluded surfaces** | Show what was omitted, why, and who owns follow-up. Separate an external configuration statement, such as provider retention, from evidence of an observed read. Record a follow-up date where applicable. |

Identify the operator, the issuer, the version and scope tested, and how to authenticate the evidence using trust obtained separately. A vendor self-test and an independent rerun should remain distinguishable. Offline replay recomputes the decision from recorded observations. An independent rerun carries out a new test.

Write the claim narrowly enough to follow from the evidence, for example, “The tested callers could recover the fact before deletion and did not recover it in the observed replies afterward. The required direct reads found no remaining copy, the retained control survived, and the held writer finished.” List any conditions such as provider retention or later restores separately.

[Review a signed synthetic assessment](independent-assessment.md) · [Reproduce common failure patterns](memory-deletion-patterns.md) · [What a Setrya result proves](what-a-setrya-result-proves.md)
