"""n8n Cloud API client — shared by all agents."""
import os
import json
import requests
from typing import Optional


class N8nClient:
    def __init__(self):
        self.base_url = os.environ["N8N_URL"].rstrip("/")
        self.api_key = os.environ["N8N_API_KEY"]
        self.headers = {
            "X-N8N-API-KEY": self.api_key,
            "Content-Type": "application/json",
        }

    def _get(self, path: str, params: dict = None) -> dict:
        r = requests.get(f"{self.base_url}/api/v1{path}", headers=self.headers, params=params)
        r.raise_for_status()
        return r.json()

    def _post(self, path: str, body: dict) -> dict:
        r = requests.post(f"{self.base_url}/api/v1{path}", headers=self.headers, json=body)
        r.raise_for_status()
        return r.json()

    def _put(self, path: str, body: dict) -> dict:
        r = requests.put(f"{self.base_url}/api/v1{path}", headers=self.headers, json=body)
        r.raise_for_status()
        return r.json()

    def _patch(self, path: str, body: dict) -> dict:
        r = requests.patch(f"{self.base_url}/api/v1{path}", headers=self.headers, json=body)
        r.raise_for_status()
        return r.json()

    # ── Workflows ────────────────────────────────────────────────────────────

    def list_workflows(self) -> list:
        return self._get("/workflows")["data"]

    def get_workflow(self, workflow_id: str) -> dict:
        return self._get(f"/workflows/{workflow_id}")

    def create_workflow(self, workflow: dict) -> dict:
        return self._post("/workflows", workflow)

    def update_workflow(self, workflow_id: str, workflow: dict) -> dict:
        return self._put(f"/workflows/{workflow_id}", workflow)

    def activate_workflow(self, workflow_id: str) -> dict:
        return self._patch(f"/workflows/{workflow_id}", {"active": True})

    def deactivate_workflow(self, workflow_id: str) -> dict:
        return self._patch(f"/workflows/{workflow_id}", {"active": False})

    def delete_workflow(self, workflow_id: str) -> dict:
        r = requests.delete(
            f"{self.base_url}/api/v1/workflows/{workflow_id}",
            headers=self.headers,
        )
        r.raise_for_status()
        return r.json()

    # ── Executions ───────────────────────────────────────────────────────────

    def get_executions(self, workflow_id: Optional[str] = None, limit: int = 20, status: Optional[str] = None) -> list:
        params = {"limit": limit}
        if workflow_id:
            params["workflowId"] = workflow_id
        if status:
            params["status"] = status  # "success" | "error" | "waiting"
        return self._get("/executions", params=params).get("data", [])

    def get_execution(self, execution_id: str) -> dict:
        return self._get(f"/executions/{execution_id}")

    def get_failed_executions(self, limit: int = 20) -> list:
        return self.get_executions(limit=limit, status="error")

    # ── Health ───────────────────────────────────────────────────────────────

    def health(self) -> dict:
        r = requests.get(f"{self.base_url}/healthz", timeout=10)
        return {"status": "ok" if r.ok else "error", "code": r.status_code}

    # ── Credentials (metadata only) ──────────────────────────────────────────

    def list_credentials(self) -> list:
        return self._get("/credentials")["data"]

    # ── Trigger manual execution ─────────────────────────────────────────────

    def trigger_webhook(self, webhook_path: str, payload: dict = None) -> dict:
        url = f"{self.base_url}/webhook/{webhook_path}"
        r = requests.post(url, json=payload or {}, timeout=30)
        r.raise_for_status()
        return r.json()
