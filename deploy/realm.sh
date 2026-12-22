# Sourced by deploy/rollout.sh. Scope Helm to the same local cluster as kubectl.
ensure_realm() (
    set -euo pipefail
    umask 077
    local chart="$HOME/repo/polaris/helm/polaris" envfile="$lake/.env"
    local template="$lake/k8s/bootstrap-job.yaml"
    local helm_site=(helm --kubeconfig "$lake/k8s/kubeconfig" --kube-context kind-lakehouse -n lakehouse)
    local version revision before after current wanted saved backup candidate="" upgraded=false
    local admin manifest job

    version=$(awk '$1=="version:" {print $2}' "$chart/Chart.yaml")
    [[ -n $version ]] || stop "Missing the installed Polaris chart."
    release_revision() {
        "${helm_site[@]}" list --deployed --filter '^polaris$' -o json |
            jq -er --arg chart "polaris-$version" '
                select(length==1) | .[0] | select(.name=="polaris" and .chart==$chart)
                | .revision | tonumber | select(. > 0)'
    }
    active_realms() {
        "${helm_site[@]}" get values polaris --all -o json |
            jq -ec 'select(.realmContext.type=="default") | .realmContext.realms
                | select(type=="array" and index("Nebula")!=null and index("Raw")!=null
                    and all(.[]; test("^[a-zA-Z0-9_-]+$")) and length==(unique|length))'
    }
    revision=$(release_revision) || stop "Match the local chart to the active Polaris release before updating."
    before=$(active_realms) || stop "Unexpected Polaris realms. Check the installed release."
    after=$(jq -c 'if index("datalake")==null then . + ["datalake"] else . end' <<<"$before")
    current=$(jq -r 'join(",")' <<<"$before")
    wanted=$(jq -r 'join(",")' <<<"$after")

    # Never source the site's dotenv or emit its other fields.
    [[ -f $envfile && ! -L $envfile && -O $envfile ]] || stop "Check the original Lakehouse environment."
    saved=$(sed -n 's/^LAKEHOUSE_REALMS=//p' "$envfile")
    [[ $saved == "$current" || $saved == "$wanted" ||
        $saved,datalake == "$current" ]] || stop "Lakehouse realm order differs from the active Helm release."
    if [[ $before == "$after" && $saved == "$wanted" ]]; then
        probe 8182/q/health/ready
        return
    fi

    mkdir -p "$CI_PRIVATE"
    backup=$(mktemp -d "$CI_PRIVATE/realm.XXXXXXXX")
    echo "Polaris release $revision. Private backup in $backup"
    printf '%s\n' "$revision" > "$backup/revision"
    printf '%s\n' "$before" > "$backup/realms.json"
    cp "$envfile" "$backup/lakehouse.env"
    finish() {
        local code=$?
        trap - EXIT
        if [[ -n $candidate ]]; then rm -f -- "$candidate"; fi
        if [[ $upgraded == true && $code != 0 ]]; then
            # Restoring routing does not delete a realm or its contents.
            if [[ $(release_revision) == "$((revision+1))" ]]; then
                echo "Restoring Polaris release $revision" >&2
                "${helm_site[@]}" rollback polaris "$revision" --wait --timeout 300s ||
                    echo "Check Helm rollback for release $revision" >&2
            else
                echo "Release changed. Review Helm history before restoring revision $revision." >&2
            fi
        fi
        exit "$code"
    }
    trap finish EXIT
    if [[ $saved != "$wanted" ]]; then
        candidate=$(mktemp "$lake/.env.realms.XXXXXXXX")
        sed "s/^LAKEHOUSE_REALMS=.*/LAKEHOUSE_REALMS=$wanted/" "$backup/lakehouse.env" > "$candidate"
    fi

    if [[ $before != "$after" ]]; then
        # Use the installed admin build with the original Secret references.
        # A fresh generated name leaves every previous bootstrap Job untouched.
        admin=$("${kube[@]}" -n lakehouse get job polaris-bootstrap \
            -o 'jsonpath={.spec.template.spec.containers[?(@.name=="bootstrap")].image}')
        [[ $admin == lakehouse/polaris-admin-tool:generic-table ]] ||
            stop "Check the installed Polaris bootstrap image."
        manifest=$(awk -v image="$admin" '
            /--realm=|--credential=|--purge/ { exit 1 }
            /^  name: polaris-bootstrap$/ { print "  generateName: polaris-bootstrap-datalake-"; named++; next }
            /^spec:$/ { print; print "  ttlSecondsAfterFinished: 1800"; next }
            /^BOOTSTRAP_ARGS$/ {
                print "            - --realm=datalake"
                print "            - --credential=datalake,$(ROOT_CLIENT_ID),$(ROOT_CLIENT_SECRET)"
                args++; next
            }
            { gsub("ADMIN_IMAGE", image); print }
            END { if (named!=1 || args!=1) exit 1 }
        ' "$template") || stop "Review the Lakehouse bootstrap template."
        job=$("${kube[@]}" -n lakehouse create -f - -o name <<<"$manifest") ||
            stop "Could not create the datalake bootstrap job."
        "${kube[@]}" --request-timeout=200s -n lakehouse wait --for=condition=complete "$job" --timeout=180s ||
            stop "Datalake bootstrap did not complete."
        [[ $(release_revision) == "$revision" ]] || stop "Polaris changed during bootstrap."
        "${helm_site[@]}" upgrade polaris "$chart" --reuse-values \
            --set-json "realmContext.realms=$after" --atomic --wait --timeout 300s --hide-notes ||
            stop "Polaris Helm upgrade failed. Check the atomic rollback."
        upgraded=true
    fi
    "${kube[@]}" --request-timeout=310s -n lakehouse rollout status deployment/polaris --timeout=300s ||
        stop "Polaris rollout did not complete."
    [[ $(active_realms) == "$after" ]] || stop "The active Polaris realm list could not be verified."
    probe 8182/q/health/ready || stop "Polaris is not ready."
    if [[ -n $candidate ]]; then
        cmp -s "$backup/lakehouse.env" "$envfile" || stop "Lakehouse environment changed during rollout."
        mv -- "$candidate" "$envfile"
        candidate=""
    fi
    echo "Ready Polaris realms: $wanted"
)
