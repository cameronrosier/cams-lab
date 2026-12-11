# Home cluster observability

## Access

Grafana: https://cameronrosier.com/lab/grafana/login

For access through your Kubernetes credentials instead:

```sh
kubectl -n monitoring port-forward service/grafana 3000:3000
```

Open http://localhost:3000/lab/grafana/login. Keep the subpath in the URL.
Use your existing Grafana account. Do not paste passwords into issues, chat, or logs.

## Recovery on 2026-12-11

[PR #11](https://github.com/cameronrosier/cams-lab/pull/11) fixed a Grafana startup
failure caused by competing datasource provisioning files. kube-prometheus-stack
already provisions Prometheus, Alertmanager, and Loki, with Prometheus as the default.
loki-stack also created a Loki datasource marked as default, even with its Grafana
deployment disabled. Grafana rejected the two defaults and crash-looped.

The Loki chart now sets `grafana.sidecar.datasources.enabled: false`. Rendering the
installed chart version before and after showed that only its datasource ConfigMap
was removed; Loki and Promtail workloads did not change. Grafana recovered on its
next container restart. Existing Grafana and Loki PVCs were preserved.

The monitoring Flux Kustomization now checks both HelmReleases and their actual
Deployments, StatefulSets, and DaemonSets. It uses `wait: false` because `wait: true`
would ignore the explicit health-check list. A historical HelmRelease success alone
no longer masks a live Grafana crash loop.

[PR #12](https://github.com/cameronrosier/cams-lab/pull/12) restored the public route.
Envoy returned a direct HTTP 500 without contacting Grafana even after the pod was
healthy. The HTTPRoute now targets the existing GitOps-owned `monitoring/grafana`
Service on port 3000. This Service selects the same Grafana pod. Both the public
login page and public health endpoint subsequently returned HTTP 200.

Verified after recovery:

- All monitoring pods Ready; the monitoring Flux Kustomization Ready.
- All 27 active Prometheus scrape targets up, including Grafana.
- Kubernetes metrics for all three local nodes.
- Loki readiness and successful queries returning recent ZipGuard logs.
- Grafana database health and login page; existing data volumes retained.

The owner confirmed that the existing Grafana login works. During recovery, the
separate admin credential stored in Kubernetes returned HTTP 401, and Grafana logs
reported an invalid password. Both provisioning sidecars used that stale credential
for reload requests, so reloads could fail even while the Grafana pod was Ready.
[PR #13](https://github.com/cameronrosier/cams-lab/pull/13) synchronizes the Kubernetes
credential with the working account using SOPS. It does not reset the account.

Verified after PR #13 was reconciled:

- kube-prometheus-stack release v5 and the monitoring Flux Kustomization are Ready.
- Grafana is 3/3 Ready, with all three containers referencing `grafana-admin`.
- The existing server-admin login and both provisioning reload APIs return HTTP 200,
  including the exact API paths used by the sidecars. No invalid-password or
  unauthorized messages were present in the new pod's logs during verification.
- Grafana lists 37 dashboards and one default datasource (Prometheus).
- Authenticated Prometheus queries through Grafana return all three local nodes;
  all 27 active scrape targets are up.
- Grafana's Loki backend query returns ZipGuard logs over the last 24 hours. Current
  monitoring logs are also queryable. The last-hour ZipGuard query was empty while
  the application was idle; widening the time range returned its existing entries.
- Grafana and Loki PVC identities are unchanged. Every other monitoring pod retained
  its identity and container restart counts.
- The public Grafana login/health and Prometheus readiness URLs return HTTP 200.

Loki still has a datasource health-check warning: the installed Loki 2.6.1 rejects
Grafana's `vector(1)+vector(1)` probe with a syntax error. The authenticated health
endpoint returns HTTP 400, even though actual log queries through Grafana succeed.
This matches [the reported compatibility issue](https://github.com/grafana/grafana/issues/79846).
Resolve it as part of the planned Loki upgrade; the credential repair did not change
Loki's image or storage. In Grafana Explore, select Loki, use
`{namespace="zipguard"}`, and set the time range to the last 24 hours to see the
existing application logs.

## Synchronize the existing login

Grafana and its provisioning sidecars reference the SOPS-managed `grafana-admin`
Secret. Grafana uses a `Recreate` rollout with its existing SQLite PVC. Changing this
Secret does not reset the password in Grafana's database; its values must match the
existing server-admin account.

The helper below was used to create the encrypted Secret. It refuses to overwrite
an existing file, so it is an initial setup tool, not a password-rotation command:

```sh
python3 scripts/configure_grafana_login.py
```

Enter the existing server-admin username and password at the local prompts. The
password is hidden. The helper opens a temporary localhost-only Kubernetes tunnel,
verifies access to the server-admin API, and writes only encrypted data to
`clusters/home/infra/controllers/monitoring/grafana-admin-secret.yaml`.
It uses the `default` Kubernetes context unless `--context` is supplied. Credentials
are not passed in command arguments, written as plaintext, or sent to a public URL.
The helper refuses to overwrite an existing file and does not apply or commit it.

For future credential changes, update the SOPS Secret to match the working account
through GitOps, then restart Grafana so the sidecars read the new environment values.
Validate authenticated datasource queries and both provisioning reload endpoints.
Never reset the account to match a stale Kubernetes Secret.

## Checks

```sh
flux get kustomization monitoring -n flux-system
kubectl -n monitoring get helmreleases
kubectl -n monitoring get pods,pvc
kubectl -n monitoring get configmaps -l grafana_datasource=1
```

There should be one datasource ConfigMap:
`kube-prometheus-stack-grafana-datasource`. Keep Prometheus as the sole default.
Do not re-enable the Loki chart's datasource file while kube-prometheus-stack owns it.

When debugging, inspect pod readiness and query results as well as Flux/Helm status.
Logs, Helm values, datasource configurations, and Kubernetes Secrets may contain
credentials; do not dump them into shared output.

## Follow-up work

- The old Grafana bootstrap credential remains in public Git history; the current
  manifest uses SOPS. Plaintext remote-scrape credentials remain in the public Git
  configuration and are in active use. Coordinate
  rotation with the remote metrics endpoints and migrate configuration to SOPS;
  removing plaintext from the latest revision does not erase Git history.
- Prometheus and Alertmanager currently use ephemeral data volumes. Plan persistent
  storage and migration before restarting them for storage changes.
- The installed loki-stack chart is deprecated, and Promtail has reached end of life.
  Plan the Loki/Alloy upgrade separately from outage recovery, with storage backups.
- Control-plane scrape coverage and workload alerts still need review. The recovery
  did not silence alerts or change unrelated applications.

References: [Grafana datasource provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/#data-sources),
[Loki chart datasource template](https://github.com/grafana/helm-charts/blob/loki-stack-2.10.3/charts/loki-stack/templates/datasources.yaml),
[Flux health checks](https://fluxcd.io/flux/components/kustomize/kustomizations/#health-checks),
[Promtail migration](https://grafana.com/docs/alloy/latest/set-up/migrate/from-promtail/).
