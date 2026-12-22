# Sourced by deploy/stack after checking Docker and the Kind context.
wait_http() {
    local url="http://127.0.0.1:$1"
    for _ in {1..60}; do
        if curl -fs --max-time 4 "$url" >/dev/null; then
            echo "Ready  $url"
            return
        fi
        sleep 2
    done
    stop "Readiness timed out for $url"
}

start_node() {
    local node=lakehouse-control-plane state data
    state=$(docker inspect --type container --format '{{.State.Status}}' "$node") ||
        stop "Cannot find the installed Kind node. See docs/stack.md before rebuilding."
    data=$(docker inspect --type container --format '{{range .Mounts}}{{if eq .Destination "/lakehouse-data"}}{{.Source}}{{end}}{{end}}' "$node")
    [[ -n "$data" && -d "$data/rustfs/lakehouse" && -s "$data/postgres/18/docker/PG_VERSION" &&
       -s "$data/airflow/postgres/18/docker/PG_VERSION" ]] ||
        stop "Restore the lakehouse data mount before starting Kind."
    case "$state" in
        running) ;;
        exited|created) docker start "$node" ;;
        paused) docker unpause "$node" ;;
        *) stop "Check the Kind node state ($state) in Docker" ;;
    esac
    # The API socket can take a while to appear after the node starts.
    for _ in {1..60}; do
        if "${kube[@]}" --request-timeout=3s get node "$node" >/dev/null 2>&1; then
            "${kube[@]}" --request-timeout=190s wait --for=condition=Ready "node/$node" --timeout=180s
            return
        fi
        sleep 2
    done
    stop "Kind API unavailable. Inspect docker logs --tail 80 $node and the lakehouse kubeconfig."
}

ready_deployment() {
    local namespace=$1 name=$2 count
    count=$("${kube[@]}" -n "$namespace" get deployment "$name" -o jsonpath='{.spec.replicas}')
    if [[ "$count" == 0 ]]; then
        "${kube[@]}" -n "$namespace" scale "deployment/$name" --current-replicas=0 --replicas=1
    fi
    if ! "${kube[@]}" --request-timeout=310s -n "$namespace" rollout status "deployment/$name" --timeout=300s; then
        "${kube[@]}" -n "$namespace" get pods -o wide
        stop "Check kubectl --kubeconfig $lake/k8s/kubeconfig --context kind-lakehouse -n $namespace logs deployment/$name --tail=60"
    fi
}

start_dashboard() {
    local container
    if [[ -s "$CI_CATALOG" ]]; then
        echo "Using the verified Huron route"
    elif [[ "$1" == --existing-reader ]]; then
        for file in "$CI_CATALOG" "$CI_PRIVATE"/{applied,verified,decisions}.json "$lake/dags/constellation/catalog.json"; do
            [[ ! -e "$file" ]] || stop "An enrollment exists. Complete deploy/stack verify first."
        done
        [[ "$CI_READER_ENV" == "$lake/k8s/.env.reader" ]] || stop "Use the original reader file for this mode"
        dashboard+=(-f deploy/existing-reader.yaml)
        echo "Using the installed read-only Polaris account before Huron enrollment"
    else
        stop "Core services started. Finish Huron enrollment or use deploy/stack start --existing-reader for the initial dashboard."
    fi
    container=$("${dashboard[@]}" ps -aq dataviz)
    if [[ -n "$container" ]]; then
        # Restart the same reader identity. A change of route requires the rollout checks.
        if [[ -s "$CI_CATALOG" ]]; then
            local mounted
            mounted=$(docker inspect --type container --format '{{range .Mounts}}{{if eq .Destination "/etc/constellation/catalog.json"}}{{.Source}}{{end}}{{end}}' "$container")
            [[ "$mounted" == "$CI_CATALOG" ]] || stop "Run deploy/stack switch to activate the verified route"
        fi
        "${dashboard[@]}" start dataviz
    else
        if curl -fs --max-time 5 http://127.0.0.1:8766/api/snapshot >/dev/null; then
            [[ ! -s "$CI_CATALOG" ]] || stop "Port 8766 already has a dashboard. Use deploy/stack switch to verify the new reader."
            echo "A dashboard already serves port 8766. Keeping it running."
        else
            docker build -f deploy/Containerfile -t constellation-insights:develop .
            "${dashboard[@]}" up -d --no-deps --wait --wait-timeout 240 dataviz
        fi
    fi
    wait_http 8766/api/snapshot
    curl -fsS --max-time 30 http://127.0.0.1:8766/api/snapshot |
        jq -e 'select(.live == true) | {snapshot, published, end}'
    echo "Dataviz  http://127.0.0.1:8766/"
}

start_services() {
    start_node
    ready_deployment lakehouse rustfs
    wait_http 9100/health
    echo "RustFS  http://127.0.0.1:9101/rustfs/console/"
    ready_deployment lakehouse postgres
    ready_deployment lakehouse polaris
    wait_http 8182/q/health/ready
    ready_deployment airflow airflow-postgres
    ready_deployment airflow airflow-scheduler
    wait_http 8080/api/v2/monitor/health
    curl -fsS --max-time 10 http://127.0.0.1:8080/api/v2/monitor/health |
        jq '{metadatabase:.metadatabase.status,scheduler:.scheduler.status,dag_processor:.dag_processor.status}'
    echo "Airflow  http://127.0.0.1:8080/"
    if [[ -e "$lake/dags/constellation/src/dataviz/lake.py" ]]; then
        echo "Legacy DAG bundle detected. Check the older retention settings before allowing cleanup. See docs/stack.md." >&2
    fi
    docker volume inspect datalake-local-postgres --format '{{.Name}}' >/dev/null ||
        stop "Missing Datalake database volume. Restore the original volume first."
    # Retain the installed images. Do not run migrations or provisioning on restart.
    local services=(net postgres keycloak api web)
    if [[ -s "$CI_PRIVATE/applied.json" ]]; then
        reader
        services+=(polaris-metadata)
    fi
    "${release[@]}" start "${services[@]}" || stop "Could not restart the Huron containers. See docs/stack.md for recovery."
    wait_http 8081/realms/company/.well-known/openid-configuration
    wait_http 8083/readyz
    wait_http 13000/healthz
    local_site
    ready_deployment lakehouse datalake-proxy
    wait_http 3000/healthz
    echo "Huron  http://localhost:3000/"
    start_dashboard "$1"
    deploy/airflow.sh status
}
