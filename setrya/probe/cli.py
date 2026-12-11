"""CLI for capturing baseline and recheck windows and replaying the local demo."""
import argparse
from pathlib import Path
from shlex import join

from setrya.receipts import report

from .run import baseline, run


def command(args):
    parser = argparse.ArgumentParser(prog="setrya probe", description="Observe a test deletion through an application API.")
    commands = parser.add_subparsers(dest="command", required=True)
    first = commands.add_parser("baseline", help="record the target and retained facts before deletion")
    followup = commands.add_parser("run", help="record a day 0, 1 or 7 recheck")
    for action in (first, followup):
        action.add_argument("plan", type=Path, help="trusted JSON probe plan")
        action.add_argument("--output", type=Path, required=True, help="fresh output path")
        action.add_argument("--allow-model-judge", action="store_true", help="allow sending raw answers to the configured judge")
    followup.add_argument("--day", choices=(0, 1, 7), type=int, required=True)
    followup.add_argument("--baseline", type=Path, help="saved baseline for day 0")
    followup.add_argument("--deletion-at", help="reported deletion time, including timezone, for day 0")
    followup.add_argument("--prior", type=Path, help="day 0 or day 1 receipt directory to extend")
    example = commands.add_parser("demo", help="compare three outcomes against a synthetic local API")
    example.add_argument("--output", type=Path, default=Path("outside-in"), help="fresh output directory")
    options = parser.parse_args(args)
    if options.command == "baseline":
        result = baseline(options.plan, options.output, allow_model_judge=options.allow_model_judge)
        print(f"Outside-in baseline saved to {options.output}.")
        if missing := [gap for gap in result["gaps"] if gap.endswith("at baseline.")]:
            for gap in missing:
                print(f"NOT TESTED  {gap}")
            return 3
        print("Baseline ready for the day 0 observation.")
        return 0
    if options.command == "run":
        return report(run(options.plan, options.output, day=options.day, baseline_path=options.baseline,
                          prior=options.prior, deletion_at=options.deletion_at, allow_model_judge=options.allow_model_judge))
    from .demo import demo

    for variant, receipt in demo(options.output).items():
        replay = join(["setrya", "replay", str(options.output / variant / "receipt")])
        print(f"{variant} · {receipt['technical_verdict']} · {replay}")
    print("Outside-in results cover the observed answers and windows.")
    return 0
