#!/usr/bin/env bash
# Install the Orbit GPU stack on one Kubernetes cluster.
#
#   ./install.sh --context prod
#   ./install.sh --context lab --only hami,kueue,prometheus
#   ./install.sh --context edge --dry-run
#
# The script is idempotent: helm upgrade --install is used everywhere.
set -euo pipefail

CONTEXT=""
ONLY=""
DRY_RUN=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --context) CONTEXT="$2"; shift 2 ;;
    --only) ONLY="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$CONTEXT" ]]; then
  echo "error: --context <kubectl-context> is required" >&2
  exit 2
fi

has() {
  [[ -z "$ONLY" ]] || [[ ",$ONLY," == *",$1,"* ]]
}

run() {
  if [[ "$DRY_RUN" == "1" ]]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

echo "==> target context: $CONTEXT"
run kubectl --context "$CONTEXT" get nodes -o wide

echo "==> adding helm repositories"
run helm repo add hami https://project-hami.github.io/HAMi
run helm repo add kueue https://kubernetes-sigs.github.io/kueue/charts
run helm repo add volcano https://volcano-sh.github.io/helm-charts
run helm repo add kubeflow https://kubeflow.github.io/trainer
run helm repo add gpustack https://docs.gpustack.ai/charts
run helm repo add opencost https://opencost.github.io/opencost-helm-chart
run helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
run helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
run helm repo add jetstack https://charts.jetstack.io
run helm repo update

install() {
  local name="$1" chart="$2" namespace="$3" values="$4"; shift 4
  if ! has "$name"; then
    echo "==> skip $name"
    return
  fi
  echo "==> $name -> namespace $namespace"
  run helm upgrade --install "$name" "$chart" \
    --kube-context "$CONTEXT" \
    --namespace "$namespace" --create-namespace \
    --values "$HERE/values/$values" "$@"
}

install hami hami/hami kube-system hami.yaml --version 2.4.1
install kueue oci://registry.k8s.io/kueue/charts/kueue kueue-system kueue.yaml --version 0.9.1
install volcano volcano/volcano volcano-system volcano.yaml --version 1.9.0
install kubeflow kubeflow/trainer kubeflow kubeflow.yaml --version 1.9.0
install gpustack gpustack/gpustack gpustack-system gpustack.yaml --version 2.0.0
install opencost opencost/opencost opencost opencost.yaml --version 1.112.0
install prometheus prometheus-community/kube-prometheus-stack monitoring prometheus.yaml --version 65.1.0
install ingress ingress-nginx/ingress-nginx ingress-nginx ingress.yaml --version 4.11.3
install cert-manager jetstack/cert-manager cert-manager cert-manager.yaml --version 1.16.1 --set installCRDs=true

echo "==> workloads"
run kubectl --context "$CONTEXT" get pod -A -l app.kubernetes.io/managed-by=Helm
run kubectl --context "$CONTEXT" get nodes -L orbit.dev/cluster

echo "==> done. Register this cluster in the console and run Sync to materialise GPU inventory."
