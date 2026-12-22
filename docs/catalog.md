# Discover Constellation Insights in Huron

## Workstation namespace map

Use [the workstation rollout](stack.md#migrate-this-workstation-to-the-datalake-realm) for the migration. Huron organization `constellation-insights` owns catalog `earth-observations`. Its explicit binding points to the Polaris realm `datalake` and catalog `earth-observations`. The catalog's allowed RustFS location is `s3://constellation-insights/earth-observations/`. A namespace component is one level in both catalogs. The application resolves the complete native path per repository from its verified route.

| Huron namespace | Available data |
| --- | --- |
| [noaa.goes-r](http://localhost:3000/catalogs/earth-observations/namespaces/noaa.goes-r/assets?view=icechunk) | Shared GOES lightning, telemetry and space weather repositories |
| [noaa.goes-r.goes-19](http://localhost:3000/catalogs/earth-observations/namespaces/noaa.goes-r.goes-19/assets?view=local) | GOES-19 selections with links to the shared groups |
| `noaa.jpss.noaa-20`, `nasa.eos.aqua`, `usgs.landsat.landsat-9` | Examples from the enabled spacecraft registry |
| `iem.metar`, `earthscope.iu`, `usgs.earthquakes`, `usgs.volcanoes` | Ground networks and event sources |
| [products](http://localhost:3000/catalogs/earth-observations/namespaces/products/assets?view=icechunk) | Shared atlas with published measurements, events and models |
| `operations` | Airflow state and run history. Neither repository is listed by the science reader. |

Open **Assets → Descriptions** under a satellite for group names, category, filter and a relationship to the shared group. Open **Assets → Icechunk** at the owning namespace to see registrations. A feed that covers multiple satellites has one stored history. A satellite filter can match zero rows for a particular time window. Categories are searchable metadata on groups, including groups in one shared publication.

[The layout](../scripts/catalog/layout.py) derives spacecraft names and NORAD IDs from enabled constellation files. The current 32 nodes fill the Huron reader profile limit. Review that limit and the associated grants before adding nodes. Preview the descriptors offline with `.venv/bin/python -m scripts.catalog.inventory --offline --organization`. The optional single-namespace Huron data authorization trial below is separate from the installed workload identities.

## Standalone single-namespace enrollment

The catalog describes Zarr groups inside existing Polaris Icechunk registrations. The default local address is `constellation-insights.observations` in the `constellation-insights` organization. One binding points to the single native namespace. A group is identified by the pair `reference` (exact repository name) and `metadata.group` (path within it).

| Search category | Examples |
| --- | --- |
| `measurements` | METAR reports, GLM flashes, fire detections and solar wind |
| `events` | Earthquakes, thunderstorms, solar flares and volcano notices with the study's selection tag |
| `models` | Forecasts, orbit estimates and published `derived/<id>/<version>` products |
| `context` | Stations, region catalogs and source health datasets |

The inventory adds study names from `phenomenologies/*.toml` to searchable keywords. A `derived_from` edge points from a versioned product to an input group after checking the input digest against the publication. A `related` edge records a possible source of a weekly reduction, including imports that fill gaps. Look in the publication's `source_snapshots` for exact source revisions. The inventory reads those pins when available and uses the source's current `main` for other archives. New snapshots do not require duplicate descriptions. Optional groups without data are omitted. Older descriptions can remain discoverable after a group leaves the current week.

## Check locally

Run from the dataviz root. Use the dataviz environment for Icechunk and the adjacent Huron environment for the API client and decision validator. Set `HURON_PYTHON` to the corresponding interpreter if it lives elsewhere. These checks run without a deployment, credentials or network access once both development environments are installed.

```sh
umask 077
out=.local/catalog
mkdir -p "$out"
HURON_PYTHON=${HURON_PYTHON:-../huron/.venv/bin/python}
.venv/bin/python -m scripts.catalog.inventory --offline > "$out/declarations.json"
.venv/bin/python -m pytest -q tests/test_catalog_operator.py
PYTHONPATH=../huron/src:../huron "$HURON_PYTHON" -m pytest -q --import-mode=importlib scripts/catalog/check_huron.py
```

The API test uses Huron's in-memory service, mocked native discovery and simulated storage pins. The offline preview includes all declared groups. It cannot be submitted for application.

## Inventory a live publication

Follow the [Airflow collection and publication instructions](airflow.md) first. Use a data reader authorized for the selected deployment. Check the endpoint routes from the reader's network. The example uses the host's loopback ports.

```sh
export LAKEHOUSE_ROOT="${LAKEHOUSE_ROOT:-$HOME/repo/lakehouse}"
POLARIS_URL=http://127.0.0.1:8181 S3_ENDPOINT=http://127.0.0.1:9100 \
  CONSTELLATION_INSIGHTS_STORAGE=polaris \
  uv run --locked --env-file "$LAKEHOUSE_ROOT/k8s/.env.reader" \
  python -m scripts.catalog.inventory > "$out/inventory.json"
jq '{realm,native_catalog,native_namespace,publication,repositories,empty_repositories}' "$out/inventory.json"
```

Check the publication time, cutoff and pins against the DAG run. The 17 scientific registrations are the atlas and one repository per declared source. A registered, initialized source can appear under `empty_repositories` even before its first row. Missing registrations, unavailable snapshots and failed reads require investigation before continuing. The operator scripts never initialize storage. The Airflow writer also uses `constellation_runs` and `constellation_state`. Both stay out of Huron discovery and the metadata grants.

## Review the target and metadata principal

Use an existing Huron organization with the intended role grants. Enable `polaris_enabled` and disable `polaris_provisioning_enabled`. Confirm an HTTPS origin or a loopback forward to Polaris **inside the Huron API network**. Inventory the Polaris realm and namespace independently, including any non-Constellation siblings. Keep approvals and generated files private.

Use the Polaris operator's management client with the selected `Polaris-Realm`. Create a dedicated metadata principal and a new, empty principal role with the same name. For example, under `/api/management/v1` use these requests once.

| Request | JSON body |
| --- | --- |
| `POST /principals` | `{"principal":{"name":"ci-metadata-1"}}` |
| `POST /principal-roles` | `{"principalRole":{"name":"ci-metadata-1"}}` |
| `PUT /principals/ci-metadata-1/principal-roles` | `{"principalRole":{"name":"ci-metadata-1"}}` |

Save the returned `credentials.clientSecret` in the API secret store only. Use `credentials.clientId` in `.local/catalog/target.json`. Replace the example identity values with independently reviewed opaque identifiers for the catalog and namespace. Use the actual instance UUID from the operator inventory and compare it with Huron `/healthz`. Complete the array with **all** reviewed scientific names. The following shortened example will fail validation as written.

```json
{
  "instance_id": "replace-with-huron-instance-uuid",
  "organization": "constellation-insights",
  "catalog": "constellation-insights",
  "namespace": "observations",
  "deployment": "lakehouse",
  "endpoint": "http://127.0.0.1:8181",
  "realm": "Raw",
  "native_catalog": "lakehouse",
  "native_namespace": "demo",
  "catalog_identity": "reviewed-catalog-identity",
  "namespace_identity": "reviewed-namespace-identity",
  "role": "ci-metadata-1",
  "client_id": "replace-with-client-id",
  "client_secret_env": "HURON_POLARIS_READER_CONSTELLATION",
  "approved_repositories": ["constellation_atlas", "constellation_source_celestrak_gp"]
}
```

```sh
catalog_operator() {
  PYTHONPATH=../huron/src "$HURON_PYTHON" -m scripts.catalog.huron \
    "$out/inventory.json" "$out/target.json" "$@"
}
catalog_operator --grants > "$out/grants.json"
```

`--grants` only prints ordered management requests. Review the method, path and JSON body of each, then use the same Polaris management client to issue the missing requests. These create a matching catalog role, assign it to the principal role and grant `NAMESPACE_LIST` on the catalog, `NAMESPACE_READ_PROPERTIES` and `TABLE_LIST` on the selected namespace, and `TABLE_READ_PROPERTIES` on each of the 17 registrations. Confirm there are no inherited data, delegation, creation or management privileges. Retire the principal and re-review identities after a replacement. Never transfer its grants to a new object.

## Apply descriptions and verify native reads

Use the existing signed-in Huron CLI account with organization administration rights. Set the URL and company issuer to the exact values used for that login. If the session has expired, run `datalake login --browser` first. Keep workload credentials out of this shell.

```sh
export HURON_API_URL=http://127.0.0.1:8083
export HURON_ISSUER=http://127.0.0.1:8081/realms/company
export HURON_CLIENT_ID=huron-cli
datalake whoami
catalog_operator > "$out/preview.json"
jq .changes "$out/preview.json"
```

Review the proposed writes. Use one operator at a time. `--apply` repeats the review, creates missing local resources, links the catalog and namespace with `If-Match` and publishes the descriptive schema, concept mapping, assets and relationships. Existing descriptions and links must match. Each API call commits separately. After an interruption rerun the preview to check remaining work. The tool never replaces a binding, deletes metadata or modifies Polaris.

```sh
catalog_operator --apply > "$out/applied.json"
jq '{binding,binding_fingerprint,polaris_readers}' "$out/applied.json"
```

Compare the local IDs, parent and child revisions, and target with the approved installation. Save the whole `binding` object as `target.json`'s `binding` for subsequent runs. On this local site the API uses the [metadata overlay](../deploy/metadata.yaml). Provide the reader secret under `HURON_POLARIS_READER_CONSTELLATION` in the private `metadata.env`. The overlay takes the reader array from `applied.json` as `HURON_POLARIS_READERS`. On a site with other readers, merge their settings first because this variable overrides the full list. Roll out the API and its loopback Polaris proxy, then verify discovery.

```sh
deploy/stack metadata
catalog_operator --verify > "$out/verified.next" &&
  mv "$out/verified.next" "$out/verified.json"
```

Verification checks all approved native names and their details through Huron. The report includes `verified: true`, an empty `changes` list, both binding revisions, the namespace ETag without quotes, and the local and native routes.

## Deploy the approved route

Keep the full report in the private operator directory. During the [Airflow bundle update](airflow.md#deploy-or-update-the-jobs), pause and drain Constellation jobs before installing the route.

```sh
uv run --locked python scripts/install_dags.py "$LAKEHOUSE_ROOT/dags" \
  --catalog .local/catalog/verified.json
```

The installer validates the entire declared source set and writes `constellation/catalog.json` with [`deployment_route`](../src/constellation_insights/storage/huron.py). This reduced file contains the verification status, realm, catalog, namespace, prefix, binding fingerprint and repository lists. The DAG passes its path as `CONSTELLATION_INSIGHTS_CATALOG` and sets `CONSTELLATION_INSIGHTS_WORKLOAD=writer`. Supply `--catalog` on subsequent installs to retain the binding. The dataviz container mounts the reduced route read-only at `/etc/constellation/catalog.json` and runs as a reader. Neither deployment needs the operator's grant plan or registration evidence.

Each workload still requires its own data authorization. Rerun inventory and review for new models and newly populated sources. Recheck the route after changes to identities, bindings or grants.

## Render private data-access approvals

For a deployment using Huron authorization, follow Huron's `deploy/polaris/decisions.md` listener and provider checks. Keep the trial isolated until the provider is qualified. A verified metadata listing alone cannot establish the original registration identities. Have the operator collect the original decimal `Polaris-Icechunk-Registration-Id` header and exact `repository.location` from each authorized metadata load without credential delegation on the matching fork. Confirm replacement IDs cannot be reused. Check prefix exclusivity against all registrations and other writers. Preserve all digits as strings and preserve trailing slashes.

Prepare `.local/catalog/evidence.json` independently. Compare the namespace binding ETag with `GET /api/v1/catalogs/constellation-insights/namespaces/observations/binding`. Include one row for each of the 17 science names and both operational names. This example shows the shape of one row.

```json
{
  "instance_id": "replace-with-huron-instance-uuid",
  "deployment": "lakehouse",
  "realm": "Raw",
  "catalog": "lakehouse",
  "namespace": ["demo"],
  "binding_fingerprint": "replace-with-unquoted-etag",
  "audience": "ci-tools",
  "client_ids": ["ci-reader", "ci-writer"],
  "registrations": [
    {"name": "constellation_atlas", "registration_id": "123", "location": "s3://trial/demo/constellation_atlas/"}
  ]
}
```

```sh
PYTHONPATH=../huron/src "$HURON_PYTHON" -m scripts.catalog.decisions \
  "$out/verified.json" "$out/evidence.json" > "$out/decisions.next" &&
  mv "$out/decisions.next" "$out/decisions.json"
```

The command checks the complete name set, deployment and binding, then validates Huron's `DecisionConfig`. Only the private listener receives `decisions.json` via `HURON_DECISION_FILE`. Keep its service credential separate. Use a dedicated tool audience and clients distinct from API sign-in. Registration approvals grant no roles. Huron authorizes at namespace scope. Restrict operational repositories to the writer in the provider's access policy as well as the application. Test denial with the reader before enabling scheduled writes. Re-enroll after any relink or registration replacement.
