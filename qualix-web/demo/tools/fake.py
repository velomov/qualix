"""Stand-in for real tools in the demo: sleeps, prints a log, writes a report."""

import argparse
import random
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("kind", choices=["build", "junit", "cppcheck"])
parser.add_argument("--out", default="")
parser.add_argument("--seconds", type=float, default=1.0)
parser.add_argument("--fail", type=int, default=0, help="failing test cases / exit code")
parser.add_argument("--name", default="demo")
args = parser.parse_args()

steps = 8
for step in range(1, steps + 1):
    time.sleep(args.seconds / steps)
    print(f"\033[36m[{step}/{steps}]\033[0m {args.kind} {args.name}: step {step}", flush=True)

if args.kind == "build":
    print(
        "\033[32mbuild finished\033[0m"
        if not args.fail
        else "\033[31merror: undefined reference\033[0m"
    )
    sys.exit(args.fail)
if args.kind == "junit":
    cases = [
        f'<testcase classname="{args.name}" name="case_{i}" time="{random.random():.3f}"/>'
        for i in range(10 - args.fail)
    ]
    cases += [
        f'<testcase classname="{args.name}" name="failing_{i}" time="0.01">'
        f'<failure message="expected 1, got 2"/></testcase>'
        for i in range(args.fail)
    ]
    with open(args.out, "w") as stream:
        stream.write(f'<testsuite name="{args.name}">{"".join(cases)}</testsuite>')
    sys.exit(1 if args.fail else 0)
findings = "".join(
    f'<error id="unusedVariable" severity="style" msg="Unused variable: v{i}">'
    f'<location file="src/{args.name}.c" line="{10 + i}" column="5"/></error>'
    for i in range(args.fail)
)
with open(args.out, "w") as stream:
    stream.write(
        '<?xml version="1.0"?><results version="2"><cppcheck version="2.13"/><errors>'
        f"{findings}</errors></results>"
    )
