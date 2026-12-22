# Sourced by deploy/stack. Never repeat the source copy after enabling writers.
source deploy/realm.sh

huron_cli() {
    PYTHONPATH="$huron/src" "$huron_python" -B -c 'from huron.applications.cli.main import main; main()' "$@"
}

has_admin_role() {
    local owner
    owner=$(huron_cli -o json describe org constellation-insights | jq -er '.id') || return 1
    huron_cli -o json whoami | jq -e --arg owner "$owner" '
        any(.roles[]; .role == "platform_admin" or (.role == "org_admin" and .scope_id == $owner))
    ' >/dev/null
}

operator_login() {
    if ! has_admin_role 2>/dev/null; then
        echo "Sign in to the local Huron site with the Constellation Insights administrator account."
        huron_cli login --browser
        has_admin_role || stop "Sign in with a Huron administrator for Constellation Insights."
    fi
}

confirm_images() {
    local service container expected actual
    for service in api web; do
        container=$("${base[@]}" ps -q "$service")
        expected=$(docker image inspect --format '{{.Id}}' "datalake-local-$service:$CI_HURON_REV")
        actual=$(docker inspect --type container --format '{{.Image}}' "$container")
        [[ -n "$expected" && "$actual" == "$expected" ]] || stop "Huron $service does not match the built image."
        echo "Huron $service verified at $CI_HURON_REV ($actual)"
    done
    "${base[@]}" exec -T postgres psql -X -U postgres -d huron -Atqc \
        "SELECT count(*) FROM information_schema.columns WHERE table_schema='huron' AND table_name='provision_requests' AND column_name='group_deadline'" |
        grep -qx 1 || stop "Check Huron migration 0013."
}

# The phase is committed only after its own verification succeeds. flock
# excludes a second operator using this checkout while a phase is running.
phase() {
    local name=$1
    shift
    if [[ -f "$progress/$name" ]]; then return; fi
    echo "Running $name"
    "$@"
    touch "$progress/$name"
}

catalog_site() {
    uv run --locked --with 'boto3>=1.37,<2' python -m scripts.catalog.site "$@"
}

prepare_rollout() {
    deploy/stack preflight
    if grep -Eq '^polaris_readers:|^HURON_POLARIS_READERS=' "$site/huron.yaml" "$site/private/api.env"; then
        stop "Review existing reader profiles before installing the dedicated reader."
    fi
    for file in target.json applied.json verified.json catalog.json ownership.json writer.env reader.env metadata.env; do
        [[ ! -e "$CI_PRIVATE/$file" ]] || stop "Review the existing enrollment before starting a new migration."
    done
    capture "$CI_PRIVATE/installation.json" curl -fsS --max-time 15 http://127.0.0.1:8083/healthz
    "$huron_python" -B - "$site/huron.yaml" "$CI_PRIVATE/installation.json" <<'PY'
import json, sys, yaml
from pathlib import Path
if yaml.safe_load(Path(sys.argv[1]).read_text())["instance_id"] != json.loads(Path(sys.argv[2]).read_text())["instance_id"]:
    raise SystemExit("Unexpected Huron instance")
PY
    operator_login
    catalog_site inspect
    deploy/stack build
}

pause_writers() {
    if [[ ! -e "$progress/drain-started" ]]; then
        [[ ! -e "$CI_PRIVATE/airflow/current" ]] || stop "Review the existing Airflow backup before starting a migration."
        touch "$progress/drain-started"
    fi
    if [[ ! -f "$CI_PRIVATE/airflow/current/paused.json" ]]; then
        deploy/airflow.sh drain
    else
        deploy/airflow.sh redrain
    fi
}

copy_history() {
    deploy/airflow.sh drained
    catalog_site migrate --writers-paused
    deploy/airflow.sh drained
    deploy/stack inventory
    jq -e '.realm=="datalake" and .native_catalog=="earth-observations" and
      (.repositories|length)==17 and (.repository_namespaces|length)==19 and .publication.live==true' \
      "$CI_PRIVATE/inventory.json" >/dev/null
}

link_huron() {
    operator_login
    deploy/stack preview
    deploy/stack apply
    jq -e --slurpfile report "$CI_PRIVATE/applied.json" \
        '. + ($report[0] | {binding,bindings}) | select(.binding and (.bindings|length)==32)' \
        "$CI_PRIVATE/target.json" > "$CI_PRIVATE/target.next"
    mv "$CI_PRIVATE/target.next" "$CI_PRIVATE/target.json"
    deploy/stack metadata
    confirm_images
    deploy/stack verify
}

refresh_descriptions() {
    # Newly populated feeds and published model groups can appear on the
    # first run. Keep the deployed route and Airflow manifest unchanged.
    operator_login
    deploy/stack inventory
    deploy/stack preview
    deploy/stack apply
}

rollout() {
    local progress="$CI_PRIVATE/rollout" version
    [[ "$(git -C "$huron" branch --show-current)" == develop ]] || stop "Select Huron develop."
    for program in docker kubectl helm uv jq flock curl; do
        command -v "$program" >/dev/null || stop "Missing $program"
    done
    [[ -x "$huron_python" && -x "$python" ]] || stop "Check the Huron and Dataviz virtual environments."
    [[ -O "$CI_PRIVATE" && ! -L "$CI_PRIVATE" ]] || stop "Expected a private catalog directory."
    chmod 700 "$CI_PRIVATE"
    mkdir -p "$progress"
    exec 9>"$progress/lock"
    flock -n 9 || stop "Another rollout is active."
    version=$(git -C "$huron" rev-parse HEAD)
    if [[ -f "$progress/version" ]]; then
        [[ "$(<"$progress/version")" == "$version" ]] || stop "Restore the original Huron revision for this rollout."
    else
        echo "$version" > "$progress/version"
    fi
    export HURON_API_URL=http://127.0.0.1:8083 HURON_ISSUER=http://127.0.0.1:8081/realms/company HURON_CLIENT_ID=huron-cli
    # Keep the datalake login separate from any other configured Huron instance.
    export XDG_STATE_HOME="$CI_PRIVATE/cli-state"
    trap 'echo "Rollout interrupted. Resolve the reported issue and rerun ./deploy/stack rollout. Check Airflow pause states before resuming manually." >&2' ERR
    phase prepared prepare_rollout
    phase drained pause_writers
    phase upgraded deploy/stack upgrade
    confirm_images
    phase realm ensure_realm
    phase copied copy_history
    phase linked link_huron
    phase installed deploy/stack install
    phase collected deploy/stack poll
    phase published deploy/stack publish
    phase described refresh_descriptions
    phase switched deploy/stack switch
    phase scheduled deploy/stack resume
    operator_login
    capture "$CI_PRIVATE/rechecked.json" settings --verify
    jq -e --slurpfile installed "$CI_PRIVATE/verified.json" \
        '.verified and .changes == [] and (.route | del(.empty_repositories)) == ($installed[0].route | del(.empty_repositories)) and
         .bindings == $installed[0].bindings and .binding_fingerprints == $installed[0].binding_fingerprints' \
        "$CI_PRIVATE/rechecked.json" >/dev/null || stop "Huron differs from the verified installation."
    deploy/stack check
    echo "Huron http://localhost:3000/catalogs/earth-observations/namespaces/noaa.goes-r/assets?view=icechunk"
    echo "GOES-19 http://localhost:3000/catalogs/earth-observations/namespaces/noaa.goes-r.goes-19/assets?view=local"
    echo "Dataviz http://localhost:8766/"
}
