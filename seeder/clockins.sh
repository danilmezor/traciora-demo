#!/usr/bin/env bash
# seeder/clockins.sh <install root>: `python -m seeder clockins` on a release install of the demo, for a timer that runs
# it every 5 minutes. It runs inside the install's running API container, which already holds the database address and
# reads the vault through its own entrypoint: no secret, setting or Compose file is needed here, and while the API is
# stopped (an update, a rebuild of the demo) nothing is written. This checkout's code and the files it reads go in over
# stdin and are gone when the command ends. Prints one CLOCKINS line, or one line on stderr and a non-zero exit.
set -euo pipefail
fail() { echo "clockins: $*" >&2; exit 1; }

[ $# -eq 1 ] || fail "usage: seeder/clockins.sh <install root>"
[ -d "$1" ] || fail "no install at $1"
root=$(cd "$1" && pwd -P)
seed=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)

api=$(docker ps -q --filter label=com.docker.compose.service=api --filter label=com.docker.compose.oneoff=False \
  --filter "label=com.docker.compose.project.working_dir=$root" 2>&1) || fail "docker does not answer: ${api%%$'\n'*}"
[ -n "$api" ] || fail "the API of $root is not running"
[ "$(wc -l <<<"$api")" -eq 1 ] || fail "more than one API container runs for $root"

main='import os, runpy, sys, tarfile, tempfile
with tempfile.TemporaryDirectory(prefix="demo-seed-") as seed:
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
        tar.extractall(seed, filter="data")
    sys.path.insert(0, seed)
    from traciora.core.common.tenant_settings import load_process_environment
    load_process_environment()
    sys.argv = ["seeder", "clockins", "--client-id", os.environ["CLIENT_ID"]]
    runpy.run_module("seeder", run_name="__main__", alter_sys=True)'
out=$(tar -C "$seed" --exclude=__pycache__ -cf - seeder v1/{ledger,cast}.json v1/{calls,conversations}/{en,ru} v1/workday v1/tenant |
  docker exec -i "$api" timeout 240 /app/entrypoint.sh python -c "$main" 2>&1) ||
  {
    why=$(grep -E '^clockins: |^[A-Za-z_.]+(Error|Exception|Refused|Missing)[A-Za-z]*\b' <<<"$out" | tail -n 1) || why=${out##*$'\n'}
    fail "${why#clockins: }${why:+ }(the run in container $api failed)"
  }
grep '^CLOCKINS ' <<<"$out" || fail "the run in $api printed no CLOCKINS line"
