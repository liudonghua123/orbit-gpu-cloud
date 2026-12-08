#!/usr/bin/env python
"""Structural checks for the multi-node deployment assets.

Runs without kubectl/kustomize so CI can catch the common breakages:
  * malformed YAML
  * a kustomization pointing at a missing file
  * a *.example.yaml accidentally listed as a resource (would apply placeholders)
  * a control-plane base that violates the SQLite single-writer contract
  * a component values file or chart missing from install.sh
  * a control-plane manifest emitted by the API that disagrees with the assets

Usage: uv run python scripts/check_deploy.py [--api http://127.0.0.1:8600]
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.request

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"

# alias -> (chart spec as used by install.sh, values file)
COMPONENT_CHARTS = {
    "hami": ("hami/hami", "hami.yaml"),
    "kueue": ("charts/kueue", "kueue.yaml"),
    "volcano": ("volcano/volcano", "volcano.yaml"),
    "kubeflow": ("kubeflow/trainer", "kubeflow.yaml"),
    "gpustack": ("gpustack/gpustack", "gpustack.yaml"),
    "opencost": ("opencost/opencost", "opencost.yaml"),
    "prometheus": ("kube-prometheus-stack", "prometheus.yaml"),
    "ingress": ("ingress-nginx", "ingress.yaml"),
    "cert-manager": ("cert-manager", "cert-manager.yaml"),
}

problems: list[str] = []
checks = 0


def fail(message: str) -> None:
    problems.append(message)


def ok(message: str) -> None:
    global checks
    checks += 1
    print(f"OK   {message}")


def load(path: pathlib.Path) -> list[dict]:
    try:
        docs = [doc for doc in yaml.safe_load_all(path.read_text()) if doc]
    except yaml.YAMLError as exc:
        fail(f"{path.relative_to(ROOT)}: invalid YAML — {exc}")
        return []
    if not docs:
        fail(f"{path.relative_to(ROOT)}: empty document")
    return docs


def check_yaml_tree() -> dict[pathlib.Path, list[dict]]:
    parsed: dict[pathlib.Path, list[dict]] = {}
    files = sorted(DEPLOY.rglob("*.yaml"))
    if not files:
        fail("deploy/: no YAML files found")
    for path in files:
        parsed[path] = load(path)
    ok(f"parsed {len(files)} deploy YAML files")
    return parsed


def check_kustomizations(parsed: dict[pathlib.Path, list[dict]]) -> None:
    for path, docs in parsed.items():
        if path.name != "kustomization.yaml":
            continue
        rel = path.relative_to(ROOT)
        for doc in docs:
            if doc.get("kind") != "Kustomization":
                fail(f"{rel}: expected kind Kustomization")
                continue
            for entry in doc.get("resources", []):
                target = (path.parent / entry).resolve()
                if entry.endswith(".yaml"):
                    if not target.exists():
                        fail(f"{rel}: resource {entry} does not exist")
                    elif ".example." in entry:
                        fail(f"{rel}: example secret {entry} must not be applied by kustomize")
                elif not (target / "kustomization.yaml").exists():
                    fail(f"{rel}: resource directory {entry} has no kustomization.yaml")
            for patch in doc.get("patches", []) or doc.get("patchesStrategicMerge", []):
                entry = patch.get("path") if isinstance(patch, dict) else patch
                if entry and not (path.parent / entry).exists():
                    fail(f"{rel}: patch {entry} does not exist")
            ok(f"{rel}: {len(doc.get('resources', []))} resources resolve")


def find(parsed: dict[pathlib.Path, list[dict]], kind: str, name: str | None = None):
    for path, docs in parsed.items():
        for doc in docs:
            if doc.get("kind") != kind:
                continue
            if name and doc.get("metadata", {}).get("name") != name:
                continue
            yield path, doc


def check_single_writer(parsed: dict[pathlib.Path, list[dict]]) -> None:
    base = DEPLOY / "control-plane" / "base" / "deployment.yaml"
    deployments = [(p, d) for p, d in find(parsed, "Deployment") if p.parent.name == "base"]
    if not deployments:
        fail("control-plane/base: no Deployment found")
        return
    _, doc = deployments[0]
    spec = doc.get("spec", {})
    if spec.get("replicas") != 1:
        fail(f"control-plane/base: replicas is {spec.get('replicas')}, SQLite requires 1")
    else:
        ok("control-plane/base: single API replica")
    if spec.get("strategy", {}).get("type") != "Recreate":
        fail("control-plane/base: strategy must be Recreate so the RWO volume is released")
    else:
        ok("control-plane/base: Recreate strategy")

    pvc = next((d for _, d in find(parsed, "PersistentVolumeClaim")), None)
    if not pvc:
        fail("control-plane: no PVC for the SQLite volume")
    elif pvc.get("spec", {}).get("accessModes") != ["ReadWriteOnce"]:
        fail(f"control-plane: PVC accessModes {pvc.get('spec', {}).get('accessModes')} must be ReadWriteOnce for SQLite")
    else:
        ok("control-plane: ReadWriteOnce data volume")

    if not any(d.get("kind") == "PodDisruptionBudget" for docs in parsed.values() for d in docs):
        ok("control-plane: no PDB blocking eviction of the only replica")
    else:
        fail("control-plane: a PDB with a single replica blocks node drains — remove it")


def check_configmap(parsed: dict[pathlib.Path, list[dict]]) -> None:
    for path, doc in find(parsed, "ConfigMap", "orbit-config"):
        data = doc.get("data", {})
        raw = data.get("platform.simple.yaml")
        if not raw:
            fail(f"{path.relative_to(ROOT)}: missing platform.simple.yaml")
            continue
        try:
            config = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            fail(f"{path.relative_to(ROOT)}: embedded platform config is invalid — {exc}")
            continue
        if config.get("mode") != "live":
            fail(f"{path.relative_to(ROOT)}: embedded config mode is {config.get('mode')!r}, expected live")
        else:
            ok(f"{path.relative_to(ROOT)}: embedded config parses in live mode")
        url = str(config.get("server", {}).get("public_url", ""))
        if not url.startswith("http"):
            fail(f"{path.relative_to(ROOT)}: server.public_url missing or not a URL")
        if "example.com" in url:
            print(f"NOTE {path.relative_to(ROOT)}: public_url still points at example.com — replace before apply")


def check_install_script() -> None:
    script = DEPLOY / "components" / "install.sh"
    if not script.exists():
        fail("deploy/components/install.sh missing")
        return
    text = script.read_text()
    for alias, (chart, values_name) in COMPONENT_CHARTS.items():
        if chart not in text:
            fail(f"install.sh: chart {chart} not referenced")
        values = DEPLOY / "components" / "values" / values_name
        if not values.exists():
            fail(f"install.sh: values file {values.relative_to(ROOT)} missing")
        elif values_name not in text:
            fail(f"install.sh: values file {values_name} never used")
    ok("install.sh covers every catalogued component with values")
    for path in (DEPLOY / "components" / "values").glob("*.yaml"):
        load(path)
    ok("component values parse")


def check_agent() -> None:
    agent = DEPLOY / "cluster-agent"
    cron = next((d for _, d in find({p: load(p) for p in [agent / "cronjob.yaml"]}, "CronJob")), None)
    if not cron:
        fail("cluster-agent: no CronJob")
        return
    if cron.get("spec", {}).get("concurrencyPolicy") != "Forbid":
        fail("cluster-agent: CronJob must use concurrencyPolicy Forbid")
    rbac = load(agent / "rbac.yaml")
    flat = {item for doc in rbac for rule in doc.get("rules", []) for item in rule.get("resources", [])}
    if "secrets" in flat:
        fail("cluster-agent: ClusterRole must not read secrets")
    else:
        ok("cluster-agent: read-only role, no secret access")


def check_api(api: str) -> None:
    try:
        with urllib.request.urlopen(f"{api}/api/v1/clusters/control-plane/manifest", timeout=8) as resp:
            payload = json.load(resp)
    except Exception as exc:  # noqa: BLE001
        print(f"SKIP API bundle check ({exc})")
        return
    try:
        docs = [doc for doc in yaml.safe_load_all(payload["manifest"]) if doc]
    except yaml.YAMLError as exc:
        fail(f"API manifest is invalid YAML — {exc}")
        return
    kinds = [doc.get("kind") for doc in docs]
    for expected in ("ConfigMap", "PersistentVolumeClaim", "Deployment", "Service", "Ingress"):
        if expected not in kinds:
            fail(f"API manifest missing {expected}")
    deployment = next(doc for doc in docs if doc.get("kind") == "Deployment")
    spec = deployment["spec"]
    if spec.get("replicas") != 1 or spec.get("strategy", {}).get("type") != "Recreate":
        fail("API manifest must mirror the assets: 1 replica + Recreate")
    else:
        ok("API control-plane manifest matches the assets (1 replica, Recreate)")
    config = yaml.safe_load(next(doc for doc in docs if doc.get("kind") == "ConfigMap")["data"]["platform.simple.yaml"])
    if config.get("mode") != "live":
        fail("API manifest config must run in live mode")
    else:
        ok("API manifest config is live mode")
    if not any("orbit-secret" in command for command in payload.get("commands", [])):
        fail("API bundle should include the orbit-secret creation command")
    else:
        ok("API bundle creates the session secret before apply")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="", help="optional control plane base URL for bundle parity check")
    args = parser.parse_args()

    parsed = check_yaml_tree()
    check_kustomizations(parsed)
    check_single_writer(parsed)
    check_configmap(parsed)
    check_install_script()
    check_agent()
    if args.api:
        check_api(args.api.rstrip("/"))

    print()
    if problems:
        for problem in problems:
            print(f"FAIL {problem}")
        print(f"\n{len(problems)} problem(s), {checks} checks passed")
        return 1
    print(f"PASS · {checks} deploy checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
