# ResilientMesh — Disaster-Resilient Emergency Communication Simulator

**Team:** Prabhanjan, Manoghna, Manan  
**Challenge:** Challenge 04 — Disaster-Resilient Emergency Communication Simulator  
**Aligned UN SDGs:** SDG 9 (Industry, Innovation & Infrastructure) & SDG 11 (Sustainable Cities & Communities)

---

## 1. Project Summary
During floods, storms, and earthquakes, cellular towers and internet backhaul often fail right when emergency traffic spikes. **ResilientMesh** is an interactive full-stack network topology simulator that models **hybrid short-range mesh routing** paired with **AirTag-style Delay-Tolerant Networking (DTN Store-and-Forward)** via mobile data mules (rescue vans, boats, or drones).

### Key Capabilities
- **Bidirectional Emergency Routing:** Supports citizen-to-tower `SOS`/`INFO` uplinks, tower-to-phone targeted alerts, and network-wide evacuation broadcasts.
- **AirTag-Style Store-and-Forward (DTN):** When towers go offline and partition the network, packets queue locally on phones (`SOS` preempts `INFO`) until a mobile Data Mule enters range and carries them across the dead zone.
- **Relative Tower Positioning:** Upon SOS delivery, computes the victim's last known displacement vector $(\Delta x, \Delta y)$ and distance relative to the receiving tower for rescue triage.
- **Live Telemetry & Explainability:** Real-time metrics (delivery rate, latency, queued packets, isolated nodes) alongside plain-English logs explaining every routing decision.

---

## 2. Technology Stack
- **Frontend:** HTML5 Canvas, CSS3, Vanilla JavaScript
- **Backend API:** Python 3, FastAPI, Uvicorn, Pydantic
- **Simulation Engine:** `NetworkX` (weighted shortest-path graph routing + DTN queue scheduler)
- **Database Persistence:** SQLite (`sim.db`)
- **Testing:** `pytest`, FastAPI `TestClient`

---

## 3. Prerequisites & Local Setup

### Prerequisites
- Python 3.10+
- Git

### Installation & Run Commands
```bash
# 1. Clone the repository
git clone [https://github.com/manoghna9/SparkShift.git](https://github.com/manoghna9/SparkShift.git)
cd SparkShift

# 2. Create and activate virtual environment
python -m venv venv
# Windows (Git Bash):
source venv/Scripts/activate
# Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# macOS / Linux:
source venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment variables (optional; defaults to ./sim.db on port 8000)
cp .env.example .env

# 5. Start the full-stack application
uvicorn backend.main:app --reload --port 8000
