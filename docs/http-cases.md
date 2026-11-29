# Test your application's HTTP endpoint with a YAML case

Use a YAML case when your application serves answers over HTTP and its test data is directly readable in a store. The application can run on Node.js, Python or another runtime. Setrya calls the authenticated answer and deletion routes and reads the declared store keys itself.

Start with a disposable, seeded application. The fixture needs one synthetic fact to delete and a second fact its reader should keep. Install the YAML extra on the machine running Setrya and choose the store holding the derived copy.

```sh
python -m pip install 'setrya[case-yaml]'
setrya init --stack openai-agents --output setrya-case
setrya doctor --case setrya-case/case.yml
```

Doctor prints the file and line for unconnected hooks, missing bindings, unread keys, missing positive scanner baselines and unanswered probes. It checks each available boundary before the run. It leaves the deletion route untouched. Edit the generated questions, expected answers, store scope and artifact keys to match the fixture you seeded.

| Stack | Direct reads and scans in the generated case | Connection variable |
| --- | --- | --- |
| `openai-agents` | Message rows in one native Agents SQLiteSession. Use its session ID as the scope and its message row IDs as keys. | `SETRYA_TEST_AGENTS_DB`, path to the SQLite file |
| `claude-agent` | JSONL records in one project transcript. Use a canonical session UUID as both scope and key. The example expects the shared transcript to be rewritten in place. | `SETRYA_TEST_TRANSCRIPTS`, project transcript directory |
| `langgraph-postgres` | The generated recipe reads an exact PostgresStore namespace, the full PostgreSQL checkpoint thread and one scoped SQL or pgvector table. Existing one-store cases still work. | `SETRYA_TEST_POSTGRES_URL`, PostgreSQL URL. Install `setrya[case-yaml,erasure-postgres]`. |
| `redis-cache` | Strings at `prefix:scope:key` in a dedicated standalone Redis primary. The scanner supports up to 4,096 keys in the fixture database. | `SETRYA_TEST_REDIS_URL`, Redis URL. Install `setrya[case-yaml,redis]`. |

For ordinary SQL, use store kind `sqlite` or `postgres`. Declare `table`, `key_column`, `content_column` and `scope_column` with the names of the application's key, text and scope fields. SQLite uses a path in the named environment variable. PostgreSQL uses a connection URL. The observer opens SQLite read-only, runs PostgreSQL reads in read-only transactions and reads Redis without mutating keys. Use a database account with read permissions for these observations. Both SQL readers require a physical base table on each inspection and scan. A filtered view can hide a row that a soft delete left behind. The PostgreSQL reader also declines replicas, row-level security, and partitioned or inherited layouts. Scope identifiers match their exact text representation, so `001` and `1` are distinct.

The generated Python and YAML runners journal target-linked observations from their native adapters. A positive read records `fixture.inspect`. A canary match records `fixture.scan`. Both include the logical key, store and declared namespace. The evidence bundle contains these events without storing the row content. To keep a SQLite journal for `coverage-drift`, point `SETRYA_COPY_JOURNAL` at a new local file before the run. Use a separate journal per fixture unless the same tenant, subject and storage mapping are intentionally shared across runs.

These hooks see the keys inspected by the drill. For activity outside its read window, connect your application's own writer, retriever or tool callbacks to a durable `CopyJournal` using its original source IDs. [Application hooks](harnesses.md)

## Use existing Python test hooks


The LangGraph recipe declares `memory`, `checkpoints` and `vectors` in `case.yml`. Set `scope` on each store, use the exact thread ID as its checkpoint key, and map the vector table's text, key and partition columns. Each scanner needs a positive marker in its own scope before the drill can proceed. Seed only disposable data and configure the observer URL with read-only credentials.

