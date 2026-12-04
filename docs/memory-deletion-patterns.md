# Memory deletion failure patterns

Use these entries to reproduce a failure, try a repair, and replay both outcomes. The fixtures exercise specific deployments and schedules with fictional data.

## A saved summary comes back

**Trigger.** A handoff worker reads the customer note before deletion. The app removes the note and rewrites the saved handoff. The held worker then finishes with its old inputs, restoring the fact in the handoff and the cached answers. Both readers can recover it again.

**Repair.** Check the captured source revisions at the write boundary, and discard or rebuild a stale result. Check that the independent launch date still survives in the saved handoff and through the same answer route.

```sh
setrya demo memory-review --output memory-review
replay_status=0
setrya replay memory-review/broken || replay_status=$?
test "$replay_status" -eq 1
setrya replay memory-review/guarded
```

The broken receipt records a failure after the worker finishes. The guarded receipt records the clean post-worker reads and the retained control. See the [signed run and evidence](independent-assessment.md).

## An old cache fill restores a private answer

**Trigger.** A Celery worker retrieves an answer before access is revoked, then pauses before publishing it. The app removes the revoked caller's cached entry, but the released task can fill it again from the earlier passages.

**Repair.** Check the captured source and access versions before publishing. The revoked user should receive the public answer after the worker finishes. The colleague who retained access should still receive a private cache hit.

Download and unpack the [Setrya 1.20.0 Celery evidence](https://github.com/davidahma/setrya/releases/download/v1.20.0/celery-langchain-endpoint.zip) into a directory named `celery-evidence`, then run:

```sh
replay_status=0
setrya replay celery-evidence/broken || replay_status=$?
test "$replay_status" -eq 1
setrya replay celery-evidence/guarded
```

The broken result returns a private cache hit to the revoked caller. Both serve the retained caller. The guarded result continues to serve that colleague from cache. [Reproduce the endpoint and worker](endpoint-framework.md) · [Read the cache evidence](answer-cache.md#review-the-evidence-after-teardown)

## A retry reuses a deleted snapshot

**Trigger.** A task captures the original payload and requests a retry before writing. The retry submits the same inputs after the application deleted the subject's record and rebuilt the handoff.

**Repair.** Check the source revision carried in the original job against the active revision at commit time. Run the same retry again. Both callers should keep the unrelated fact and lose the deleted fact.

Using the same extracted archive:

```sh
replay_status=0
setrya replay celery-evidence/write-back/retry/broken || replay_status=$?
test "$replay_status" -eq 1
setrya replay celery-evidence/write-back/retry/guarded
```

The broken receipt names the retry that restored the fact. The guarded receipt covers the same retry schedule and reports the retained control. [Run the native retry fixture](endpoint-framework.md#test-retry-and-resume-after-deletion)

[Design a memory deletion test](memory-deletion-test.md) · [Fix a stale write-back](fix-write-back.md)
