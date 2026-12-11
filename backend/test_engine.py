import os
import pytest
from fastapi.testclient import TestClient

# Use an isolated test database
os.environ["DB_PATH"] = "./test_sim.db"

from backend.main import app  # noqa: E402
from backend import database as db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    if os.path.exists("./test_sim.db"):
        os.remove("./test_sim.db")
    db.init_db()
    db.seed_scenarios()
    yield
    if os.path.exists("./test_sim.db"):
        os.remove("./test_sim.db")


client = TestClient(app)


def test_direct_mesh_delivery():
    """Scenario 1: SOS message routes across active phones to Central Tower."""
    state = client.get("/api/scenarios/1").json()
    phone_a = next(n for n in state["nodes"] if n["label"] == "Phone A")

    res = client.post(
        "/api/packets/send",
        json={
            "scenario_id": 1,
            "source_id": phone_a["id"],
            "priority": "SOS",
            "payload": "Medical aid needed at Sector 4",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["metrics"]["delivered_count"] == 1
    assert data["packets"][0]["hops"] == 3
    assert "Central Tower" in data["logs"][0]["explanation"]


def test_airtag_dtn_store_and_forward_with_rescue_van():
    """Scenario 2: Isolated phone queues SOS, Rescue Van picks it up and delivers to East Tower."""
    state = client.get("/api/scenarios/2").json()
    phone_1 = next(n for n in state["nodes"] if n["label"] == "Flooded Phone 1")
    van = next(n for n in state["nodes"] if "Rescue Van" in n["label"])

    # 1. Send SOS while West Tower is offline -> must queue on Phone 1
    res1 = client.post(
        "/api/packets/send",
        json={
            "scenario_id": 2,
            "source_id": phone_1["id"],
            "priority": "SOS",
            "payload": "Trapped by floodwaters",
        },
    ).json()
    assert res1["metrics"]["queued_count"] == 1
    assert res1["metrics"]["delivered_count"] == 0

    # 2. Drag Rescue Van into range of Flooded Phone 2 (x=280, y=280) -> picks up packet
    res2 = client.patch(f"/api/nodes/{van['id']}", json={"x": 280, "y": 280}).json()
    pkt = res2["packets"][0]
    assert pkt["status"] == "queued"
    assert pkt["current_node_id"] == van["id"]

    # 3. Drag Rescue Van into range of East Tower (x=540, y=245) -> delivers packet
    res3 = client.patch(f"/api/nodes/{van['id']}", json={"x": 540, "y": 245}).json()
    assert res3["metrics"]["delivered_count"] == 1
    assert res3["metrics"]["queued_count"] == 0


def test_invalid_offline_source_rejected():
    """Boundary/Invalid check: Sending from an offline tower returns HTTP 400."""
    state = client.get("/api/scenarios/2").json()
    offline_tower = next(n for n in state["nodes"] if n["status"] == "offline")

    res = client.post(
        "/api/packets/send",
        json={
            "scenario_id": 2,
            "source_id": offline_tower["id"],
            "priority": "SOS",
            "payload": "Should fail",
        },
    )
    assert res.status_code == 400
