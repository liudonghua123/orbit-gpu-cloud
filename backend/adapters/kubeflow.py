"""Kubeflow adapter — Notebook and PyTorchJob custom resources.

On clusters without the Kubeflow notebook controller, ``apply()`` falls back to
native workloads: the controller detection in :meth:`controller_available`
drives ``workspace.py``, which renders a Deployment/Service (or Job) instead of
a Notebook CR so Pods are genuinely scheduled and reachable.
"""

from __future__ import annotations

import json

from .base import AdapterResult, BaseAdapter


class KubeflowAdapter(BaseAdapter):
    key = "kubeflow"
    label = "Kubeflow · notebooks and training"
    notebook_crd = "notebooks.kubeflow.org"

    def health(self) -> dict:
        base = {"key": self.key, "label": self.label, "mode": self.mode, "enabled": self.enabled}
        if self.mode != "live" or not self.enabled:
            return {**base, "status": "demo", "detail": "Demo workloads"}
        try:
            self.kubectl(["get", "notebooks", "-A", "-o", "name"])
            return {**base, "status": "healthy", "detail": "Notebook CRD reachable"}
        except Exception as exc:
            return {**base, "status": "unavailable", "detail": str(exc)[:160]}

    def sync(self) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="demo mode")
        try:
            raw = json.loads(self.kubectl(["get", "notebooks,pytorchjobs", "-A", "-o", "json"]).stdout)
            items = [{"kind": i.get("kind"), "name": i.get("metadata", {}).get("name"),
                      "namespace": i.get("metadata", {}).get("namespace"),
                      "ready": bool(i.get("status", {}).get("ready"))} for i in raw.get("items", [])]
            return AdapterResult(ok=True, detail=f"{len(items)} workloads", items=items)
        except Exception as exc:
            return AdapterResult(ok=False, detail="Kubeflow sync failed", error=str(exc)[:300])

    def apply(self, manifest: str, context: str | None = None) -> AdapterResult:
        if self.mode != "live" or not self.enabled:
            return AdapterResult(ok=True, detail="manifest generated (demo, not applied)")
        try:
            self._ensure_namespace(manifest, context)
            result = self.kubectl(["apply", "-f", "-"], input_text=manifest, context=context)
            return AdapterResult(ok=True, detail=result.stdout.strip() or "applied")
        except Exception as exc:
            return AdapterResult(ok=False, detail="kubectl apply failed", error=str(exc)[:300])

    def _ensure_namespace(self, manifest: str, context: str | None) -> None:
        """Create the manifest's target namespace; apply fails on a missing one."""
        import re

        match = re.search(r"(?m)^\s+namespace:\s*(\S+)\s*$", manifest)
        if not match:
            return
        namespace = match.group(1)
        try:
            self.kubectl(["get", "namespace", namespace], context=context)
        except Exception:
            self.kubectl(["create", "namespace", namespace], context=context)

    # ------------------------------------------------------------------
    # Native-workload fallback (clusters without the notebook controller)
    # ------------------------------------------------------------------

    def controller_available(self, context: str | None = None) -> bool:
        """True when the notebook CRD *and* its controller Deployment both exist.

        A CRD alone only stores objects; without the controller no Pod is ever
        scheduled, so callers must render native workloads in that case.
        """
        if self.mode != "live" or not self.enabled:
            return False
        try:
            self.kubectl(["get", "crd", self.notebook_crd], context=context)
        except Exception:
            return False
        try:
            raw = json.loads(self.kubectl(
                ["get", "deploy", "-A", "-o", "json"], context=context).stdout)
        except Exception:
            return False
        for item in raw.get("items", []):
            meta = item.get("metadata", {})
            labels = meta.get("labels", {})
            name = str(meta.get("name", "")).lower()
            if ("notebook-controller" in name
                    or labels.get("app") == "notebook-controller"
                    or labels.get("app.kubernetes.io/name") == "notebook-controller"):
                return True
        return False

    def workload_status(self, namespace: str, name: str,
                        context: str | None = None) -> dict | None:
        """Deployment readiness for a native fallback workload, or ``None``."""
        try:
            raw = json.loads(self.kubectl(
                ["get", "deploy", name, "-n", namespace, "-o", "json"],
                context=context).stdout)
        except Exception:
            return None
        status = raw.get("status", {})
        node_port = self._service_node_port(namespace, name, context)
        return {"replicas": int(status.get("replicas") or 0),
                "ready": int(status.get("readyReplicas") or 0),
                "available": int(status.get("availableReplicas") or 0),
                "node_port": node_port}

    def _service_node_port(self, namespace: str, name: str,
                           context: str | None = None) -> int | None:
        try:
            raw = json.loads(self.kubectl(
                ["get", "svc", f"{name}-svc", "-n", namespace, "-o", "json"],
                context=context).stdout)
            for port in raw.get("spec", {}).get("ports", []):
                if port.get("nodePort"):
                    return int(port["nodePort"])
        except Exception:
            pass
        return None

    def scale(self, namespace: str, name: str, replicas: int,
              context: str | None = None) -> AdapterResult:
        """Scale a native fallback Deployment (stop = 0 replicas)."""
        try:
            result = self.kubectl(["scale", "deploy", name, "-n", namespace,
                                   f"--replicas={replicas}"], context=context)
            return AdapterResult(ok=True, detail=result.stdout.strip() or f"scaled to {replicas}")
        except Exception as exc:
            return AdapterResult(ok=False, detail=f"scale {name} failed", error=str(exc)[:300])

    def delete_workload(self, namespace: str, name: str,
                        context: str | None = None) -> AdapterResult:
        """Remove the fallback Deployment and Service; also drops stale CRs."""
        try:
            result = self.kubectl(["delete", f"deploy/{name}", f"svc/{name}-svc",
                                   f"notebook/{name}", "-n", namespace,
                                   "--ignore-not-found"], context=context)
            return AdapterResult(ok=True, detail=result.stdout.strip() or "deleted")
        except Exception as exc:
            return AdapterResult(ok=False, detail=f"delete {name} failed", error=str(exc)[:300])