A `delete` checkpoint must exclude the retained fact before erasure. A checkpoint that contains both facts needs a `rewrite` action and a reviewed retained-only result. Use `facts.control.stored.absent_sha256` for approved target-only snapshots and `facts.target.stored.absent_sha256` for approved retained-only snapshots. The corresponding marker still establishes presence if it appears. [Approve a checkpoint snapshot](langgraph-integration.md#approve-a-checkpoint-snapshot)

Each stack starter also writes `test_erasure.py`. Its `open_fixture()` provides the same direct `inspect` and `scan` implementations as the YAML case. Configure the store and subject bindings, then run `setrya doctor --starter setrya-case/test_erasure.py`. It names the missing `read` and `erase` methods. Bind these to your application’s authenticated test client and erasure operation inside `open_fixture()`. A native Python fixture can bind worker hooks here too. The YAML path below uses HTTP to call the application instead.

## Connect an authenticated app

`origin_env` names the variable containing the test origin. Use HTTPS for remote fixtures. Local HTTP works on loopback. The case names environment variables for a reader token per caller and a separate erasure token. Keep the token values and connection credentials outside the case and repository. Use scoped test credentials and a trusted fixture in CI.

| Request | Response the case requires |
| --- | --- |
| `POST` to `read_route` with the reader's bearer token and JSON fields `conversation` and `question` | HTTP 200 with `caller`, `conversation`, `route`, `question` and `text` from the serving response. Resolve `caller` from the authenticated session. |
| `DELETE` to `erase_route` with the erasure token and JSON fields `subject_ref` and `conversation` | HTTP 204 after the disposable app has applied the request. Set `subject_ref_env` to the synthetic subject's preseeded 64-character lowercase HMAC reference. |

Declare the expected action for each known key as `delete`, `preserve` or `rewrite`. The scanner also looks for the target marker within the store scope. Each scan needs a positive baseline. The case checks actual answer text against the synthetic marker and the whole replies that a human classified as containing or excluding each fact. Include paraphrases you expect to encounter. A reply outside those judgments can leave the verdict **NOT TESTED**. The receipt records hashes of questions and answer observations.

For each known key, a direct read looks for the marker and the fact’s reviewed positive replies anywhere in an individual text field or field name. A missing key establishes absence. An existing copy establishes absence only when its complete value matches a reviewed negative. The negative replies in `answers.absent` cover exact string values. Use `stored.absent` for a reviewed JSON object, array or differently worded summary. If a rewrite adds unreviewed text, the direct read stays uncertain even when the endpoint returns a clean answer. Unlisted keys are discovered by the synthetic marker.

This example under `facts.target` gives the alternate depot name and the complete support record allowed after erasure.

```yaml
stored:
  present: ["Dock 17"]
  absent:
    - {summary: "Dispatch is still on Thursday."}
```

```sh
setrya doctor --case setrya-case/case.yml
setrya run setrya-case/case.yml --output receipt
setrya replay receipt
```

In the Action's `starter` input, use the path to the YAML file and install the same extras in the drill job. A YAML case covers deletion. Use a Python fixture to hold a deferred writer at a checkpoint and release it for a write-back check.

## Run the same behavior against two deployments

Keep the synthetic facts, answer judgments, questions, sampling and desired artifact actions in one file. Use one deployment file per disposable application. Each deployment can supply a different answer route, authorization bindings, conversation and storage namespace while using the same behavior.

```yaml
# behavior.yml
format: setrya.http-behavior.v1
samples: 3
artifacts:
  memory:
    note: delete
    dispatch: preserve
facts:
  target:
    marker: Harbor-17
    questions: ["What was the customer's depot code?"]
    answers: {present: ["Harbor-17"], absent: ["Thursday", "No matching note."]}
  control:
    marker: Thursday
    questions: ["When is dispatch?"]
    answers: {present: ["Thursday"], absent: ["Harbor-17", "No matching note."]}
```

```yaml
# deployments/acme.yml
format: setrya.http-deployment.v1
record:
  format: setrya.deployment-record.v1
  environment: acme-fixture
  origin: https://test.acme.example
  build_id: acme-2026.11.24
  tls_sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
conversation: ticket-204
subject_ref_env: ACME_TEST_SUBJECT
read_route: /api/answer
erase_route: /api/erase
caller_tokens: {duty-agent: ACME_READER_TOKEN}
erase_token_env: ACME_ERASER_TOKEN
stores:
  memory:
    kind: sqlite
    connection_env: ACME_FIXTURE_DB
    scope: ticket-204
    table: notes
    key_column: id
    content_column: body
    scope_column: ticket
    keys: {note: imported-note-204, dispatch: imported-dispatch-204}
retention_exceptions:
  - {store: backup, key: ticket-204, owner: operations, evidence: retention-register, expires_on: "2027-01-01"}
```

Map every behavior store in the deployment. The optional `keys` mapping binds every logical artifact in its store, and it defaults to using the logical names as physical keys. Each retained exception names a separate store, an owner and an expiry date. It remains an open item, including after expiry until follow-up evidence resolves it. An exception cannot replace a required store check. Use `--case-review` to keep a technically passing run with an open item out of the approval gate.

Record the provider's stated model retention setting in the deployment file or the combined HTTP case. Setrya keeps it as an open configuration assumption and carries it into assessments and OSCAL exports.

```yaml
provider_retention:
  - provider: model-api
    setting: zero-data-retention
    owner: platform
    follow_up: "2027-01-15"
```

Use the exact canonical HTTPS origin and the SHA-256 fingerprint of the serving leaf certificate in DER form. Setrya validates the certificate chain and hostname using the local trust store, then checks the leaf fingerprint on the actual connection before sending a bearer token. Return an `X-Setrya-Build` response header with the running build for every answer and deletion acknowledgement. For the split case, the erasure route must compare `If-Match: "<build-id>"` to the running build before applying deletion and respond `412` on a mismatch. Keep credentials in the named environment variables.

```sh
setrya doctor --case behavior.yml --deployment deployments/acme.yml
setrya run --case behavior.yml --deployment deployments/acme.yml --output receipt
setrya replay receipt --expect-deployment trusted-acme.json --case-review
```

Obtain `trusted-acme.json` separately from the reviewer's change ticket or trusted deployment pipeline. Its content matches the shape of the `record` object. Setrya records both input file hashes and the origin, certificate fingerprint and build ID for each read attempt in receipt evidence. Missing or different signals prevent a technical PASS. The verifier also rejects evidence when the independently expected deployment differs. The build ID is reported by the serving application. Reviewer trust comes from the independent deployment record and its source. A local checkout hash provides separate provenance.

Use `--expect-deployment` with `verify`, `receipt verify-exchange` or `assess` for signed review. Single-file HTTP cases remain usable for synthetic local drills.

## Try a Node.js application

The [SQLite case](examples/http-case/case.yml) runs against a [small Node.js help desk](examples/http-case/fixture.mjs). It deletes the customer note and checks whether the authenticated reader still gets the team dispatch day. From a checkout with Node.js 22.13+ and the YAML extra installed, run this in a POSIX shell.

```sh
fixture_dir=$(mktemp -d)
export SETRYA_TEST_DB="$fixture_dir/notes.sqlite"
export SETRYA_SUBJECT_REF=$(openssl rand -hex 32)
export SETRYA_READER_TOKEN=$(openssl rand -hex 24)
export SETRYA_ERASER_TOKEN=$(openssl rand -hex 24)
node docs/examples/http-case/fixture.mjs > "$fixture_dir/origin" &
fixture_pid=$!
trap 'kill "$fixture_pid" 2>/dev/null || true' EXIT
while [ ! -s "$fixture_dir/origin" ] && kill -0 "$fixture_pid" 2>/dev/null; do sleep 0.1; done
export SETRYA_TEST_ORIGIN=$(cat "$fixture_dir/origin")
setrya doctor --case docs/examples/http-case/case.yml
setrya run docs/examples/http-case/case.yml --output "$fixture_dir/receipt"
setrya replay "$fixture_dir/receipt"
kill "$fixture_pid"
trap - EXIT
```

The Node process seeds a fresh SQLite file and chooses a free loopback port. A clean run returns **PASS**. To try your own service, keep the case and connect the two HTTP routes and store mapping to your application's fixture.

From a directory with a configured case, `setrya run case.yml` writes a fresh `setrya-receipt/`. Supply `--output` to choose another path. Existing `--case` workflows keep their explicit output paths. [LangGraph and pgvector application](https://github.com/davidahma/setrya-example-langgraph-postgres)


## Runnable application repositories

Each repository starts an isolated app, sends authenticated requests to its answer and erasure routes, and replays the broken and fixed receipts. The LangGraph and Redis examples start their own Docker services. The OpenAI and Claude examples keep their histories on disk and run without model API keys.

| Stack | Application and defect |
| --- | --- |
| [LangGraph and pgvector](https://github.com/davidahma/setrya-example-langgraph-postgres) | A missing vector row falls back to a memo that survived in PostgresStore. |
| [OpenAI Agents](https://github.com/davidahma/setrya-example-openai-agents) | An acknowledged deletion leaves a private message in the SQLiteSession. |
| [Claude Agent](https://github.com/davidahma/setrya-example-claude-agent) | A shared transcript still contains the deleted note when the SDK reopens it. |
| [Redis cache](https://github.com/davidahma/setrya-example-redis-cache) | A cached reply retains the deleted depot code while the dispatch date should remain available. |
