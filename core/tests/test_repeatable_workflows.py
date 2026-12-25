from fastapi import FastAPI
from fastapi.testclient import TestClient

from aura_core.application.repeatable_workflows import router
from aura_core.enterprise.workflow_store import SQLiteWorkflowStore, WorkflowStatus


ROOT = "/api/workflows/local/recipes"
HEADERS = {"Authorization": "Bearer test-token"}
RECIPE = {
    "title": "Günlük özet",
    "steps": [
        {"key": "draft", "label": "Not taslağı", "skill": "text-draft", "input_key": "note", "depends_on": ["sum"]},
        {"key": "sum", "label": "Süre hesabı", "skill": "decimal", "input_key": "calc"},
    ],
}


def _app(store, owner):
    app = FastAPI()
    app.include_router(router)
    app.state.workflow_store = store
    app.state.http_bearer_token = "test-token"
    app.state.http_principal_id = owner
    return app


def test_reopen_reuse_and_delete_recipes_without_storing_run_payload(tmp_path):
    path = tmp_path / "workflow.sqlite"
    with SQLiteWorkflowStore(str(path)) as store:
        with TestClient(_app(store, "owner")) as client:
            assert client.get(ROOT).status_code == 401
            saved = client.post(ROOT, json=RECIPE, headers=HEADERS)
            assert saved.status_code == 201
            assert saved.json()["projection"]["ordered_step_ids"] == ["sum", "draft"]
            recipe_id = saved.json()["recipe_id"]

    with SQLiteWorkflowStore(str(path)) as store:
        url = f"{ROOT}/{recipe_id}"
        with TestClient(_app(store, "foreign")) as outsider:
            assert outsider.get(ROOT, headers=HEADERS).json() == {"recipes": []}
            assert outsider.post(url + "/run", headers=HEADERS,
                                 json={"confirmed": True, "inputs": {"note": "draft", "calc": "1 + 2"}}).status_code == 404
            assert outsider.delete(url, headers=HEADERS).status_code == 404
        with TestClient(_app(store, "owner")) as client:
            assert client.get(ROOT, headers=HEADERS).json()["recipes"][0]["recipe_id"] == recipe_id
            values = {"note": "özel tek seferlik girdi", "calc": "18 + 24"}
            no_confirm = client.post(url + "/run", headers=HEADERS, json={"inputs": values})
            assert no_confirm.status_code == 409
            data = {"inputs": values, "confirmed": True}
            run = client.post(url + "/run", headers=HEADERS, json=data)
            assert run.status_code == 200 and run.json()["state"] == "succeeded"
            assert run.json()["steps"][0]["result"]["value"] == "42"
            assert run.json()["steps"][1]["sent"] is False
            assert run.json()["external_actions_executed"] is False
            assert run.json()["permissions_changed"] is False
            row = store.get(run.json()["run_id"])
            assert row.status is WorkflowStatus.SUCCEEDED and row.task_id == recipe_id
            assert "tek seferlik" not in store.get_recipe(principal_id="owner", recipe_id=recipe_id)
            again = client.post(url + "/run", headers=HEADERS,
                                json={**data, "inputs": {**values, "calc": "4 + 8"}})
            assert again.json()["steps"][0]["result"]["value"] == "12"
            assert again.json()["run_id"] != run.json()["run_id"]
            assert client.delete(url, headers=HEADERS).status_code == 204
            assert client.get(ROOT, headers=HEADERS).json() == {"recipes": []}


def test_dependency_failure_does_not_run_successor_or_create_tool_authority(tmp_path):
    with SQLiteWorkflowStore(str(tmp_path / "workflow.sqlite")) as store:
        with TestClient(_app(store, "owner")) as client:
            forbidden = {**RECIPE, "steps": [{**RECIPE["steps"][0], "skill": "shell", "permission": "allow"}]}
            assert client.post(ROOT, headers=HEADERS, json=forbidden).status_code == 422
            cycle = {**RECIPE, "steps": [RECIPE["steps"][0], {**RECIPE["steps"][1], "depends_on": ["draft"]}]}
            assert client.post(ROOT, headers=HEADERS, json=cycle).status_code == 422
            result = client.post(ROOT, headers=HEADERS, json=RECIPE)
            recipe_id = result.json()["recipe_id"]
            attempt = client.post(f"{ROOT}/{recipe_id}/run", headers=HEADERS,
                                  json={"confirmed": True, "inputs": {"calc": "1 / 0", "note": "blocked"}}).json()
            assert attempt["state"] == "failed"
            assert attempt["steps"] == [{"step_id": "sum", "status": "invalid_input"}, {"step_id": "draft", "status": "blocked"}]
            assert store.get(attempt["run_id"]).failure_code == "recipe_step_rejected"
