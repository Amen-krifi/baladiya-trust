"""Static checks on the n8n workflow files and their Docker wiring (Person D).

The real behaviour is checked against a running n8n (see docs in workflows/);
these tests catch broken files before anyone starts a container.
"""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / "workflows").glob("*.json"))
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def by_name(wf):
    return {n["name"]: n for n in wf["nodes"]}


def test_both_workflows_exist():
    names = {p.name for p in WORKFLOWS}
    assert names == {"baladiya_field_alerts.json", "baladiya_morning_digest.json"}


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_is_well_formed(path):
    wf = load(path)
    assert wf["id"] and wf["name"].startswith("Baladiya-Trust")
    assert wf["active"] is True  # and published at start-up (see docker-compose.yml)
    assert wf["settings"]["timezone"] == "Africa/Tunis"
    nodes = by_name(wf)
    assert len(nodes) == len(wf["nodes"]), "node names must be unique"
    for source, outputs in wf["connections"].items():
        assert source in nodes, f"connection from unknown node {source!r}"
        for output in outputs["main"]:
            for target in output:
                assert target["node"] in nodes, f"{source} -> unknown node {target['node']!r}"
    linked = set(wf["connections"]) | {t["node"] for o in wf["connections"].values() for out in o["main"] for t in out}
    assert linked == set(nodes), f"unconnected nodes: {set(nodes) - linked}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_secrets_or_hard_coded_hosts_in_files(path):
    text = path.read_text(encoding="utf-8")
    for forbidden in ("demo-only", "localhost:8000", "Bearer ey", "password\": \""):
        assert forbidden not in text
    assert "$env.BACKEND_API_URL" in text or "webhook" in text


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_email_steps_are_off_until_smtp_is_configured(path):
    emails = [n for n in load(path)["nodes"] if n["type"] == "n8n-nodes-base.emailSend"]
    assert emails and all(n.get("disabled") is True for n in emails)
    assert all("credentials" not in n for n in emails)


def test_alert_workflow_contract():
    wf = load(ROOT / "workflows" / "baladiya_field_alerts.json")
    nodes = by_name(wf)
    hook = nodes["Event from Baladiya backend"]["parameters"]
    assert hook["httpMethod"] == "POST" and hook["responseMode"] == "responseNode"
    # the backend posts to the same path
    assert f"/webhook/{hook['path']}" in COMPOSE
    code = nodes["Check secret and decide"]["parameters"]["jsCode"]
    assert "x-baladiya-secret" in code and "$env.BALADIYA_N8N_SECRET" in code
    messages = "\n".join(line for line in code.splitlines() if not line.strip().startswith("//"))
    assert "fraud" not in messages.lower()  # outside the radius means "check", never "fraud"
    refuse = nodes["Refuse (401)"]["parameters"]
    assert refuse["options"]["responseCode"] == 401
    route = wf["connections"]["Route"]["main"]
    assert [o[0]["node"] for o in route] == ["Refuse (401)", "Email the auditors", "Answer: logged, no alert"]


def test_digest_workflow_reads_only():
    wf = load(ROOT / "workflows" / "baladiya_morning_digest.json")
    http = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.httpRequest"]
    methods = {n["name"]: n["parameters"]["method"] for n in http}
    assert methods == {"Sign in (read-only)": "POST", "Flagged field reports": "GET", "Open anomalies": "GET"}
    sign_in = by_name(wf)["Sign in (read-only)"]["parameters"]
    assert sign_in["url"].endswith("/api/auth/login/")
    assert "$env.N8N_BACKEND_PASSWORD" in sign_in["jsonBody"]


def test_compose_wiring():
    assert "n8nio/n8n:latest" not in COMPOSE  # pinned version
    for wf in WORKFLOWS:  # every workflow is switched on at start-up
        assert f"n8n publish:workflow --id={load(wf)['id']}" in COMPOSE
    assert "./workflows:/workflows:ro" in COMPOSE
    assert "BALADIYA_N8N_SECRET: ${N8N_WEBHOOK_SECRET:-}" in COMPOSE
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key in ("N8N_WEBHOOK_SECRET=", "N8N_BACKEND_USERNAME=", "N8N_BACKEND_PASSWORD=",
                "GRPC_BACKEND_USERNAME=", "GRPC_BACKEND_PASSWORD=", "DEMO_USER_PASSWORD="):
        assert key in example


def test_demo_seed_reads_password_from_env():
    seed = (ROOT / "dashboard" / "demo_seed.py").read_text(encoding="utf-8")
    assert 'os.environ.get(DEMO_PASSWORD_ENV, "")' in seed
    assert "DEMO_PASSWORD =" not in seed.split("def run():")[0]  # nothing hard-coded at module level
    assert "demo-only" not in seed


def test_telemetry_services_and_image_hygiene():
    assert "dockerfile: grpc_service/Dockerfile" in COMPOSE
    assert "GRPC_BACKEND_PASSWORD: ${GRPC_BACKEND_PASSWORD:-}" in COMPOSE  # from .env, never hard-coded
    assert "entrypoint: [\"python\", \"-m\", \"simulator.inspection_simulator\"]" in COMPOSE
    dockerfile = (ROOT / "grpc_service" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER appuser" in dockerfile and "grpc_service/requirements.txt" in dockerfile
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for entry in (".env", ".venv/", ".git/"):
        assert entry in ignored  # secrets and local folders never go into an image
