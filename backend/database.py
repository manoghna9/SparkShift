import os
import sqlite3
from datetime import datetime
from typing import List, Optional, Tuple
from .schemas import NodeModel, PacketModel, RoutingLogModel

DB_PATH = os.getenv("DB_PATH", "./sim.db")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS scenarios (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS nodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scenario_id INTEGER NOT NULL,
            label TEXT NOT NULL,
            type TEXT NOT NULL,
            x REAL NOT NULL,
            y REAL NOT NULL,
            range_radius REAL NOT NULL,
            battery INTEGER NOT NULL,
            status TEXT NOT NULL,
            buffer_capacity INTEGER NOT NULL DEFAULT 5,
            FOREIGN KEY (scenario_id) REFERENCES scenarios(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS packets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scenario_id INTEGER NOT NULL,
            source_id INTEGER NOT NULL,
            target_id INTEGER,
            current_node_id INTEGER NOT NULL,
            priority TEXT NOT NULL,
            payload TEXT NOT NULL,
            status TEXT NOT NULL,
            hops INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (scenario_id) REFERENCES scenarios(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS routing_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scenario_id INTEGER NOT NULL,
            packet_id INTEGER NOT NULL,
            timestamp TEXT NOT NULL,
            decision_type TEXT NOT NULL,
            explanation TEXT NOT NULL,
            FOREIGN KEY (scenario_id) REFERENCES scenarios(id) ON DELETE CASCADE
        );
        """
    )
    # Migrations: databases created before newer features lack some packet
    # columns. Add them in place so existing sim.db files keep working.
    packet_cols = {r["name"] for r in cur.execute("PRAGMA table_info(packets)").fetchall()}
    for col, col_type in (
        ("origin_x", "REAL"),
        ("origin_y", "REAL"),
        ("origin_desc", "TEXT"),
        ("target_id", "INTEGER"),
    ):
        if col not in packet_cols:
            cur.execute(f"ALTER TABLE packets ADD COLUMN {col} {col_type}")
    conn.commit()
    conn.close()


SEED_NODES = {
    1: [
        ("Phone A", "phone", 140, 260, 165, 95, "active", 5),
        ("Phone B", "phone", 275, 215, 165, 88, "active", 5),
        ("Phone C", "phone", 410, 260, 165, 92, "active", 5),
        ("Central Tower", "tower", 550, 230, 185, 100, "active", 20),
        ("Patrol Van 1", "mule", 330, 390, 165, 100, "active", 10),
    ],
    2: [
        ("Flooded Phone 1", "phone", 115, 250, 155, 82, "active", 5),
        ("Flooded Phone 2", "phone", 225, 290, 155, 70, "active", 5),
        ("West Tower (Down)", "tower", 175, 125, 175, 0, "offline", 20),
        ("Rescue Van (Drag Me)", "mule", 410, 265, 160, 100, "active", 10),
        ("East Tower (Live)", "tower", 645, 240, 185, 100, "active", 20),
    ],
    3: [
        ("Survivor Phone", "phone", 135, 250, 165, 85, "active", 5),
        ("Low-Bat Relay", "phone", 275, 165, 165, 2, "active", 1),
        ("Healthy Backup", "phone", 275, 335, 165, 95, "active", 5),
        ("North Tower", "tower", 435, 250, 175, 100, "active", 20),
    ],
}


def seed_scenarios() -> None:
    conn = get_conn()
    cur = conn.cursor()
    count = cur.execute("SELECT COUNT(*) FROM scenarios").fetchone()[0]
    if count > 0:
        conn.close()
        return

    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    scenarios = [
        (
            1,
            "1. Intact City Mesh",
            "Baseline multi-hop mesh where phones route SOS packets directly to an active tower.",
            now,
        ),
        (
            2,
            "2. Flood Split + Rescue Van (AirTag DTN)",
            "West Tower is offline. SOS packets queue on isolated phones until you drag the Rescue Van across the gap.",
            now,
        ),
        (
            3,
            "3. Low-Battery & Congestion Reroute",
            "Tests battery-aware path selection and buffer congestion limits.",
            now,
        ),
    ]
    cur.executemany(
        "INSERT INTO scenarios (id, name, description, created_at) VALUES (?, ?, ?, ?)",
        scenarios,
    )
    for scen_id, nodes in SEED_NODES.items():
        for n in nodes:
            cur.execute(
                """
                INSERT INTO nodes (scenario_id, label, type, x, y, range_radius, battery, status, buffer_capacity)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (scen_id, *n),
            )
    conn.commit()
    conn.close()


def reset_scenario(scenario_id: int) -> None:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM routing_logs WHERE scenario_id = ?", (scenario_id,))
    cur.execute("DELETE FROM packets WHERE scenario_id = ?", (scenario_id,))
    cur.execute("DELETE FROM nodes WHERE scenario_id = ?", (scenario_id,))
    for n in SEED_NODES.get(scenario_id, []):
        cur.execute(
            """
            INSERT INTO nodes (scenario_id, label, type, x, y, range_radius, battery, status, buffer_capacity)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (scenario_id, *n),
        )
    conn.commit()
    conn.close()


def list_scenarios() -> List[dict]:
    conn = get_conn()
    rows = conn.execute("SELECT id, name, description FROM scenarios ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_scenario_meta(scenario_id: int) -> Optional[dict]:
    conn = get_conn()
    row = conn.execute(
        "SELECT id, name, description FROM scenarios WHERE id = ?", (scenario_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_nodes(scenario_id: int) -> List[NodeModel]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM nodes WHERE scenario_id = ? ORDER BY id", (scenario_id,)
    ).fetchall()
    conn.close()
    return [NodeModel(**dict(r)) for r in rows]


def get_node_by_id(node_id: int) -> Optional[NodeModel]:
    conn = get_conn()
    row = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
    conn.close()
    return NodeModel(**dict(row)) if row else None


def create_node(
    scenario_id: int,
    label: str,
    node_type: str,
    x: float,
    y: float,
    range_radius: float,
    battery: int,
    status: str,
    buffer_capacity: int,
) -> NodeModel:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO nodes (scenario_id, label, type, x, y, range_radius, battery, status, buffer_capacity)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (scenario_id, label, node_type, x, y, range_radius, battery, status, buffer_capacity),
    )
    node_id = cur.lastrowid
    conn.commit()
    conn.close()
    return get_node_by_id(node_id)


def update_node_fields(
    node_id: int,
    x: Optional[float] = None,
    y: Optional[float] = None,
    status: Optional[str] = None,
    battery: Optional[int] = None,
) -> Optional[NodeModel]:
    node = get_node_by_id(node_id)
    if not node:
        return None
    new_x = x if x is not None else node.x
    new_y = y if y is not None else node.y
    new_status = status if status is not None else node.status
    new_battery = battery if battery is not None else node.battery
    if new_battery == 0:
        new_status = "offline"

    conn = get_conn()
    conn.execute(
        "UPDATE nodes SET x = ?, y = ?, status = ?, battery = ? WHERE id = ?",
        (new_x, new_y, new_status, new_battery, node_id),
    )
    conn.commit()
    conn.close()
    return get_node_by_id(node_id)


def get_packets(scenario_id: int) -> List[PacketModel]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM packets WHERE scenario_id = ? ORDER BY id", (scenario_id,)
    ).fetchall()
    conn.close()
    return [PacketModel(**dict(r)) for r in rows]


def insert_packet(
    scenario_id: int,
    source_id: int,
    priority: str,
    payload: str,
    status: str = "queued",
    target_id: Optional[int] = None,
    origin_x: Optional[float] = None,
    origin_y: Optional[float] = None,
    origin_desc: Optional[str] = None,
) -> PacketModel:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO packets (scenario_id, source_id, target_id, current_node_id, priority, payload,
                             status, hops, latency_ms, origin_x, origin_y, origin_desc)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
        """,
        (scenario_id, source_id, target_id, source_id, priority, payload, status,
         origin_x, origin_y, origin_desc),
    )
    pkt_id = cur.lastrowid
    conn.commit()
    row = conn.execute("SELECT * FROM packets WHERE id = ?", (pkt_id,)).fetchone()
    conn.close()
    return PacketModel(**dict(row))


def get_logs(scenario_id: int, limit: int = 30) -> List[RoutingLogModel]:
    conn = get_conn()
    rows = conn.execute(
        """
        SELECT id, packet_id, timestamp, decision_type, explanation
        FROM routing_logs
        WHERE scenario_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (scenario_id, limit),
    ).fetchall()
    conn.close()
    return [RoutingLogModel(**dict(r)) for r in rows]


def persist_simulation_step(
    scenario_id: int,
    nodes: List[NodeModel],
    packets: List[PacketModel],
    new_logs: List[RoutingLogModel],
) -> None:
    conn = get_conn()
    cur = conn.cursor()
    for n in nodes:
        status = "offline" if n.battery <= 0 else n.status
        cur.execute(
            "UPDATE nodes SET battery = ?, status = ? WHERE id = ?",
            (n.battery, status, n.id),
        )
    for p in packets:
        cur.execute(
            """
            UPDATE packets
            SET current_node_id = ?, status = ?, hops = ?, latency_ms = ?
            WHERE id = ?
            """,
            (p.current_node_id, p.status, p.hops, p.latency_ms, p.id),
        )
    ts = datetime.now().strftime("%H:%M:%S")
    for log in new_logs:
        cur.execute(
            """
            INSERT INTO routing_logs (scenario_id, packet_id, timestamp, decision_type, explanation)
            VALUES (?, ?, ?, ?, ?)
            """,
            (scenario_id, log.packet_id, ts, log.decision_type, log.explanation),
        )
    conn.commit()
    conn.close()
