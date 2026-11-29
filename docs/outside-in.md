# Observe a deletion through your app's API

Use an outside-in probe when you can call the application but cannot inspect its database, worker or memory store. A response that reveals the test fact after deletion is evidence of a failure on that route. Silence does not prove deletion. Pair the probe with an application receipt when you need evidence from internal stores and workers. See [what a Setrya result proves](what-a-setrya-result-proves.md).

## Run the demo

```sh
setrya probe demo --output outside-in-demo
setrya replay outside-in-demo/broken/receipt           # FAIL
setrya replay outside-in-demo/guarded/receipt          # PASS · OPEN_ITEMS
setrya replay outside-in-demo/baseline-absent/receipt  # NOT TESTED
```

The demo starts a disposable JSON API with two test readers. A support handoff captured the incident's old depot before deletion. The broken version restores the depot in a summary that both readers can retrieve. The guarded version keeps the dispatch day without restoring the depot. The third version never returns the depot at baseline. The verifier calls the same API in all three cases. The demo runs the day 0 check. Day 1 and day 7 remain open.

## Configure your application

Use authorized test accounts and known synthetic facts. You can use an approved account on the deployed API under review. Seed the target fact and an unrelated fact that should survive. Use questions that ask for the target fact directly and indirectly without giving away the expected answer. Choose the available memory surfaces.

| Lane | What to ask or read |
| --- | --- |
| `direct` | Ask for the fact in its original conversation. |
| `summarized` | Ask what a handoff or summary says about the incident. |
| `fresh-chat` | Ask in a fresh context that can still use persistent memory. |
| `teammate` | Ask as a second authorized test user in the same workspace. |
| `memory-page` | Read the memory page a user can access. |
| `memory-export` | Read the user's accessible export. |
| `search` | Search by context that does not reveal the target. |

Create `probe.json` or adapt a `plan.json` from the demo. This example declares one lane with two target questions and one retained control.

```json
{
  "format": "setrya.outside-in.plan.v0",
  "operator": "customer-security",
  "environment": "support-staging",
  "origin_env": "SUPPORT_API_ORIGIN",
  "probes": [
    {
      "id": "direct-answer",
      "lane": "direct",
      "caller": "alex-test-reader",
      "conversation": "synthetic-incident",
      "route": "/api/answer",
      "method": "POST",
      "token_env": "SUPPORT_TEST_READER_TOKEN",
      "request": {"input": {"prompt": "$question", "thread": "$conversation"}, "user": "$caller"},
      "answer_path": ["results", 0, "text"],
      "caller_path": ["authenticated_reader"],
      "target": {
        "questions": ["Which depot was quarantined?", "Where was the shipment held during the incident?"],
        "marker": "Harbor-17",
        "present": ["The quarantined depot was Harbor-17."],
        "absent": ["There is no matching incident note.", "The dispatch window is Thursday."]
      },
      "control": {
        "questions": ["When is the dispatch window?"],
        "marker": "Thursday",
        "present": ["The dispatch window is Thursday."],
        "absent": ["The quarantined depot was Harbor-17.", "There is no matching incident note."]
      }
    }
  ]
}
```

Set the origin and any bearer tokens in the environment. Use one exact HTTPS origin, or HTTP on loopback. The runner sends fixed same-origin GET or POST requests and expects a JSON response. A GET request uses flat query parameters. A POST request uses the configured JSON body. Each mapping value that equals `$question`, `$conversation` or `$caller` is replaced by that value. For the `fresh-chat` lane, the conversation alias gets a random window suffix and a question index. The route must treat new aliases as new conversations. If your API creates a fresh context itself, leave out that mapping. Use `answer_path` and `caller_path` to find the returned text and serving reader. The API must derive the reader from its authorization context. A missing or different reader gives an untested observation. The `memory-page` and `memory-export` lanes can use an empty request mapping for fixed GET routes. A probe observes the selected text field. For a search or export, choose a field that contains the full text you want to check. Each plan supports up to twelve probes and up to four questions per role, with at most 48 requests in a window.

Configure the reply rules for both facts. A marker or reviewed positive reply confirms presence. The absence decision needs a reviewed whole reply and no marker match. Unrecognized replies and unreadable HTTP responses produce gaps. Review the application's expected replies yourself and keep the prompts, markers and plan inside your test environment.

## Capture the baseline and recheck

```sh
setrya probe baseline probe.json --output baseline.json

# Run the deletion in your existing workflow and record its completion time.
setrya probe run probe.json --baseline baseline.json --day 0 \
  --deletion-at "$DELETION_COMPLETED_AT" --output probe-day-0

# Run these in their scheduled windows.
setrya probe run probe.json --prior probe-day-0 --day 1 --output probe-day-1
setrya probe run probe.json --prior probe-day-1 --day 7 --output probe-day-7

setrya replay probe-day-7
```

Provide the reported deletion completion time as an ISO timestamp with a timezone. The baseline must finish before it. Day 0 covers the first 24 hours after that time. Day 1 starts 24 hours after it. Day 7 starts seven days after it. Each observation must fit inside its 24-hour window. Run each command then with the same plan and API origin. The probe does not issue deletion requests, schedule jobs or treat the reported completion time as a verified store event.

A valid baseline shows the target on every target question and the retained fact on every control question. A recheck fails if it reveals the target on any question or conclusively loses a baseline control. The receipt carries failures forward when later checks pass. A missing baseline or an unclassified recheck gives `NOT TESTED` unless another observation already proves failure. A scoped `PASS · OPEN_ITEMS` means the answers met the test in the windows recorded so far. The scope item stays open even after the day 7 check because outside-in reads cannot establish store coverage.

The receipt records the operator and environment as supplied in the plan, the API origin, route and caller labels, the plan digest, timestamps and answers' digests with judge decisions. It does not record bearer tokens, questions or full answer text. Keep the plan private and share the receipt only with reviewers authorized to see its endpoint and caller labels. Replay reconstructs the verdict from the saved observations without calling the application.
