#!/usr/bin/env bash
# Proves Vivier on this machine: runs the demo project on the real local Supabase and on Vivier, compares their
# answers, attacks one-time actions, and measures both. The table ends up in results.md, beside this script.
#
# Linux or WSL2, x86-64, as a normal user, with node, npm and python3. About 500 MB of downloads. Everything goes to
# ~/.cache/vivier-demo, except Supabase's own cache in ~/.supabase. VIVIER may name a program built elsewhere.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
work=$HOME/.cache/vivier-demo
trap 'echo "Stopped at line $LINENO: $BASH_COMMAND" >&2; tail -n 15 "$work/supabase.log" >&2 2>/dev/null || true' ERR

stop() { echo "$1" >&2; exit 1; }
[ "$(id -u)" != 0 ] || stop "Postgres refuses root: run this as a normal user."
for tool in node npm python3 setsid; do command -v $tool >/dev/null || stop "Missing: $tool"; done
case "$(command -v node)" in /mnt/*) stop "This node is the one of Windows: install node inside WSL." ;; esac
[ ! -e "$work" ] || stop "$work already exists: delete it to start again."
mkdir -p "$work"/{js,projects,reserve,bench}

vivier=${VIVIER:-$work/vivier}
if [ -z "${VIVIER:-}" ]; then
  command -v blood >/dev/null || stop "Missing: blood (https://github.com/anomalyco/blood). Or set VIVIER to a program already built."
  (cd "$repo" && blood build -o "$vivier")
fi

export SUPABASE_TELEMETRY_DISABLED=1 SUPABASE_EXPERIMENTAL_STACK_ENABLED=1
echo "1/6 Installing the Supabase CLI and supabase-js"
(cd "$work/js" && npm init -y >/dev/null && npm i --no-fund --no-audit supabase@3.8.0 @supabase/supabase-js@2 >/dev/null)
supabase=$(ls "$work"/js/node_modules/@supabase/cli-linux-*/bin/supabase)
cp -r "$here/supabase" "$work/project-config" && mkdir "$work/project" && mv "$work/project-config" "$work/project/supabase"

# The CLI answers people in text and agents in JSON, so ask for JSON.
start() { (cd "$work/project" && "$supabase" start --runtime native --preparation on-demand --output-format json </dev/null >"$work/status.json" 2>"$work/supabase.log"); }
field() { grep -oE "\"$1\": *\"[^\"]*" "$work/status.json" | grep -oE '[^"]*$'; }
finish() {
  (cd "$work/project" && "$supabase" stop >/dev/null 2>&1) || true
  for dir in "$work"/projects/[0-9]*; do
    [ -f "$dir/api.pid" ] && kill "$(cat "$dir/api.pid")" 2>/dev/null || true
    [ -f "$dir/data/postmaster.pid" ] && kill -QUIT "$(head -1 "$dir/data/postmaster.pid")" 2>/dev/null || true
  done
  [ -f "$work/template/mail" ] && pkill -u "$(id -u)" -f -- "--smtp 127.0.0.1:$(head -1 "$work/template/mail")" || true
}
trap finish EXIT

echo "2/6 Starting the demo on the real Supabase, and making the template"
# The CLI remembers projects by their path: without this, it would resume the one of an earlier run.
(cd "$work/project" && "$supabase" stack destroy --yes </dev/null >/dev/null 2>&1) || true
start
python3 "$repo/tools/make_template.py" "$supabase" "$work/project" "$work/template"

echo "3/6 Comparing answers"
start
mail=$(field MAILPIT_URL)
python3 "$repo/tests/compare.py" record "$(field API_URL)" "$mail" "$work/real.json"
(cd "$work/project" && "$supabase" stop >/dev/null 2>&1)
"$vivier" once "$work/template" "$work/projects" 14000 >/dev/null
api=http://127.0.0.1:14001
python3 "$repo/tests/compare.py" record $api "$mail" "$work/vivier.json"
python3 "$repo/tests/compare.py" diff "$work/real.json" "$work/vivier.json"

echo "4/6 Using the official client"
cp "$repo/tests/client.mjs" "$work/js/"
(cd "$work/js" && API_URL=$api PUBLISHABLE_KEY=sb_publishable_ACJWlzQHlZjBrEguHvfOxg_3BJgxAaH SECRET_KEY=sb_secret_N7UND0UgjKTVK-Uodkm0Hg_xSvEMPvz node client.mjs)

echo "5/6 Doing one-time actions many times at once, and restarting the reserve"
python3 "$repo/tests/collide.py" $api "$mail" "$work/projects/14000"
python3 "$repo/tests/reserve.py" "$vivier" "$work/template" "$work/reserve"
finish

echo "6/6 Measuring, for about two minutes"
{ echo "$(uname -sr), $(nproc) cores"; echo; python3 "$repo/bench/bench.py" "$supabase" "$work/project" "$vivier" "$work/template" "$work/bench"; } | tee "$here/results.md"
