import networkx as nx
from fastapi import APIRouter, HTTPException
from . import database as db
from .location import describe_location
from .routing_engine import RoutingEngine
from .schemas import (
    NodeCreateRequest,
    NodeUpdateRequest,
    PacketCreateRequest,
    RoutingLogModel,
    SimulationMetrics,
    SimulationStateResponse,
)

router = APIRouter(prefix="/api")
engine = RoutingEngine()


def _build_state_response(scenario_id: int) -> SimulationStateResponse:
    meta = db.get_scenario_meta(scenario_id)
    if not meta:
        raise HTTPException(status_code=404, detail=f"Scenario {scenario_id} not found.")

    nodes = db.get_nodes(scenario_id)
    packets = db.get_packets(scenario_id)
    logs = db.get_logs(scenario_id)
    G, links = engine.build_topology(nodes)

    for n in nodes:
        n.queue_count = sum(
            1 for p in packets if p.status == "queued" and p.current_node_id == n.id
        )

    # Calculate disconnected active non-tower nodes
    active_towers = [
        n.id for n in nodes if n.type == "tower" and n.status == "active" and n.battery > 0
    ]
    disconnected = 0
    for n in nodes:
        if n.type != "tower" and n.status == "active" and n.battery > 0:
            reachable = any(
                n.id in G and t in G and nx.has_path(G, n.id, t) for t in active_towers
            )
            if not reachable:
                disconnected += 1

    total = len(packets)
    delivered = sum(1 for p in packets if p.status == "delivered")
    queued = sum(1 for p in packets if p.status == "queued")
    dropped = sum(1 for p in packets if p.status == "dropped")
    deliv_rate = round((delivered / total) * 100, 1) if total > 0 else 0.0
    delivered_pkts = [p for p in packets if p.status == "delivered"]
    avg_lat = (
        round(sum(p.latency_ms for p in delivered_pkts) / len(delivered_pkts), 1)
        if delivered_pkts
        else 0.0
    )

    metrics = SimulationMetrics(
        total_packets=total,
        delivered_count=delivered,
        queued_count=queued,
        dropped_count=dropped,
        delivery_rate_pct=deliv_rate,
        avg_latency_ms=avg_lat,
        disconnected_nodes=disconnected,
    )

    return SimulationStateResponse(
        scenario_id=meta["id"],
        scenario_name=meta["name"],
        scenario_description=meta["description"],
        nodes=nodes,
        links=links,
        packets=packets,
        logs=logs,
        metrics=metrics,
    )


def _run_and_persist_step(scenario_id: int) -> SimulationStateResponse:
    nodes = db.get_nodes(scenario_id)
    packets = db.get_packets(scenario_id)
    updated_nodes, updated_packets, new_logs, _ = engine.step_simulation(nodes, packets)
    db.persist_simulation_step(scenario_id, updated_nodes, updated_packets, new_logs)
    return _build_state_response(scenario_id)


@router.get("/scenarios")
def get_scenarios():
    return db.list_scenarios()


@router.get("/scenarios/{scenario_id}", response_model=SimulationStateResponse)
def get_scenario_state(scenario_id: int):
    return _build_state_response(scenario_id)


@router.post("/scenarios/{scenario_id}/reset", response_model=SimulationStateResponse)
def reset_scenario(scenario_id: int):
    if not db.get_scenario_meta(scenario_id):
        raise HTTPException(status_code=404, detail="Scenario not found.")
    db.reset_scenario(scenario_id)
    return _build_state_response(scenario_id)


@router.post("/nodes", response_model=SimulationStateResponse)
def add_node(req: NodeCreateRequest):
    if not db.get_scenario_meta(req.scenario_id):
        raise HTTPException(status_code=404, detail="Scenario not found.")
    db.create_node(
        scenario_id=req.scenario_id,
        label=req.label,
        node_type=req.type,
        x=req.x,
        y=req.y,
        range_radius=req.range_radius,
        battery=req.battery,
        status=req.status,
        buffer_capacity=req.buffer_capacity,
    )
    return _run_and_persist_step(req.scenario_id)


