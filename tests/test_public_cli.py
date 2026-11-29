"""Exercise the public-facing example, exit mappings and the comment boundary."""
import contextlib
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from setrya.core.receipt_v3 import answer_records
from setrya.cli import main
from setrya import POSITIONING

ROOT = Path(__file__).resolve().parents[1]
SPEC = spec_from_file_location("setrya_action", ROOT / "scripts" / "action.py")
action = module_from_spec(SPEC)
SPEC.loader.exec_module(action)


class PublicCLI(unittest.TestCase):
    def test_workspace_and_delete_only_handoff(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()) as log:
            out = Path(tmp, "demo")
            self.assertEqual(main(["demo", "--output", str(out)]), 0)
            self.assertEqual(main(["replay", str(out / "broken")]), 1)
            self.assertEqual(main(["replay", str(out / "guarded" / "erasure-receipt.json")]), 0)
            self.assertEqual(main(["replay", str(out / "guarded"), "--case-review"]), 3)
            result = json.loads((out / "broken/erasure-evidence.json").read_bytes())
            self.assertEqual({row["caller"] for row in answer_records(result, "final")}, {"support-lead", "account-manager"})
            for row in answer_records(result, "final")[::2]:
                self.assertEqual(row["judgments"]["target"][0]["excerpt"], "cobalt-bridge.example")
            starter = Path(tmp, "starter")
            self.assertEqual(main(["init", "--output", str(starter)]), 0)
            args = ["--starter", str(starter / "test_erasure.py")]
            self.assertEqual(main(["doctor", *args]), 0)
            self.assertEqual(main(["run", *args, "--output", f"{tmp}/case"]), 0)
            self.assertIn("READY", log.getvalue())

    def test_primary_options_route_with_equals_or_separate_arguments(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()):
            self.assertEqual(main(["demo", "--mode=deletion", f"--output={tmp}/workspace"]), 0)
            self.assertTrue(Path(tmp, "workspace/guarded/erasure-receipt.json").is_file())
            self.assertEqual(main(["init", "--scope=tenant", f"--output={tmp}/policy"]), 0)
            self.assertTrue(Path(tmp, "policy/policy.json").is_file())
            self.assertEqual(main(["demo", "--scope=tenant", f"--output={tmp}/tenant"]), 0)
            self.assertTrue(Path(tmp, "tenant/receipt/erasure-receipt.json").is_file())

    def test_write_back_cli_alias_uses_the_historical_evidence_mode(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()):
            starter = Path(tmp, "starter")
            self.assertEqual(main(["init", "--output", str(starter)]), 0)
            self.assertEqual(main(["demo", "--mode=write-back", f"--output={tmp}/workspace"]), 0)
            args = ["--starter", str(starter / "test_erasure.py")]
            for mode in ("write-back", "late-write"):
                with self.subTest(mode=mode):
                    receipt = Path(tmp, mode)
                    self.assertEqual(main(["doctor", *args, "--mode", mode]), 0)
                    self.assertEqual(main(["run", *args, "--mode", mode, "--output", str(receipt)]), 0)
                    self.assertEqual(main(["replay", str(receipt)]), 0)
                    result = json.loads((receipt / "erasure-receipt.json").read_bytes())
                    self.assertEqual((result["mode"], result["race"]), ("late-write", "exercised"))

    def test_generated_starters_report_the_connected_workers_journal(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()):
            for name, command in (("workspace", ["init"]), ("shared", ["init", "erasure"])):
                with self.subTest(starter=name):
                    directory = Path(tmp, name)
                    self.assertEqual(main([*command, "--output", str(directory)]), 0)
                    starter = directory / "test_erasure.py"
                    wired = """from functools import partial
from setrya.examples.workspace import CASE, open_fixture as workspace_fixture

open_fixture = partial(workspace_fixture, shared=True, guarded=False, record_writes=True)

"""
                    main_guard = 'if __name__ == "__main__":'
                    starter.write_text(starter.read_text().replace(main_guard, wired + main_guard, 1))
                    direct_args = [str(starter), "--mode", "write-back", "--output", str(directory / "direct")]
                    with (contextlib.redirect_stdout(StringIO()) as direct, patch.object(sys, "argv", direct_args),
                          self.assertRaises(SystemExit) as exited):
                        runpy.run_path(str(starter), run_name="__main__")
                    self.assertEqual(exited.exception.code, 1)

                    with contextlib.redirect_stdout(StringIO()) as wrapped:
                        self.assertEqual(main(["run", "--starter", str(starter), "--mode", "write-back",
                                               "--output", str(directory / "wrapped")]), 1)
                    lead = "Stale write-back: the worker turn at journal entry 0 wrote a copy captured before deletion."
                    self.assertEqual(direct.getvalue().splitlines()[0], lead)
                    self.assertEqual(wrapped.getvalue().splitlines()[0], lead)

    def test_person_scope_uses_the_primary_fixture_and_examples(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()):
            for name, scope in (("split", ["--scope", "person"]), ("equals", ["--scope=person"])):
                output = Path(tmp, name)
                starter = output / "starter"
                with self.subTest(name=name):
                    self.assertEqual(main(["init", *scope, "--output", str(starter)]), 0)
                    run_args = ["--starter", str(starter / "test_erasure.py")]
                    self.assertEqual(main(["doctor", *run_args]), 0)
                    self.assertEqual(main(["run", *scope, *run_args, "--output", str(output / "run")]), 0)
                    workspace = output / "workspace"
                    example = ["workspace"] if name == "split" else []
                    self.assertEqual(main(["demo", *example, *scope, "--output", str(workspace)]), 0)
                    result = json.loads((workspace / "guarded" / "erasure-receipt.json").read_bytes())
                    self.assertEqual(set(result["case"]["callers"]), {"support-lead", "account-manager"})
            with patch("setrya.erasure.investigation.run_demo", return_value=0) as analyst:
                for cmd in (["demo", "analyst", "--scope=person"], ["erasure", "demo", "--scope=person"],
                            ["demo", "erasure", "--scope", "person"], ["demo", "--scope", "person", "--example=shared"]):
                    self.assertEqual(main(cmd), 0)
                self.assertEqual(analyst.call_count, 4)
            legacy = Path(tmp, "legacy")
            self.assertEqual(main(["init", "erasure", "--scope=person", "--output", str(legacy)]), 0)
            self.assertTrue((legacy / "answer_cache.py").is_file())
            for command in ("init", "demo"):
                with contextlib.redirect_stdout(StringIO()) as help_text, self.assertRaises(SystemExit):
                    main([command, "--help"])
                self.assertIn("--scope {person,tenant}", help_text.getvalue())

    def test_scoped_replay_and_verification_use_the_receipts_actual_scope(self):
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
            person, tenant = Path(tmp, "person"), Path(tmp, "tenant")
            self.assertEqual(main(["demo", "--mode", "deletion", "--output", str(person)]), 0)
            self.assertEqual(main(["demo", "--scope", "tenant", "--output", str(tenant)]), 0)
            key, signature = Path(tmp, "key"), Path(tmp, "signature")
            key.write_text("test key")
            signature.write_text("test signature")
            for scope, wrong, folder in (("person", "tenant", person / "guarded"), ("tenant", "person", tenant / "receipt")):
                for cmd in (["replay"], ["erasure", "replay"]):
                    self.assertEqual(main([*cmd, str(folder), "--scope", scope]), 0)
                    self.assertEqual(main([*cmd, str(folder), "--scope", wrong]), 2)
                verify = ["verify", "--receipt", str(folder / "erasure-receipt.json"), "--bundle", str(signature), "--key", str(key)]
                with patch("setrya.offboarding.signature.subprocess.run") as cosign:
                    self.assertEqual(main([*verify, "--scope", wrong]), 2)
                    cosign.assert_not_called()
                    self.assertEqual(main([*verify, "--scope", scope]), 0)
                    self.assertEqual(main(verify), 0)
                    self.assertEqual(cosign.call_count, 2)
            legacy = ROOT / "tests/fixtures/offboarding-receipt-axiom-v0.3.2.json"
            with patch("setrya.offboarding.signature.subprocess.run") as cosign:
                verify = ["verify", "--receipt", str(legacy), "--bundle", str(signature), "--key", str(key)]
                self.assertEqual(main([*verify, "--scope", "person"]), 2)
                self.assertEqual(main([*verify, "--scope", "tenant"]), 0)
                cosign.assert_called_once()

    def test_starter_without_receipt_reports_a_safe_diagnostic(self):
        with TemporaryDirectory() as tmp:
            starter = Path(tmp, "starter.py")
            args = ["run", "--starter", str(starter), "--output", str(Path(tmp, "out"))]
            for code in (0, 1, 2, 3):
                starter.write_text(f"raise SystemExit({code})\n")
                with self.subTest(code=code), contextlib.redirect_stderr(StringIO()) as err:
                    self.assertEqual(main(args), 3 if code == 3 else 2)
                    self.assertIn("NOT TESTED" if code == 3 else "ERROR", err.getvalue())
                    self.assertIn(f"exited {code} before writing a receipt", err.getvalue())

    def test_doctor_validates_the_contract_before_opening_and_preserves_hook_errors(self):
        with TemporaryDirectory() as tmp:
            starter = Path(tmp, "starter.py")
            args = ["doctor", "--starter", str(starter)]
            starter.write_text("def open_fixture():\n    raise AssertionError('setup was called')\n")
            with contextlib.redirect_stderr(StringIO()) as err:
                self.assertEqual(main(args), 2)
                self.assertIn("define a SharedCase named CASE", err.getvalue())
            starter.write_text("from setrya.examples.workspace import SIMPLE as CASE\n"
                               "def open_fixture():\n    raise KeyError('private setting')\n")
            with contextlib.redirect_stderr(StringIO()) as err:
                self.assertEqual(main(args), 2)
                self.assertIn("KeyError", err.getvalue())
                self.assertNotIn("private setting", err.getvalue())
            starter.write_text("from contextlib import contextmanager\nfrom dataclasses import replace\n"
                               "from setrya.examples.workspace import SIMPLE, open_fixture as workspace\n"
                               "CASE = replace(SIMPLE, scan_stores=('notes',), require_lineage=True)\n"
                               "open_fixture = workspace\n")
            with contextlib.redirect_stdout(StringIO()) as out:
                self.assertEqual(main(args), 3)
                self.assertIn("Missing fixture methods: scan, lineage", out.getvalue())

    def test_action_distinguishes_live_error_evidence_from_an_old_error_receipt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            starter = root / "starter.py"
            starter.write_text(
                "import sys\nfrom setrya.examples.workspace import SIMPLE, open_fixture\n"
                "from setrya.erasure.v3 import run_shared\n"
                "def read(*args): raise ConnectionError('fixture unavailable')\n"
                "with open_fixture() as (subject, app, items):\n"
                "    app.read = read\n"
                "    run_shared(subject, case=SIMPLE, application=app, mode='deletion', "
                "output=sys.argv[-1])\nraise SystemExit(2)\n")
            extra = root / "supporting fixture.py"
            extra.write_text("# Supporting fixture for the Action.\n")
            for name, status in (("original", "OPEN_ITEMS"), ("copy", "UNAVAILABLE")):
                output = root / name
                log = root / (name + ".outputs")
                env = {"SETRYA_STARTER": str(starter), "SETRYA_MODE": "deletion", "SETRYA_OUTPUT": str(output),
                       "SETRYA_TEST_FILES": f"\n{extra}\n",
                       "GITHUB_OUTPUT": str(log), "GITHUB_STEP_SUMMARY": str(root / "summary")}
                with patch.dict(os.environ, env), patch.object(action, "require_version"), contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
                    self.assertEqual(action.run(), 2)
                    self.assertIn("review-status=" + status, log.read_text())
                if name == "original":
                    receipt = json.loads((output / "erasure-receipt.json").read_bytes())
                    self.assertIn(extra.name, [row["path"] for row in receipt["provenance"]["test_files"]])
                starter.write_text("import shutil, sys\nfrom pathlib import Path\n"
                                   "shutil.copytree(Path(__file__).parent / 'original', sys.argv[-1])\n"
                                   "raise SystemExit(2)\n")

    def test_public_help_names_only_primary_commands(self):
        with contextlib.redirect_stdout(StringIO()) as out, self.assertRaises(SystemExit):
            main(["--help"])
        help_text = out.getvalue()
        self.assertIn(POSITIONING, help_text)
        self.assertIn("{init,run,doctor,replay,demo,journal,branches,conformance,crypto-erasure,mcp,receipt,recheck,discovery,route-coverage,coverage-drift,assess,probe,observe,verify}", help_text)
        self.assertIn("doctor", help_text)
        self.assertIn("scan Python PDF writes", help_text)
        self.assertNotIn("qualify", help_text)

    def test_four_action_outputs_and_comment_allowlist(self):
        for code, review, label in (("0", "OPEN_ITEMS", "PASS"), ("1", "RESIDUAL_FOUND", "FAIL"),
                                    ("2", "UNAVAILABLE", "ERROR"), ("3", "OPEN_ITEMS", "NOT TESTED")):
            self.assertIn(label, action.summary(code, review))
        for code, status in (("0", "UNAVAILABLE"), ("1", "READY_FOR_REVIEW"), ("0", "@reviewer")):
            with self.assertRaises(ValueError):
                action.summary(code, status)
        with TemporaryDirectory() as tmp:
            event = Path(tmp, "event.json")
            head = "a" * 40
            event.write_text(json.dumps({"number": 3, "pull_request": {"base": {"repo": {"full_name": "owner/repo"}},
                                                                          "head": {"sha": head}}}))
            env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": str(event), "GITHUB_REPOSITORY": "owner/repo",
                   "GITHUB_RUN_ID": "12", "GITHUB_SERVER_URL": "https://git.enterprise.example",
                   "SETRYA_CODE": "1", "SETRYA_REVIEW": "RESIDUAL_FOUND", "SETRYA_ARTIFACT": "456",
                   "SETRYA_SUMMARY": '[["answer","final",1]]'}
            comments = [{"body": action.MARKER + "\n", "id": 1, "user": {"type": "User", "login": "tester"}}]
            writes = []
            def api(method, path, data=None):
                if method == "GET":
                    return comments if "/comments?" in path else {"head": {"sha": head}}
                writes.append((method, path, data))
                if method == "POST":
                    comments.append({"body": data["body"], "id": 42, "user": {"type": "Bot", "login": "github-actions[bot]"}})
            with patch.dict(os.environ, env), patch.object(action, "api", side_effect=api):
                self.assertEqual(action.comment(), 0)
                self.assertEqual(action.comment(), 0)
                self.assertEqual([(m, path) for m, path, _ in writes],
                                 [("POST", "repos/owner/repo/issues/3/comments"), ("PATCH", "repos/owner/repo/issues/comments/42")])
                body = writes[-1][2]["body"]
                self.assertIn("erasure-evidence.json#/final/answers", body)
                self.assertIn("https://git.enterprise.example/owner/repo/actions/runs/12/artifacts/456", body)
                with patch.dict(os.environ, {"SETRYA_CODE": "0\nPASS"}), self.assertRaises(ValueError):
                    action.comment()
                with patch.dict(os.environ, {"SETRYA_SUMMARY": '[["arbitrary text","final",1]]'}), self.assertRaises(ValueError):
                    action.comment()
                comments[-1]["body"] = action.LEGACY_MARKER + "\nPrevious release"
                self.assertEqual(action.comment(), 0)
                self.assertEqual(writes[-1][:2], ("PATCH", "repos/owner/repo/issues/comments/42"))
                self.assertTrue(writes[-1][2]["body"].startswith(action.MARKER + "\n"))
                head = "b" * 40
                self.assertEqual(action.comment(), 0)
                self.assertEqual(len(writes), 3)

    def test_action_routes_rest_calls_to_enterprise_api(self):
        env = {"GITHUB_API_URL": "https://git.enterprise.example/api/v3/", "GH_TOKEN": "synthetic"}
        with patch.dict(os.environ, env), patch.object(action, "build_opener") as opener:
            response = opener.return_value.open.return_value
            response.__enter__.return_value = StringIO('{"id": 42}')
            result = action.api("PATCH", "repos/owner/repo/issues/comments/42", {"body": "verdict"})
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://git.enterprise.example/api/v3/repos/owner/repo/issues/comments/42")
        self.assertEqual(request.method, "PATCH")
        self.assertEqual(result["id"], 42)

    def test_scoped_caller_and_discovered_store_link_to_the_decisive_read(self):
        receipt = {"case": {"callers": ["team/alice"], "artifacts": []},
                   "failures": ["team/alice lost the retained finding at final read.",
                                "Discovered copy cache/a still exists at final read."],
                   "gaps": [], "open_items": [], "errors": []}
        rows = action.signals(receipt)
        self.assertIn(["control", "final", 1], rows)
        self.assertIn(["discovered", "final", 1], rows)
        receipt["case"]["artifacts"].append({"store": "team", "key": "alice"})
        self.assertIn(["failure", "final", 1], action.signals(receipt))

    def test_legacy_console_warns_on_stderr_and_preserves_the_verdict(self):
        from setrya.cli import console_main
        with patch("sys.argv", ["setrya", "check", "missing-drill.toml"]), \
                contextlib.redirect_stderr(StringIO()) as stderr, contextlib.redirect_stdout(StringIO()) as stdout:
            self.assertEqual(console_main(), 2)
        self.assertIn("scheduled for removal in 2.0", stderr.getvalue())
        self.assertNotIn("Deprecation", stdout.getvalue())

    def test_action_version_mismatch_rejects_before_opening_fixture(self):
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "outputs"
            env = {"SETRYA_OUTPUT": tmp, "GITHUB_OUTPUT": str(log), "GITHUB_STEP_SUMMARY": str(Path(tmp) / "summary")}
            with patch.dict(os.environ, env), patch.object(action.metadata, "version", return_value="0.0.1"), \
                    patch("setrya.erasure.cli.run_person_starter") as run, contextlib.redirect_stderr(StringIO()):
                self.assertEqual(action.run(), 2)
                run.assert_not_called()
                self.assertIn("review-status=UNAVAILABLE", log.read_text())

    def test_failed_discovery_demo_publishes_nothing(self):
        from setrya.discovery import demo
        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()) as out:
            folder = Path(tmp, "discovery-test")
            with patch.object(demo, "_require_demo_dependencies"), \
                    patch.object(demo, "open_fixture", side_effect=RuntimeError("fixture failed")):
                with self.assertRaises(RuntimeError):
                    demo.run_demo(folder)
            self.assertFalse(folder.exists())
            self.assertEqual(out.getvalue(), "")

    def test_discovery_extra_preflight_creates_no_parent(self):
        from setrya.drill import InputError
        from setrya.discovery import demo

        with TemporaryDirectory() as tmp, contextlib.redirect_stdout(StringIO()) as stdout:
            parent = Path(tmp, "new")
            with patch.object(demo, "_require_demo_dependencies", side_effect=InputError("missing LangGraph extra")):
                with self.assertRaisesRegex(InputError, "missing LangGraph extra"):
                    demo.run_demo(parent / "evidence")
            self.assertFalse(parent.exists())
            self.assertEqual(stdout.getvalue(), "")
