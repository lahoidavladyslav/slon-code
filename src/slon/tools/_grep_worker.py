"""Regex matching in a child process so a catastrophic pattern can be killed by a timeout.

Run as `python -I _grep_worker.py` with JSON on stdin: {"pattern", "ignore_case", "files": [[rel, abs], ...],
"max_line", "limit"}. Prints matching lines "rel:line: text". Only stdlib, no project imports.
"""

import json
import re
import sys


def main() -> None:
    req = json.load(sys.stdin)
    rx = re.compile(req["pattern"], re.I if req["ignore_case"] else 0)
    out = 0
    for rel, path in req["files"]:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                if rx.search(line[:2000]):
                    sys.stdout.write(f"{rel}:{i}: {line.rstrip()[: req['max_line']]}\n")
                    out += 1
                    if out > req["limit"]:
                        return


if __name__ == "__main__":
    main()
