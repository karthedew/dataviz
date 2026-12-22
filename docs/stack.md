# Local Dataviz and Huron rollout

Use [deploy/stack](../deploy/stack) from the Dataviz **develop** checkout. This procedure targets the existing `datalake-local` Compose site under `~/repo/huron/.local/datalake` and the `kind-lakehouse` cluster with the read-only DAG mount under `~/repo/lakehouse/dags`. Application images come from this checkout and `../huron`. The installed PostgreSQL, Keycloak, RustFS and Kubernetes volumes stay in place. No operation uses the default Kubernetes context.

The local reader uses the verified Huron namespace and scientific names. Huron serves searchable assets, relationships and native Polaris discovery. Icechunk opens the locations returned by Polaris with scoped credentials. The separate Huron authorization trial below changes who makes the storage access decision.

## Migrate this workstation to the datalake realm

Run this once with the current stack up and the existing Huron and Dataviz virtual environments installed. Use the host shell with Docker, Compose, Helm 3, kubectl, uv, curl, jq and flock. Close any manual writers to the Constellation repositories. The command pauses the six Constellation DAGs and checks their run states. Other jobs must leave those repositories alone during the copy.

```sh
cd ~/datalake/dataviz
./deploy/stack rollout
```

Sign in through the local Keycloak browser prompt as a Constellation Insights administrator. The CLI uses a separate session in the private catalog directory. Allow time for image builds, database restore checks, copying both archives and operating state, and an actual collection and publication. Huron and Polaris each have a short restart. Keep `.local/catalog` private and backed up. It contains the migration record, backups and issued credentials.

The command performs the following steps.

