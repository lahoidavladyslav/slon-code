#!/usr/bin/env bash
# Live demo: slon fixes a benchmark case in a throwaway copy.
#   scripts/demo.sh bench/test/0NN_case            (record with: asciinema rec demo.cast -c "scripts/demo.sh ...")
set -euo pipefail
case_dir="${1:?usage: scripts/demo.sh <bench case dir> [extra slon args]}"; shift || true
work="$(mktemp -d)/repo"
cp -R "$case_dir/repo" "$work"
git -C "$work" init -q && git -C "$work" add -A && git -C "$work" -c user.name=demo -c user.email=demo@localhost commit -qm case
echo "── task ─────────────────────────────"; cat "$case_dir/task.md"; echo
slon -C "$work" --mode ask "$(cat "$case_dir/task.md")" "$@"
echo "── hidden tests ─────────────────────"
h="$(mktemp -d)"; cp -R "$case_dir/hidden_tests/." "$h/"
printf 'import sys\nsys.path.insert(0, %r)\n' "$work" > "$h/conftest.py"; : > "$h/pytest.ini"
(cd "$h" && python -I -B -m pytest -q -p no:cacheprovider .) || true
echo "── undo ─────────────────────────────"; slon undo -C "$work"; git -C "$work" status --short
