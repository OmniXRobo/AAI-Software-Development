# Transport management demonstration

The demonstration (completion prompt section 40) is built by AAI's own agents from a seed. The seed is part of
AAI; the application is produced only when the delivery pipeline runs with a real local model. Nothing here is
pre-built or simulated, and every record is synthetic.

## Create it

```bat
cd %USERPROFILE%\AAI_Software_Factory
runtime\venv\Scripts\python.exe -m aai --home home demo transport --technology "Java 17"
```

Add `--start` to start the delivery pipeline straight away (the local model must be running). Without it, open
the **Transport Demo** project in AAI and start the pipeline from the **Delivery Pipeline** page.

## What the seed creates

| Item | Content |
|---|---|
| Project | "Transport Demo", with the chosen technology |
| `docs/aai/REQUIREMENTS.md` | 19 modules: transport dashboard, driver profiles, qualifications, examinations, medical eligibility, working hours, rankings, bus profiles, configuration, maintenance, spare parts, inventory, warehouses, procurement, trip creation, approvals, recording, reports, offline maps. Access rules (groups, screens, records), integration (REST API, outbox events, three schemas) and quality requirements |
| Business rules | 12 drafts, BR-DRV-01 to BR-PRC-01: medical validity, qualification, exam pass mark, working-hour limits, bus availability, overdue maintenance, duplicate trip prevention, concurrent assignment prevention, second approval, additional authentication, reorder, finance threshold. A business analyst approves them on the **Business Rules** page |
| Data matrix | Trip creation (depot → route → departure → bus → driver) and work orders (bus → part → warehouse) as cascading dropdowns with the rules each field applies |
| Synthetic data | `docs/aai/demo_data/`: 30 drivers (every seventh with an expired medical), 24 buses (some in maintenance or overdue), 5 spare parts, inventory with items below minimum, 2 warehouses. Deterministic, Arabic and English names |
| Offline map layer | "Transport demo network": 3 depots, 2 warehouses, 2 workshops and 2 trip routes in the UAE, attributed as synthetic data with approximate locations |

## Running the demonstration end to end

1. Approve the business rules (business analyst or product owner).
2. Start the pipeline; answer the technology question if asked; approve the stage documents as they arrive.
3. The agents write the code, tests and documentation in the workspace; builds and tests run on the PC.
4. Run the security scan from **Security Testing**; findings become defects and fix tasks.
5. Change a trip's status on **Offline Maps and GIS** (planned → approved → in progress → arrived) and generate
   the "map" report.
6. Hold a stand-up for the project from **AI Stand-Up Meetings**: it uses the recorded history of these agents.

## Status

The seed is tested (`tests/test_demo.py`). The demonstration application has not been generated, because that
needs a real local model; see the traceability matrix row C-40.