1. Check the running site and the 19 source registrations, build the two Huron images and Dataviz, and save the DAG bundle and pause states.
2. Back up site settings and rehearse logical restores of Huron, Keycloak and Polaris. Migrate Huron, replace the API and web containers, and compare their running image IDs with the builds. Check the database column added by migration 0013.
3. Add `datalake` to the existing Polaris deployment and the Lakehouse startup configuration. Preserve the realm order for existing applications. Use the dedicated catalog and bucket described in [the namespace map](catalog.md#workstation-namespace-map).
4. Copy objects using conditional writes. Compare contents, Icechunk branches, tags and snapshot history. Keep the old `Raw/lakehouse/demo` registrations and their data intact. A target conflict stops the migration.
5. Configure the Huron metadata principal and restricted application identities. Bind the local catalog and all namespaces, create group descriptions and relationships, then verify the native lists and details through Huron. Install the separate Airflow writer connection and verified reader route. No change to the shared Airflow profile is needed.
6. Run collection and publication, update the descriptions for newly populated groups, test the globe and six studies, and switch Dataviz. Enable live collection, publication, repair and 365-day maintenance. Seed and backfill stay manual. Retention preserves available history. It cannot recover expired data.

If interrupted, inspect the reported failure and rerun the same command. Phase markers in `.local/catalog/rollout` prevent copying over data after writers start. A pause or a failed migration can leave DAGs paused. Let active runs finish before retrying. Do not delete markers or rerun the source copy after new writes.

The original source is a recovery point at cutover. After new writes, compare source and destination changes before reverting. To restore the previous generated bundle during a coordinated rollback, run `CI_PRIVATE="$PWD/.local/catalog" deploy/airflow.sh rollback`. This leaves old short-retention maintenance paused. It does not undo Huron or Helm changes or synchronize writes back to the old warehouse.

After success, restart with `./deploy/stack start` and check with `./deploy/stack check`. Running `rollout` again checks the installed release. For a new version use the separate release steps below. Do not start the original Compose file alone against the upgraded database.

## Restart the installed services

From the host with Docker running, use these commands for this workstation's initial startup. The Kind node already has its warehouse and databases under `/data1/lakehouse-k8s`. Leave the existing data directories, Compose volume, and private environment files in place.

```sh
cd ~/datalake/dataviz
./deploy/stack start --existing-reader
```

The command starts or unpauses the existing Kind node, waits for Kubernetes, brings any stopped single-replica storage and scheduler deployments back to one replica, and checks the host ports. It starts the existing Huron Compose containers, including Keycloak. On first use it builds the Dataviz image from this checkout and serves it on loopback. Subsequent runs restart the installed dashboard. The final output includes the publication time, snapshot and Constellation DAG states.

Before Huron enrollment, `--existing-reader` selects the site's dedicated Polaris reader. Dataviz reads actual Icechunk publications. The verified Huron route takes precedence once installed. Use `./deploy/stack start` after enrollment. A partially configured Huron deployment requires completing verification. Service startup preserves the current DAG files and pause states and never runs migrations, backfills, or bootstrap jobs.

| Service | Open or check |
| --- | --- |
| RustFS | [Console](http://127.0.0.1:9101/rustfs/console/) and [S3 health](http://127.0.0.1:9100/health) |
| Polaris | [Readiness](http://127.0.0.1:8182/q/health/ready) |
| Airflow | [DAGs](http://127.0.0.1:8080/) and [component health](http://127.0.0.1:8080/api/v2/monitor/health) |
| Keycloak | [Company issuer](http://127.0.0.1:8081/realms/company/.well-known/openid-configuration) |
| Huron | [Web](http://localhost:3000/) and [API readiness](http://127.0.0.1:8083/readyz) |
| Dataviz | [Dashboard](http://127.0.0.1:8766/) and [publication](http://127.0.0.1:8766/api/snapshot) |

**Retention warning.** The earlier `src/dataviz` Airflow bundle expires daily tags after 14 days and publication tags and collection attempts after 90 days. Keep legacy maintenance paused while upgrading. Follow the rollout below for 365-day retention. Inspect poll and publish status in Airflow if the dashboard reports a delay. A started scheduler does not unpause a paused DAG. Check `./deploy/stack status` separately if the dashboard cannot start.

### If RustFS stays down

```sh
docker ps -a --filter name=lakehouse-control-plane
lakehouse_kubectl() {
  kubectl --kubeconfig "$HOME/repo/lakehouse/k8s/kubeconfig" --context kind-lakehouse "$@"
}
lakehouse_kubectl -n lakehouse get deployment rustfs
lakehouse_kubectl -n lakehouse get pods -l app=rustfs -o wide
lakehouse_kubectl -n lakehouse describe pods -l app=rustfs
lakehouse_kubectl -n lakehouse logs deployment/rustfs --tail=60
curl -fsS -o /dev/null -w 'RustFS HTTP %{http_code}\n' http://127.0.0.1:9100/health
```

Check that the original disk is mounted and has free space. A healthy S3 endpoint can return HTTP 200 with an empty body. RustFS runs as a pod inside Kind and the console uses port 9101. Running a separate Lakehouse Compose stack would conflict with the Kind services.

If Docker can list containers and the Kind node is genuinely missing, stop and check the original storage and configuration backups. A socket error does not establish that the node is missing. Only for a lost node, the Lakehouse recovery command is `(cd ~/repo/lakehouse && ./k8s/up.sh)`. It recreates infrastructure, reapplies credentials and reinstalls the Explorer web route. Review the existing `.env`, `k8s/.env.reader`, `k8s/.env.airflow` and the database and RustFS directories first. Do not run `down.sh` or initialize a new warehouse.

If the initialized Huron containers were removed, verify the `datalake-local-postgres` volume, the private site files, and the Docker `kind` network first. For the original installation only, recreate its containers with `docker compose -p datalake-local -f "$HOME/repo/huron/.local/datalake/compose.yaml" up -d --wait`. Use the compatible release overlays for a migrated installation.

After a Kind rebuild, check that the Huron address `172.22.0.250` belongs to the Docker `kind` subnet. Once Huron responds on its direct port, restore its web proxy using the function above and the site's original manifest.

```sh
site="$HOME/repo/huron/.local/datalake"
curl -fsS http://127.0.0.1:13000/healthz &&
  kind load docker-image nginx:1.31.8 --name lakehouse &&
  lakehouse_kubectl apply -f "$site/web-proxy.yaml" &&
  lakehouse_kubectl -n lakehouse rollout status deployment/datalake-proxy --timeout=180s &&
  bash "$site/use-datalake.sh"
```

## Check the site and build

Use a shell with the local Docker socket, Docker Compose v2, BuildKit, kubectl, uv, jq, curl and access to the existing Kind cluster. Keep `.local/catalog` private. Generated reports, backups and workload configuration belong outside Git.

```sh
uv sync --locked
umask 077
mkdir -p .local/catalog
deploy/stack preflight
deploy/stack build
deploy/stack inventory
```

Compare the services, instance, volumes and selector with the [site inventory](../../huron/docs/deployment/local-polaris.md). Inventory captures the current publication and source revisions in `.local/catalog/inventory.json` using the host reader. Check that the intended warehouse has 16 source repositories and one atlas. Review the metadata principal, native identities and `target.json` in the [catalog guide](catalog.md). Use the API's dedicated metadata secret alone in `.local/catalog/metadata.env`. Prepare the Huron CLI login and the metadata grants before pausing writers.

## Upgrade and bind

```sh
deploy/stack drain
deploy/stack upgrade
deploy/stack inventory
deploy/stack preview
```

Drain saves the generated DAG bundle and prior pause states privately, then pauses only the six Constellation DAGs. An active run stops the rollout. Check Airflow, let it finish and retry `upgrade`, which checks again. Coordinate any other writers and preserve the data owner's storage checkpoint separately. The upgrade saves site configuration and image IDs, rehearses the logical restores, stops the old application, applies the adjacent Huron migrations through `0013_provision_group_deadline`, and replaces only API and web. Provisioning stays off.

Inspect `preview.json` and `grants.json` in `.local/catalog`. Apply the reviewed, missing metadata grants through Polaris management as described in the catalog guide. The default local forward binds port 8181 only inside the API's network namespace and uses the Kind node's private HTTP NodePort. Use this on the local development network only. No port is added to the host.

```sh
deploy/stack apply
deploy/stack metadata
deploy/stack verify
```

Apply rechecks the preview, then adds the missing descriptions and relationships. Keep the resulting binding in the target file for future comparisons. Metadata reloads the Huron reader configuration. Verification checks every approved native registration through Huron and writes a reduced route for the server and jobs. Re-run discovery and review when new groups or model versions appear. A new weekly snapshot alone does not require rebinding.

## Start and check the live jobs

```sh
deploy/stack install
deploy/stack poll
deploy/stack publish
deploy/stack switch
deploy/stack resume
deploy/stack check
```

Inspect the 365-day maintenance preview from `install` and the per-source status from `poll`. A successful poll can include sources in backoff. The scheduler runs a dry publication before enabling the hourly DAG. Each manual validation waits for its own run. The switch first starts an unpublished, disposable reader and renders the globe and all six notebooks on the same recent revision. It then stops matching local previews from the two Dataviz checkouts and Dataviz Compose containers, and brings up one server. Review the preview list from preflight if other launchers or checkouts are in use.

Open [Dataviz](http://127.0.0.1:8766/), [Huron](http://localhost:3000/orgs/constellation-insights) and [Airflow](http://localhost:8080/). Compare the [snapshot](http://127.0.0.1:8766/api/snapshot) with the published revision and UTC cutoff. `check` compares it with the served notebook links and prints DAG status. Reload if a publication changed during the check. Verify a science page and a satellite in the browser. Check that a Huron reader can search for a measurement, follow a derived model to its inputs and see the event tags.

Resume enables repair and maintenance after poll and publication have succeeded. Poll runs every five minutes, publication at eight minutes past the hour, repair every six hours and maintenance at 04:43 UTC. Seed and backfill remain manual. Retention keeps a rolling 365 days of collected rows and daily history. It cannot create missing observations or recover expired snapshots. For dated sources, see [bounded backfill](airflow.md#repair-and-backfill). The Overview can read up to 30 days per selection. A rolling preset follows new publications. Explicit UTC ranges stay fixed.

## Huron authorization trial

The installed Kind clients use internal Polaris credentials and HTTP service URLs. Do not switch them to group authorization before testing revocation, renewal and isolation with a separate provider. The [companion trial](../../huron/deploy/polaris/decisions.md#run-the-adapter-trial) runs real Keycloak, Huron, Polaris and RustFS with disposable registrations. Use the adjacent Polaris fork at `0111822d0` or a compatible build. Never reuse the live database or bucket for the trial.

* Use the [catalog evidence procedure](catalog.md#render-private-data-access-approvals) on the trial deployment. Generate `decisions.json` with the current binding fingerprint, 19 independent registration IDs and exact exclusive prefixes. Check that the reader cannot obtain a write lease or access operational repositories. Huron group grants apply to the namespace. Separate operational data at the provider before enabling a broader reader population.
* [decisions.yaml](../deploy/decisions.yaml) overlays a Compose site with a private listener on `CI_DECISION_IP` port 8085. Set `CI_HURON_REV` to the built tag and `CI_PRIVATE` to the absolute trial configuration directory. Provide a stripped `decision.yaml` preserving the instance and company policy, `decisions.json`, TLS certificate and key readable by container UID 10001, and a protected `decision.env` with `HURON_DATABASE_URL` for a read-only role and `HURON_DECISION_SECRET`. Restrict ingress to Polaris. This service has no published port.
* [polaris-trial.yaml](../deploy/polaris-trial.yaml) configures mixed authentication, the Huron authorizer and uncached leases of at most 12 seconds. Replace the two sample issuer URLs, supply the trial image, trust the trial certificates and provide the `huron-decisions` Secret with `url` ending in `/private/v1/decisions` and matching `secret`. Render with `helm template ci-trial ../polaris/helm/polaris -f deploy/polaris-trial.yaml`. Supply the trial's isolated storage and metastore settings separately.
* Use separate Keycloak service clients for the dashboard and writer, mapped to Reader and Contributor groups. Include the verified group claim and tool audience in access tokens. Set `CONSTELLATION_INSIGHTS_AUTH=huron`, `HURON_TOKEN_URL`, `HURON_CLIENT_ID`, `HURON_CLIENT_SECRET`, `POLARIS_URL` and `S3_ENDPOINT` in each workload's secret environment. Use TLS outside loopback. Supply the reader file via `CI_READER_ENV` and the writer via the scheduler's secret provider. Keep the verified route mounted. The client obtains fresh evidence when renewing and fails closed on a denial or invalid lease.

## Recovery

Keep the old images until verification succeeds. A failed gate returns nonzero. Use `deploy/stack status` and the service logs to diagnose it. An interrupted catalog application is additive. Preview it again before retrying. If the application upgrade fails, restore compatible API and web images using the saved site configuration. Check migration compatibility before restart. The migration's downgrade protects pending requests. Never drop the site volume.

Before restoring a prior DAG bundle, pause and drain the six jobs. Preserve the original backup path before another drain changes the `current` symlink under `.local/catalog/airflow`. Restore its generated `constellation/` and prior pause states. Keep maintenance paused on versions with shorter retention. If the new dashboard fails, stop the new service and restart the previously recorded reader image or preview. The deployment never force-kills an unresponsive process.
