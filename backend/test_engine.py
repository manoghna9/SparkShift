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


# ---------------------------------------------------------------------------
# Relative location feature
# ---------------------------------------------------------------------------
from backend.location import compass_direction, describe_location, px_to_m  # noqa: E402
from backend.schemas import NodeModel  # noqa: E402


def _node(id, label, type, x, y):
    return NodeModel(id=id, scenario_id=1, label=label, type=type, x=x, y=y,
                     range_radius=100, battery=100)


def test_compass_direction_uses_map_north():
    # Canvas y grows downwards, so a smaller y is further north.
    assert compass_direction(100, 100, 100, 50) == "N"
    assert compass_direction(100, 100, 150, 100) == "E"
    assert compass_direction(100, 100, 100, 150) == "S"
    assert compass_direction(100, 100, 50, 100) == "W"
    assert compass_direction(100, 100, 150, 50) == "NE"
    assert compass_direction(100, 100, 50, 150) == "SW"


def test_px_to_m_rounds_to_5m():
    assert px_to_m(0) == 0
    assert px_to_m(20) == 100  # 5 m per px
    assert px_to_m(20.6) == 105


def test_describe_location_names_nearest_tower_and_device():
    nodes = [
        _node(1, "Sender", "phone", 100, 100),
        _node(2, "Far Tower", "tower", 500, 100),
        _node(3, "Near Tower", "tower", 200, 100),
        _node(4, "Neighbour", "phone", 100, 140),
    ]
    desc = describe_location(100, 100, nodes, exclude_id=1)
    # Sender is 100 px (500 m) west of Near Tower and 40 px (200 m) north of Neighbour
    assert desc == "~500 m W of Near Tower; 200 m N of Neighbour"


def test_describe_location_without_landmarks():
    assert describe_location(0, 0, [], exclude_id=None) == "location unknown (no landmarks)"


def test_delivered_sos_carries_sender_location():
    state = client.get("/api/scenarios/1").json()
    phone_a = next(n for n in state["nodes"] if n["label"] == "Phone A")
    data = client.post(
        "/api/packets/send",
        json={"scenario_id": 1, "source_id": phone_a["id"], "priority": "SOS",
              "payload": "Need help"},
    ).json()
    pkt = data["packets"][0]
    assert (pkt["origin_x"], pkt["origin_y"]) == (phone_a["x"], phone_a["y"])
    assert "Central Tower" in pkt["origin_desc"]
    assert "Sender location:" in data["logs"][0]["explanation"]
    assert all("distance_m" in link for link in data["links"])


def test_location_survives_rescue_van_carry():
    """Location is snapshotted at send time, so it stays correct after the van carries it."""
    state = client.get("/api/scenarios/2").json()
    phone_1 = next(n for n in state["nodes"] if n["label"] == "Flooded Phone 1")
    van = next(n for n in state["nodes"] if "Rescue Van" in n["label"])
    client.post("/api/packets/send", json={"scenario_id": 2, "source_id": phone_1["id"],
                                           "priority": "SOS", "payload": "Trapped"})
    client.patch(f"/api/nodes/{van['id']}", json={"x": 200, "y": 250})  # next to Phone 1
    data = client.patch(f"/api/nodes/{van['id']}", json={"x": 540, "y": 245}).json()
    pkt = data["packets"][0]
    assert pkt["status"] == "delivered"
    assert (pkt["origin_x"], pkt["origin_y"]) == (phone_1["x"], phone_1["y"])
    assert "West Tower" in data["logs"][0]["explanation"]


def test_old_database_is_migrated():
    """A sim.db created before this feature (no origin columns) still works."""
    import sqlite3
    conn = sqlite3.connect("./test_sim.db")
    conn.executescript("DROP TABLE packets; CREATE TABLE packets (id INTEGER PRIMARY KEY "
                       "AUTOINCREMENT, scenario_id INTEGER, source_id INTEGER, current_node_id "
                       "INTEGER, priority TEXT, payload TEXT, status TEXT, hops INTEGER DEFAULT 0, "
                       "latency_ms INTEGER DEFAULT 0);")
    conn.close()
    db.init_db()
    cols = {r[1] for r in sqlite3.connect("./test_sim.db").execute("PRAGMA table_info(packets)")}
    assert {"origin_x", "origin_y", "origin_desc", "target_id"} <= cols


# ---------------------------------------------------------------------------
# Reverse messaging: downlink (tower -> phone) and broadcast
# ---------------------------------------------------------------------------
def _scenario2_nodes():
    state = client.get("/api/scenarios/2").json()
    return {n["label"]: n for n in state["nodes"]}


def test_downlink_reaches_isolated_phone_via_rescue_van():
    """Central sends 'help is coming' to a phone cut off by the flood: van carries it back."""
    n = _scenario2_nodes()
    east, phone_1, van = n["East Tower (Live)"], n["Flooded Phone 1"], n["Rescue Van (Drag Me)"]

    res = client.post("/api/packets/send", json={
        "scenario_id": 2, "source_id": east["id"], "target_id": phone_1["id"],
        "priority": "INFO", "payload": "Help is coming"}).json()
    pkt = res["packets"][0]
    assert pkt["status"] == "queued" and pkt["current_node_id"] == east["id"]

    client.patch(f"/api/nodes/{van['id']}", json={"x": 560, "y": 245})  # van at tower: loads it
    res = client.patch(f"/api/nodes/{van['id']}", json={"x": 200, "y": 250}).json()  # van at phone
    pkt = res["packets"][0]
    assert pkt["status"] == "delivered"
    assert pkt["current_node_id"] == phone_1["id"]
    assert "Flooded Phone 1" in res["logs"][0]["explanation"]


def test_broadcast_creates_one_packet_per_phone():
    n = _scenario2_nodes()
    east = n["East Tower (Live)"]
    phones = {v["id"] for v in n.values() if v["type"] == "phone"}

    res = client.post("/api/packets/send", json={
        "scenario_id": 2, "source_id": east["id"], "broadcast": True,
        "priority": "INFO", "payload": "Evacuate to Shelter B"}).json()
    assert {p["target_id"] for p in res["packets"]} == phones
    assert all(p["origin_desc"] for p in res["packets"])


def test_invalid_downlink_target_rejected():
    """Boundary: sending to yourself or to a node in another scenario returns 400."""
    n = _scenario2_nodes()
    phone_1 = n["Flooded Phone 1"]
    other = client.get("/api/scenarios/1").json()["nodes"][0]
    for bad in (phone_1["id"], other["id"]):
        res = client.post("/api/packets/send", json={
            "scenario_id": 2, "source_id": phone_1["id"], "target_id": bad,
            "priority": "SOS", "payload": "x"})
        assert res.status_code == 400
