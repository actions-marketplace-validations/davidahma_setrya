"""Build the synthetic assessment signed by the Setrya main workflow."""

import json
import os
from hashlib import sha256
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory

from setrya.examples.memory_review import CLIENT, LANES, SYSTEM


def main():
    output = Path(sys.argv[1]).resolve()
    policy = Path(__file__).resolve().parents[1] / ".github" / "assessment-operator-policy.json"
    cli = (sys.executable, "-m", "setrya")
    with TemporaryDirectory(prefix="setrya-operator-") as folder:
        workspace = Path(folder) / "fixture"
        subprocess.run([*cli, "demo", "memory-review", "--output", str(workspace)], check=True, timeout=90)
        plan = workspace.parent / "plan.json"
        plan.write_text(json.dumps({"format": "setrya.assessment-input.v1", "client": CLIENT, "repositories": [{
            "name": SYSTEM,
            "commit": os.environ["GITHUB_SHA"],
            "checks": [],
            "receipts": [f"fixture/{lane}" for lane in LANES],
        }]}), encoding="utf-8")
        subprocess.run([*cli, "assess", "build", "--plan", str(plan), "--output", str(output), "--setrya-operator",
                        "--operator-policy", str(policy)],
                       check=True, timeout=180)
        manifest = json.loads((output / "assessment.json").read_bytes())
        execution = manifest["execution"]
        if execution["scope"] != "synthetic" or execution["ci"]["workflow_ref"] != os.environ["GITHUB_WORKFLOW_REF"]:
            raise RuntimeError("The signed assessment differs from the synthetic workflow policy.")
        rows = manifest["repositories"][0]["receipts"]
        actual = {(sha256((workspace / lane / "erasure-receipt.json").read_bytes()).hexdigest(), *verdict)
                  for lane, verdict in LANES.items()}
        if len(rows) != len(LANES) or {(row["receipt_sha256"], row["verdict"], row["review"]) for row in rows} != actual:
            raise RuntimeError("The replay receipts differ from the signed synthetic assessment.")
        copytree(workspace, output.with_name(output.name + "-evidence"))


if __name__ == "__main__":
    main()