@router.patch("/nodes/{node_id}", response_model=SimulationStateResponse)
def update_node(node_id: int, req: NodeUpdateRequest):
    updated = db.update_node_fields(
        node_id=node_id,
        x=req.x,
        y=req.y,
        status=req.status,
        battery=req.battery,
    )
    if not updated:
        raise HTTPException(status_code=404, detail=f"Node {node_id} not found.")
    # Moving a node or toggling a tower automatically triggers a DTN routing evaluation
    return _run_and_persist_step(updated.scenario_id)


@router.post("/packets/send", response_model=SimulationStateResponse)
def send_packet(req: PacketCreateRequest):
    source = db.get_node_by_id(req.source_id)
    if not source or source.scenario_id != req.scenario_id:
        raise HTTPException(status_code=400, detail="Invalid source node for this scenario.")
    if source.status != "active" or source.battery <= 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot transmit: '{source.label}' is offline or out of battery.",
        )

    existing_packets = db.get_packets(req.scenario_id)
    current_queue = sum(
        1 for p in existing_packets if p.status == "queued" and p.current_node_id == source.id
    )

    # Snapshot where the sender is right now, relative to known landmarks,
    # so rescuers can find them even if the device later moves or dies.
    origin = {
        "origin_x": source.x,
        "origin_y": source.y,
        "origin_desc": describe_location(
            source.x, source.y, db.get_nodes(req.scenario_id), exclude_id=source.id
        ),
    }

    # Mode A: Broadcast to all citizen phones in the scenario
    if req.broadcast:
        all_nodes = db.get_nodes(req.scenario_id)
        target_phones = [n for n in all_nodes if n.type == "phone" and n.id != source.id]
        if not target_phones:
            raise HTTPException(status_code=400, detail="No recipient phones available in scenario.")

        for idx, phone in enumerate(target_phones):
            if current_queue + idx >= source.buffer_capacity:
                pkt = db.insert_packet(
                    req.scenario_id,
                    req.source_id,
                    req.priority,
                    req.payload,
                    status="dropped",
                    target_id=phone.id,
                    **origin,
                )
                drop_log = RoutingLogModel(
                    packet_id=pkt.id,
                    decision_type="DROPPED",
                    explanation=f"Congestion drop: '{source.label}' buffer full during broadcast to '{phone.label}'.",
                )
                db.persist_simulation_step(req.scenario_id, [], [], [drop_log])
            else:
                db.insert_packet(
                    req.scenario_id,
                    req.source_id,
                    req.priority,
                    req.payload,
                    status="queued",
                    target_id=phone.id,
                    **origin,
                )
        return _run_and_persist_step(req.scenario_id)

    # Mode B: Targeted downlink to a specific node OR standard uplink to any active tower
    if req.target_id is not None:
        target = db.get_node_by_id(req.target_id)
        if not target or target.scenario_id != req.scenario_id or target.id == source.id:
            raise HTTPException(status_code=400, detail="Invalid destination node selected.")

    if current_queue >= source.buffer_capacity:
        pkt = db.insert_packet(
            req.scenario_id,
            req.source_id,
            req.priority,
            req.payload,
            status="dropped",
            target_id=req.target_id,
            **origin,
        )
        drop_log = RoutingLogModel(
            packet_id=pkt.id,
            decision_type="DROPPED",
            explanation=(
                f"Congestion drop: '{source.label}' buffer full "
                f"({current_queue}/{source.buffer_capacity} packets)."
            ),
        )
        db.persist_simulation_step(req.scenario_id, [], [], [drop_log])
        return _build_state_response(req.scenario_id)

    db.insert_packet(
        req.scenario_id,
        req.source_id,
        req.priority,
        req.payload,
        status="queued",
        target_id=req.target_id,
        **origin,
    )
    return _run_and_persist_step(req.scenario_id)


@router.post("/simulate/step/{scenario_id}", response_model=SimulationStateResponse)
def step_simulation(scenario_id: int):
    if not db.get_scenario_meta(scenario_id):
        raise HTTPException(status_code=404, detail="Scenario not found.")
    return _run_and_persist_step(scenario_id)
