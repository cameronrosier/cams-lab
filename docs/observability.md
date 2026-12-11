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

Authenticated Grafana datasource/dashboard verification remains pending: the admin
credential stored in Kubernetes returns HTTP 401, and Grafana logs report an invalid
password. Both provisioning sidecars use that credential for reload requests, so
future reloads can fail even while the Grafana pod is Ready. The persisted Grafana
account password was not reset. Repair must align the account and Secret while
preserving or deliberately replacing the owner's login.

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

- Reconcile Grafana's persisted admin password with its Kubernetes credential.
  Store replacements through the existing SOPS workflow.
- Plaintext bootstrap and remote-scrape credentials are present in the public Git
  configuration/history. Remote-scrape passwords are in active use. Coordinate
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
