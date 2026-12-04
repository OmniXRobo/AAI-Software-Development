# Enterprise server mode: PostgreSQL, record-level access, messaging and DB2

## PostgreSQL storage

A local PC keeps SQLite. On a server, AAI can keep its own data in PostgreSQL 12 or later (ICU support is needed
for case-insensitive user names, which every standard PostgreSQL build has).

`config/aai.json`:

```json
"deployment_mode": "enterprise_server",
"storage": {
  "backend": "postgresql",
  "postgresql": {"host": "pg01.company.local", "port": 5432, "dbname": "aai", "user": "aai",
                 "password_env": "AAI_DATABASE_PASSWORD", "sslmode": "require", "schema": null}
}
```

- The password is never written to the configuration file. Set it in the environment variable named by
  `password_env` for the AAI service account.
- The database user needs to create tables in its schema the first time (migrations run on start) and the
  `CREATE COLLATION` right for the case-insensitive `nocase` collation; after that, normal read/write rights.
- Backups use `pg_dump` (custom format) and need the PostgreSQL client tools on the AAI server; restore with
  `pg_restore`. The acceptance utility reads the dump back with `pg_restore` and compares the project count.
- The code index uses PostgreSQL full-text search (`tsvector` with a GIN index) instead of SQLite FTS5.
- Verified: the full automated suite (202 passed, 1 skipped) runs with AAI's storage on PostgreSQL 16
  (`AAI_TEST_POSTGRES="host=... port=... user=... dbname=..." pytest`; each test gets its own schema). Not
  verified: 80 concurrent users; this needs a load test on the organisation's server.

## Record-level and field-level access

Role permissions decide what a user may do; project assignment decides which projects; access policies decide
which records inside a project a user sees and which fields are hidden. Configure them on **Roles and Permissions →
Record-level and field-level access** (needs `users.manage`).

A policy has records (tasks, approvals, defects, support tickets, change requests or projects), the roles it applies
to, an optional condition and optional hidden fields. A condition value can be a fixed value, a list of values, or
the signed-in user's `$user.username`, `$user.department` or `$user.groups`.

Examples:

| Requirement | Policy |
|---|---|
| A QA engineer sees only the defects of their depot | defects, role qa_engineer, `group_name = $user.groups` |
| A QA engineer also sees defects they raised | defects, role qa_engineer, `created_by = $user.username` |
| Support engineers do not see customer contact details | support tickets, role support_engineer, hide `contact` |
| Support engineers see only their department's projects | projects, role support_engineer, `department = $user.department` |

Rules: a user sees a record when any policy for their roles matches; users with no policy for a resource keep the
project-level behaviour; administrators are never restricted. A record the user may not see answers "not found",
so its existence is not revealed. Every policy change and every refused request for a single record is audited.

Users get a department and groups on the Users page. Directory users (Active Directory / LDAP, OpenID Connect) get
their groups from the directory at every sign-in (`CN=Depot A,OU=...` becomes `Depot A`).

Applications built by AAI get the same idea through the requirements: record-level access is part of the stories
and test cases, and the technology form records the sign-in method.

## Message broker and Red Hat Fuse

Connection kind `message_broker` (Integration Manager):

- **STOMP** (ActiveMQ Classic, ActiveMQ Artemis, Red Hat AMQ 7): host, port (61613), user (password in the secret
  store), TLS, and the destination patterns agents may use (`/queue/TRIP.*`). Enable the STOMP connector on the
  broker if it is off.
- **Jolokia** (Fuse, Karaf, Artemis, ActiveMQ management): the Jolokia URL. Read only: route list with state and
  exchange counters, queue depths.

Agent tools: `camel_routes`, `mq_queue_stats`, `mq_send` (only when the connection allows sending, never on
production), `mq_receive` (consumes messages, so not on production). The Messaging Integration Testing Agent uses
them to test an integration end to end. Every send and receive is audited; message bodies are redacted before a
model sees them.

Verified against a STOMP broker test double over a real socket and a Jolokia test double. Starting a real ActiveMQ
broker was not possible in the build environment, so a run against the organisation's broker is still needed.

## IBM DB2

Database connections now include `db2` (default port 50000): DB2 for LUW directly, DB2 for z/OS and IBM i through
DB2 Connect. The Windows package includes the `ibm_db` wheel, which carries the IBM CLI driver, so no DB2 client
is installed on the PC. DB2 has no session read-only switch: use a read-only login (as for SQL Server). Tables and
columns come from `SYSCAT`. Verified against a driver test double only.
