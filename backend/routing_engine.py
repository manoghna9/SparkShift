import math
import networkx as nx
from typing import Dict, List, Tuple
from .location import px_to_m
from .schemas import NodeModel, PacketModel, RoutingLogModel


class RoutingEngine:
    """
    Hybrid Mesh + Delay-Tolerant Networking (DTN) Routing Engine.
    - Uses NetworkX shortest-path routing when a live path to a Tower exists.
    - Falls back to AirTag-style Store-and-Forward (Data Mule carry-and-forward)
      when disasters isolate nodes from internet gateways.
    """

    @staticmethod
    def _origin_note(pkt: PacketModel) -> str:
        """Tell the receiving side where the sender was when the packet was sent."""
        if not pkt.origin_desc:
            return ""
        return f" Sender location: {pkt.origin_desc}."

    def build_topology(self, nodes: List[NodeModel]) -> Tuple[nx.Graph, List[dict]]:
        G = nx.Graph()
        links: List[dict] = []

        active_nodes = [n for n in nodes if n.status == "active" and n.battery > 0]
        for n in active_nodes:
            G.add_node(n.id, type=n.type, battery=n.battery, label=n.label)

        for i in range(len(active_nodes)):
            for j in range(i + 1, len(active_nodes)):
                u = active_nodes[i]
                v = active_nodes[j]
                dist = math.hypot(u.x - v.x, u.y - v.y)
                effective_range = min(u.range_radius, v.range_radius)

                if dist <= effective_range:
                    latency_ms = max(5, int(dist * 0.25))
                    loss_pct = round(min(30.0, (dist / effective_range) * 12.0), 1)
                    # Weight favors low latency and penalizes critically low battery relays
                    min_bat = min(u.battery, v.battery)
                    battery_penalty = 50 if min_bat <= 10 else (100 - min_bat) * 0.15
                    weight = latency_ms + battery_penalty

                    G.add_edge(
                        u.id,
                        v.id,
                        latency_ms=latency_ms,
                        packet_loss=loss_pct,
                        weight=weight,
                    )
                    links.append(
                        {
                            "source": u.id,
                            "target": v.id,
                            "latency_ms": latency_ms,
                            "packet_loss": loss_pct,
                            "distance_m": px_to_m(dist),
                        }
                    )

        return G, links

    def step_simulation(
        self, nodes: List[NodeModel], packets: List[PacketModel]
    ) -> Tuple[List[NodeModel], List[PacketModel], List[RoutingLogModel], List[dict]]:
        G, links = self.build_topology(nodes)
        node_map: Dict[int, NodeModel] = {n.id: n for n in nodes}
        logs: List[RoutingLogModel] = []

        # Track queued packets per node to enforce buffer capacity
        queue_counts: Dict[int, int] = {n.id: 0 for n in nodes}
        for p in packets:
            if p.status == "queued" and p.current_node_id in queue_counts:
                queue_counts[p.current_node_id] += 1

        active_towers = [
            n.id for n in nodes if n.type == "tower" and n.status == "active" and n.battery > 0
        ]

        # Priority scheduling: SOS packets are routed before INFO packets
        priority_rank = {"SOS": 0, "INFO": 1}
        queued_packets = sorted(
            [p for p in packets if p.status == "queued"],
            key=lambda p: (priority_rank.get(p.priority, 2), p.id),
        )

        for pkt in queued_packets:
            curr = node_map.get(pkt.current_node_id)

            # 1. Check if current holder failed or ran out of power
            if not curr or curr.status != "active" or curr.battery <= 0:
                pkt.status = "dropped"
                holder_name = curr.label if curr else f"Node {pkt.current_node_id}"
                logs.append(
                    RoutingLogModel(
                        packet_id=pkt.id,
                        decision_type="DROPPED",
                        explanation=f"Packet #{pkt.id} ({pkt.priority}) dropped: '{holder_name}' went offline or depleted battery.",
                    )
                )
                continue

            # 2. Already sitting on an active tower
            if curr.type == "tower":
                pkt.status = "delivered"
                queue_counts[curr.id] = max(0, queue_counts[curr.id] - 1)
                logs.append(
                    RoutingLogModel(
                        packet_id=pkt.id,
                        decision_type="DELIVERED",
                        explanation=(
                            f"Packet #{pkt.id} ({pkt.priority}) reached gateway '{curr.label}'."
                            + self._origin_note(pkt)
                        ),
                    )
                )
                continue

            # 3. Attempt direct mesh routing to nearest active tower
            best_path = None
            best_weight = float("inf")
            for tower_id in active_towers:
                if curr.id in G and tower_id in G and nx.has_path(G, curr.id, tower_id):
                    path = nx.shortest_path(G, curr.id, tower_id, weight="weight")
                    path_weight = sum(
                        G[path[k]][path[k + 1]]["weight"] for k in range(len(path) - 1)
                    )
                    if path_weight < best_weight:
                        best_weight = path_weight
                        best_path = path

            if best_path:
                hops = len(best_path) - 1
                added_latency = sum(
                    G[best_path[k]][best_path[k + 1]]["latency_ms"] for k in range(hops)
                )
                # Deduct 1% battery per transmission hop (towers have grid backup)
                for hop_node_id in best_path[:-1]:
                    hop_node = node_map[hop_node_id]
                    if hop_node.type != "tower":
                        hop_node.battery = max(0, hop_node.battery - 1)
                        if hop_node.battery == 0:
                            hop_node.status = "offline"

                queue_counts[curr.id] = max(0, queue_counts[curr.id] - 1)
                pkt.current_node_id = best_path[-1]
                pkt.hops += hops
                pkt.latency_ms += added_latency
                pkt.status = "delivered"

                route_str = " -> ".join(node_map[nid].label for nid in best_path)
                logs.append(
                    RoutingLogModel(
                        packet_id=pkt.id,
                        decision_type="DELIVERED",
                        explanation=(
                            f"Packet #{pkt.id} ({pkt.priority}) delivered in {hops} hop(s) "
                            f"({added_latency}ms) via [{route_str}]."
                            + self._origin_note(pkt)
                        ),
                    )
                )
                continue

            # 4. No path to any tower -> AirTag DTN Store-and-Forward fallback
            # Check if a mobile Data Mule is within range to carry the packet
            mule_transferred = False
            if curr.id in G and curr.type != "mule":
                neighbor_mules = [
                    node_map[nbr]
                    for nbr in G.neighbors(curr.id)
                    if node_map[nbr].type == "mule"
                    and queue_counts[nbr] < node_map[nbr].buffer_capacity
                ]
                if neighbor_mules:
                    mule = neighbor_mules[0]
                    hop_lat = G[curr.id][mule.id]["latency_ms"]
                    curr.battery = max(0, curr.battery - 1)
                    if curr.battery == 0:
                        curr.status = "offline"

                    queue_counts[curr.id] = max(0, queue_counts[curr.id] - 1)
                    queue_counts[mule.id] += 1
                    pkt.current_node_id = mule.id
                    pkt.hops += 1
                    pkt.latency_ms += hop_lat
                    mule_transferred = True

                    logs.append(
                        RoutingLogModel(
                            packet_id=pkt.id,
                            decision_type="RELAYED",
                            explanation=(
                                f"All towers unreachable from '{curr.label}'. AirTag DTN relayed "
                                f"{pkt.priority} Packet #{pkt.id} onto mobile '{mule.label}' for carry-and-forward."
                            ),
                        )
                    )

            if not mule_transferred:
                logs.append(
                    RoutingLogModel(
                        packet_id=pkt.id,
                        decision_type="QUEUED",
                        explanation=(
                            f"Network partitioned: Packet #{pkt.id} ({pkt.priority}) held in '{curr.label}' "
                            f"buffer ({queue_counts[curr.id]}/{curr.buffer_capacity}). Waiting for mobile relay or tower."
                        ),
                    )
                )

        # Refresh queue counts on nodes and rebuild links in case battery hit 0
        final_G, final_links = self.build_topology(nodes)
        for n in nodes:
            n.queue_count = sum(
                1 for p in packets if p.status == "queued" and p.current_node_id == n.id
            )

        return nodes, packets, logs, final_links
