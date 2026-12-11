from pydantic import BaseModel, Field
from typing import Literal, List, Optional

NodeType = Literal["phone", "mule", "tower"]
NodeStatus = Literal["active", "offline"]
PacketPriority = Literal["SOS", "INFO"]
PacketStatus = Literal["delivered", "queued", "dropped"]
DecisionType = Literal["DELIVERED", "QUEUED", "RELAYED", "DROPPED"]


class NodeModel(BaseModel):
    id: int
    scenario_id: int
    label: str
    type: NodeType
    x: float
    y: float
    range_radius: float = Field(gt=0)
    battery: int = Field(ge=0, le=100)
    status: NodeStatus = "active"
    buffer_capacity: int = Field(default=5, ge=1)
    queue_count: int = 0


class NodeCreateRequest(BaseModel):
    scenario_id: int
    label: str = Field(min_length=1, max_length=40)
    type: NodeType
    x: float = Field(ge=0, le=1200)
    y: float = Field(ge=0, le=800)
    range_radius: float = Field(default=155, gt=10, le=500)
    battery: int = Field(default=100, ge=0, le=100)
    status: NodeStatus = "active"
    buffer_capacity: int = Field(default=5, ge=1, le=50)


class NodeUpdateRequest(BaseModel):
    x: Optional[float] = Field(default=None, ge=0, le=1200)
    y: Optional[float] = Field(default=None, ge=0, le=800)
    status: Optional[NodeStatus] = None
    battery: Optional[int] = Field(default=None, ge=0, le=100)


class PacketCreateRequest(BaseModel):
    scenario_id: int
    source_id: int
    target_id: Optional[int] = None  # None = any active tower (uplink) or broadcast
    broadcast: bool = False
    priority: PacketPriority = "SOS"
    payload: str = Field(min_length=1, max_length=256)


class PacketModel(BaseModel):
    id: int
    scenario_id: int
    source_id: int
    target_id: Optional[int] = None
    current_node_id: int
    priority: PacketPriority
    payload: str
    status: PacketStatus
    hops: int = 0
    latency_ms: int = 0
    # Where the packet was sent from (snapshot at send time) and a
    # landmark-relative description of that spot, for rescuers.
    origin_x: Optional[float] = None
    origin_y: Optional[float] = None
    origin_desc: Optional[str] = None


class RoutingLogModel(BaseModel):
    id: Optional[int] = None
    packet_id: int
    timestamp: Optional[str] = None
    decision_type: DecisionType
    explanation: str


class SimulationMetrics(BaseModel):
    total_packets: int
    delivered_count: int
    queued_count: int
    dropped_count: int
    delivery_rate_pct: float
    avg_latency_ms: float
    disconnected_nodes: int


class SimulationStateResponse(BaseModel):
    scenario_id: int
    scenario_name: str
    scenario_description: str
    nodes: List[NodeModel]
    links: List[dict]
    packets: List[PacketModel]
    logs: List[RoutingLogModel]
    metrics: SimulationMetrics
