"""One command, offline, no API keys:  python run_all.py

1. Part 1 pipeline  -> outputs/validation_report.json,
                       normalized_panels.json, quantities.json
2. Test suite       -> 37 unit/integration tests
3. Part 2 eval      -> traces/*.json, EVAL_REPORT.md
                       (public single-turn + multi-turn + custom cases)
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def step(title: str, argv: list[str]) -> None:
    # flush so the header lands before the child process's output
    print(f"\n=== {title} ===", flush=True)
    result = subprocess.run([sys.executable] + argv, cwd=ROOT)
    if result.returncode != 0:
        print(f"FAILED: {title}", flush=True)
        sys.exit(result.returncode)


if __name__ == "__main__":
    step("Part 1: ingest -> validate -> normalize -> compute -> report",
         ["-m", "src.part1.pipeline"])
    step("Tests", ["-m", "unittest", "discover", "-q"])
    step("Part 2: agent eval run (public + custom), traces + EVAL_REPORT.md",
         ["-m", "src.part2.eval.run_eval"])
    print("\nAll green. See outputs/, traces/, EVAL_REPORT.md")
