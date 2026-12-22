#!/usr/bin/env bash
# Operate only the existing Constellation bundle on the local lakehouse.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
case "${1-}" in
  drain|redrain|drained|install|poll|publish|resume|status|rollback) ;;
  *) echo "Usage: $0 {drain|redrain|drained|install|poll|publish|resume|status|rollback}" >&2; exit 2 ;;
esac
lake=$HOME/repo/lakehouse
bundle=$lake/dags/constellation
private=$(realpath -m "${CI_PRIVATE:?Set CI_PRIVATE to the private catalog directory}")
history=$private/airflow
current=$history/current
writer=$private/writer.env
ids=(constellation_{poll,publish,repair,maintenance,backfill,seed})
stop() { echo "$*" >&2; exit 1; }
[[ $history != "$lake/dags/"* ]] || stop "Use a private backup directory outside the DAG mount."
scheduler() {
  local options=()
  if [[ $1 == -i ]]; then options=(-i); shift; fi
  kubectl --kubeconfig "$lake/k8s/kubeconfig" --context kind-lakehouse -n airflow \
    exec "${options[@]}" deploy/airflow-scheduler -c scheduler -- "$@"
}
airflow() { scheduler airflow "$@"; }
worker() {
  local mode=worker input=/dev/null options=()
  if jq -e 'has("writer_connection")' "$bundle/catalog.json" >/dev/null; then
    options=(-i)
    input=$writer
    mode=preview
    if [[ $1 == provision ]]; then mode=provision; shift; fi
  fi
  scheduler "${options[@]}" sh -ec '
    cd /opt/airflow/dags/constellation
    test "${CONSTELLATION_INSIGHTS_ROOT:-$PWD}" = "$PWD"
    unset VIRTUAL_ENV
    export UV_PROJECT_ENVIRONMENT="$HOME/.cache/constellation/venv"
    export CONSTELLATION_INSIGHTS_STORAGE=polaris CONSTELLATION_INSIGHTS_WORKLOAD=writer
    export CONSTELLATION_INSIGHTS_CATALOG="$PWD/catalog.json"
    test -r "$CONSTELLATION_INSIGHTS_CATALOG"
    if test "$0" != worker; then
      exec python -B scripts/airflow_writer.py "$0" "$@"
    fi
    exec uv run --locked --no-dev constellation-insights "$@"
  ' "$mode" "$@" < "$input"
}
states() {
  airflow dags list -o json | jq -e --args '
    [ .[] | select(.dag_id as $id | $ARGS.positional | index($id)) |
      if .fileloc and (.fileloc | endswith("constellation/dags/constellation.py") | not)
      then error("Constellation DAG found outside the installed bundle") else . end |
      {key:.dag_id, value:(.is_paused | tostring | ascii_downcase | fromjson)} ]
    | from_entries | if all(.[]; type == "boolean") then . else error("Missing pause state") end
  ' "${ids[@]}"
}
pause_active() {
  local id
  for id in "${ids[@]}"; do
    if jq -e --arg id "$id" '.[$id] == false' <<<"$1" >/dev/null; then
      airflow dags pause "$id" -y
    fi
  done
}
run_arg=()
help=$(airflow dags list-runs --help)
if [[ $help == *--dag-id* || $help == *--dag_id* ]]; then run_arg=(-d); fi
runs() {
  airflow dags list-runs "${run_arg[@]}" "$1" -o json | jq -ec '
    if type == "array" then sort_by(.start_date // .logical_date) | reverse
    else error("Unexpected Airflow run list") end'
}
drained() {
  local paused id
  [[ -f $current/paused.json && -d $current/constellation ]] || stop "Run drain first."
  paused=$(states)
  jq -e --slurpfile before "$current/paused.json" \
    'length > 0 and (($before[0] | keys) - keys == []) and all(.[]; . == true)' <<<"$paused" >/dev/null ||
    stop "Run drain first. Existing Constellation DAGs must be paused."
  for id in $(jq -r 'keys[]' <<<"$paused"); do
    runs "$id" | jq -e 'all(.[]; .state == "success" or .state == "failed")' >/dev/null ||
      stop "$id still has an active or queued run. Check Airflow and retry after it finishes."
  done
}
check_mount() {
  local expected actual
  expected=$(cd "$bundle" && sha256sum "$@")
  actual=$(scheduler sh -ec 'cd /opt/airflow/dags/constellation; sha256sum "$@"' mount "$@")
  [[ $actual == "$expected" ]] || stop "The scheduler is not reading the expected Airflow bundle."
}
manifest() {
  local paths=(dags/constellation.py scripts/airflow_writer.py catalog.json "$private/verified.json")
  if [[ -e $writer ]]; then paths+=("$writer"); fi
  (cd "$bundle" && sha256sum "${paths[@]}")
}
require_install() {
  [[ -f $current/installed ]] || stop "Complete install first."
  manifest | cmp - "$current/installed"
  check_mount dags/constellation.py scripts/airflow_writer.py catalog.json
}
validate_run() {
  local name=$1 id=constellation_$1 run state deadline
  run="ci_${name}_$(date -u +%Y%m%dT%H%M%S)_$$"
  echo "$run" > "$current/$name.run"
  airflow dags unpause "$id" -y
  airflow dags trigger -r "$run" "$id"
  deadline=$((SECONDS + 7500))
  while (( SECONDS < deadline )); do
    state=$(runs "$id" | jq -r --arg run "$run" '.[] | select((.run_id // .dag_run_id) == $run) | .state')
    case "$state" in
      success) echo "$id $run succeeded"; return ;;
      failed) stop "$id $run failed. Inspect the task logs." ;;
    esac
    sleep 15
  done
  stop "Timed out waiting for $id $run."
}
healthy() {
  local id=constellation_$1
  [[ -s $current/$1.run ]] || stop "Run $1 first."
  runs "$id" | jq -e --arg run "$(<"$current/$1.run")" '
    any(.[]; (.run_id // .dag_run_id) == $run and .state == "success")
    and (map(select(.state == "failed" or .state == "success"))[0].state == "success")
  ' >/dev/null || stop "Check $id validation and the latest completed run before resuming."
}
case "$1" in
  drain)
    [[ -d $bundle && ! -L $bundle && $(head -1 "$bundle/.airflowignore") == \
      '# Generated by Constellation Insights scripts/install_dags.py' ]] || stop "Missing generated bundle."
    check_mount dags/constellation.py
    mkdir -p "$history"
    backup=$(mktemp -d "$history/$(date -u +%Y%m%dT%H%M%S)-XXXXXX")
    states > "$backup/paused.json"
    cp -a "$bundle" "$backup/"
    ln -sfn "$backup" "$current"
    echo "Backup saved in $backup"
    pause_active "$(<"$backup/paused.json")"
    drained
    ;;
  redrain)
    [[ -s $current/paused.json && -d $current/constellation ]] || stop "Missing the original DAG backup."
    pause_active "$(states)"
    drained
    ;;
  drained) drained ;;
  install)
    drained
    check_mount dags/constellation.py
    : > "$current/installed"
    args=(--catalog "$private/verified.json")
    if [[ -e $writer || -L $writer ]]; then args+=(--writer-env "$writer"); fi
    (umask 022; .venv/bin/python -B scripts/install_dags.py "$lake/dags" "${args[@]}")
    check_mount dags/constellation.py catalog.json constellation-insights.toml uv.lock \
      scripts/airflow_writer.py src/constellation_insights/{collection/pipeline,storage/lake,publishing/jobs}.py
    if [[ -e $writer ]]; then worker provision; fi
    airflow pools set constellation_writer 1 'Serialize Constellation Insights Icechunk writers'
    worker validate
    worker pipeline plan
    worker pipeline status
    worker pipeline gc --dry-run
    states | jq -e 'length == 6 and all(.[]; . == true)' >/dev/null || stop "Check discovery of all six DAGs."
    airflow dags list-import-errors -o json | jq -e \
      'all(.[]; (.filename // .filepath // "") | contains("constellation/") | not)' >/dev/null ||
      stop "Check Constellation DAG import errors."
    manifest > "$current/installed"
    ;;
  rollback)
    [[ -s $current/paused.json && -f $current/constellation/dags/constellation.py ]] ||
      stop "No previous generated bundle found."
    check_mount dags/constellation.py
    paused=$(states)
    pause_active "$paused"
    drained
    : > "$current/installed"
    (umask 022; .venv/bin/python -B scripts/install_dags.py "$lake/dags" --restore "$current/constellation")
    check_mount dags/constellation.py
    for id in "${ids[@]}"; do
      if [[ $id == constellation_maintenance && -f $bundle/src/dataviz/lake.py ]]; then
        echo "Legacy maintenance remains paused to protect the archive." >&2
      elif jq -e --arg id "$id" '.[$id] == false' "$current/paused.json" >/dev/null; then
        airflow dags unpause "$id" -y
      fi
    done
    ;;
  poll)
    require_install
    validate_run poll
    worker pipeline status
    ;;
  publish)
    require_install
    healthy poll
    worker publish --dry-run
    validate_run publish
    ;;
  resume)
    require_install
    states | jq -e '.constellation_poll == false and .constellation_publish == false' >/dev/null ||
      stop "Enable poll and publish first."
    healthy poll
    healthy publish
    airflow dags unpause constellation_repair -y
    airflow dags unpause constellation_maintenance -y
    states | jq -e '.constellation_repair == false and .constellation_maintenance == false' >/dev/null ||
      stop "Check repair and maintenance schedules."
    ;;
  status)
    paused=$(states)
    echo "$paused"
    for id in $(jq -r 'keys[]' <<<"$paused"); do
      runs "$id" | jq -c --arg id "$id" '{dag:$id, latest:(.[0] | {run_id,state,start_date,end_date})}'
    done
    ;;
esac
