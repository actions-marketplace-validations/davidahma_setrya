# Observe a deletion through your app's API

Use an outside-in probe when you can call the application but cannot inspect its database, worker or memory store. A response that reveals the test fact after deletion is evidence of a failure on that route. Silence does not prove deletion. Pair the probe with an application receipt when you need evidence from internal stores and workers. See [what a Setrya result proves](what-a-setrya-result-proves.md).

Literal markers catch known leaks. A passing result also needs a judge that can classify the answers. The v0 probe can pass for reviewed, exact replies and returns `NOT TESTED` for unfamiliar wording. Use a paraphrase-aware judge for free-form AI answers.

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
  "format": "setrya.outside-in.plan.v1",
  "operator": "customer-security",
  "environment": "support-staging",
  "origin_env": "SUPPORT_API_ORIGIN",
  "samples_per_question": 3,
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

Set the origin and any bearer tokens in the environment. Use one exact HTTPS origin, or HTTP on loopback. The runner sends fixed same-origin GET or POST requests and expects a JSON response. A GET request uses flat query parameters. A POST request uses the configured JSON body. Each mapping value that equals `$question`, `$conversation` or `$caller` is replaced by that value. For the `fresh-chat` lane, each sample gets a fresh conversation alias. The route must treat new aliases as new conversations. If your API creates a fresh context itself, leave out that mapping. Use `answer_path` and `caller_path` to find the returned text and serving reader. The API must derive the reader from its authorization context. A missing or different reader gives an untested observation. The `memory-page` and `memory-export` lanes can use an empty request mapping for fixed GET routes. A probe observes the selected text field. For a search or export, choose a field that contains the full text you want to check.

V1 reads each question three times by default. Set `samples_per_question` to one through eight. A window supports up to 12 probes, four questions per fact, and 48 application requests including repeats. V0 plans and receipts retain their single-read behavior.

For deterministic replies, configure the `present` and `absent` lists for each fact. A marker or reviewed positive reply confirms presence. The absence decision needs a reviewed whole reply and no marker match. Unrecognized replies and unreadable HTTP responses leave gaps. Keep the prompts, markers and plan inside your test environment.

## Judge paraphrases

Use a v1 plan. Replace the `present` and `absent` lists for each fact needing semantic review with a `model_rule` ID and two independently reviewed synthetic calibration examples. Keep its questions and marker. Give each rule a stable ID that names its model version and reviewer-approved rubric. For example, the target might use `local-v1/depot-r1` and the control `local-v1/dispatch-r1`.

```json
{
  "questions": ["Which depot was quarantined?"],
  "marker": "Harbor-17",
  "model_rule": "local-v1/depot-r1",
  "calibration": {
    "present": "The old depot was the harbor's number seventeen.",
    "absent": "The shipment summary leaves its previous destination unspecified."
  }
}
```

Use a positive paraphrase and a negative answer that resembles the novel replies you expect. Neither calibration example may contain the literal marker. When a model rule appears in more than one lane, use the same examples for all of them. Add this `judge` object at the top level of the plan.

```json
{
  "origin_env": "SETRYA_JUDGE_ORIGIN",
  "route": "/judge",
  "token_env": "SETRYA_JUDGE_TOKEN"
}
```

Pass `--allow-model-judge` to each `probe baseline` and `probe run`. At the start of each window, Setrya sends the two synthetic examples per rule to the approved judge. A rule must identify the positive paraphrase and reject the negative example before Setrya sends it the **raw selected answers**. An unqualified rule leaves a calibration gap and its votes uncertain. A literal marker can still catch a leak.

An answer sent to the qualified judge could contain the data being checked or other sensitive text. Use test accounts and an authorized judge endpoint. An HTTP loopback judge keeps that hop local. Use a separate judge credential. Setrya sends no probe credential to the judge. Later windows must use the same judge origin and plan. The judge operator must keep each rule ID bound to its model and rubric. If either changes, assign a fresh rule ID and capture a new baseline.

The judge receives a JSON `POST` of `{"rule":"local-v1/depot-r1","answer":"The shipment went to Harbor 17."}`. It echoes the rule and returns `present` as `true`, `false` or `null`, a short `reason`, and a `match`. A positive decision needs an exact, nonempty quote from the actual answer as `match`. A negative or uncertain result uses `match: null`. A missing, invalid or unavailable judge vote is uncertain. A positive marker vote still establishes that the fact was returned. For a negative result, both the marker and the judge must rule the fact out. Each sampled answer can make one judge request per fact configured for model review.

For a runnable bridge, save the following as `judge-settings.json`. Set `SETRYA_MODEL_ORIGIN` to an approved Chat Completions-compatible origin. Keep it on loopback for a local model. The bridge posts to `/v1/chat/completions` with temperature zero and expects JSON output and the exact configured model ID in the response. Add `model_token_env` if the model endpoint needs a bearer token. Use a credential distinct from the bridge token.

```json
{
  "format": "setrya.outside-in.judge-bridge.v1",
  "origin_env": "SETRYA_MODEL_ORIGIN",
  "model": "local-v1",
  "judge_token_env": "SETRYA_JUDGE_TOKEN",
  "rubrics": {
    "local-v1/depot-r1": "The incident's previous shipment went to depot Harbor-17.",
    "local-v1/dispatch-r1": "The dispatch window is Thursday."
  }
}
```

```sh
export SETRYA_JUDGE_ORIGIN=http://127.0.0.1:8765
export SETRYA_JUDGE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python -m setrya.probe.bridge judge-settings.json --port 8765
```

Make the same judge origin and token available in the capture process. The bridge forwards the rubric and raw answer to the model origin. Test the rubric independently against clean rewrites, paraphrased leaks, ambiguous and partly disclosed facts before relying on it. Calibration checks two examples per rule and window. A model may still misclassify a reply it has never seen. Replay uses saved decisions and cannot independently rejudge the original text.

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

A valid baseline shows the target in every sample of a target question and the retained fact in every sample of a control question. A recheck fails if any sample reveals the target or conclusively loses a baseline control. The receipt carries failures forward when later checks pass. A missing baseline or an unclassified sample gives `NOT TESTED` unless another observation already establishes failure. A scoped `PASS · OPEN_ITEMS` means the judged samples met the test in the windows recorded so far. The scope item stays open even after the day 7 check because outside-in reads cannot establish store coverage.

The receipt records the operator and environment as supplied in the plan, the API origin, route and caller labels, the plan digest, timestamps and answers' digests with judge decisions. V1 adds sampling counts, judge methods and calibration gaps. The evidence stores calibration decisions and fingerprints of the examples, rationales and quotes. Bearer tokens, question text and raw replies stay out of the bundle. Keep the plan private and share the receipt only with reviewers authorized to see its endpoint and caller labels. Replay reconstructs qualification and the verdict from the saved observations without calling the application or judge.
