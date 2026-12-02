# Data Matrix Engine (V1.0 dev)

Storage: table `data_matrix` (`project_id, screen, field, parent_fields JSON, body JSON, status`), unique on
`(project_id, screen, field)`.

- Each row describes one field of a screen: its parent fields (cascading lookups, e.g. Region → Depot → Bus),
  and in `body` the source table/API, validation, default, and notes.
- `dependency_order(project, screen)` returns a topological order of fields (load parents first) and raises a
  clear error naming the chain when a cascading cycle exists.
- Writes need `project.write`; every change is audited; an edited row returns to `draft`.
- API: `GET/POST /api/projects/{id}/matrix`; UI page "Data Matrix".

Not yet built: automatic extraction of the matrix from legacy screens (needs the browser automation adapter),
validation of the matrix against database schemas (needs database adapters), and approval workflow per screen.
