"""SQLite storage for local PC mode.

One file, WAL journal, numbered migrations. All access goes through ``Database`` so a
PostgreSQL implementation can replace it in enterprise server mode without touching callers
(the SQL used here is deliberately portable apart from FTS5, which is isolated in
``aai.knowledge.indexer``).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def loads(text: str | None, default: Any = None) -> Any:
    if text in (None, ""):
        return default
    return json.loads(text)


MIGRATIONS: list[str] = [
    # 1: platform core
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display_name TEXT NOT NULL,
        email TEXT,
        password_hash TEXT NOT NULL,
        roles TEXT NOT NULL DEFAULT '[]',
        projects TEXT NOT NULL DEFAULT '[]',
        department TEXT,
        active INTEGER NOT NULL DEFAULT 1,
        failed_logins INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT,
        must_change_password INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_login_at TEXT
    );
    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        csrf_token TEXT NOT NULL
    );
    CREATE TABLE audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        actor TEXT NOT NULL,
        actor_type TEXT NOT NULL,
        project_id INTEGER,
        action TEXT NOT NULL,
        target TEXT,
        result TEXT NOT NULL,
        details TEXT NOT NULL DEFAULT '{}',
        prev_hash TEXT NOT NULL,
        hash TEXT NOT NULL
    );
    CREATE TABLE projects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        description TEXT NOT NULL DEFAULT '',
        scenario TEXT NOT NULL DEFAULT 'new_application',
        technology TEXT NOT NULL DEFAULT '{}',
        automation_mode TEXT NOT NULL DEFAULT 'semi_automatic',
        source_path TEXT,
        status TEXT NOT NULL DEFAULT 'active',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        parent_id INTEGER REFERENCES tasks(id),
        title TEXT NOT NULL,
        instructions TEXT NOT NULL DEFAULT '',
        agent_id TEXT NOT NULL,
        stage TEXT NOT NULL DEFAULT 'development',
        status TEXT NOT NULL DEFAULT 'queued',
        priority INTEGER NOT NULL DEFAULT 5,
        depends_on TEXT NOT NULL DEFAULT '[]',
        verify_commands TEXT NOT NULL DEFAULT '[]',
        requires_approval INTEGER NOT NULL DEFAULT 0,
        approval_id INTEGER,
        result TEXT,
        error TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 2,
        model_used TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        heartbeat_at TEXT,
        worker TEXT
    );
    CREATE INDEX tasks_status ON tasks(status, priority);
    CREATE TABLE task_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id INTEGER NOT NULL REFERENCES tasks(id),
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX task_events_task ON task_events(task_id, id);
    CREATE TABLE checkpoints (
        task_id INTEGER PRIMARY KEY REFERENCES tasks(id),
        step INTEGER NOT NULL,
        state TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE approvals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        task_id INTEGER REFERENCES tasks(id),
        stage TEXT NOT NULL,
        title TEXT NOT NULL,
        artifact_ref TEXT NOT NULL,
        artifact_hash TEXT NOT NULL,
        policy TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'pending',
        requested_by TEXT NOT NULL,
        requested_at TEXT NOT NULL,
        decided_at TEXT
    );
    CREATE TABLE approval_decisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        approval_id INTEGER NOT NULL REFERENCES approvals(id),
        user_id INTEGER NOT NULL REFERENCES users(id),
        username TEXT NOT NULL,
        role TEXT NOT NULL,
        decision TEXT NOT NULL,
        comment TEXT NOT NULL DEFAULT '',
        artifact_hash TEXT NOT NULL,
        ts TEXT NOT NULL,
        UNIQUE(approval_id, user_id)
    );
    CREATE TABLE llm_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        model_id TEXT NOT NULL,
        endpoint_id TEXT NOT NULL,
        purpose TEXT NOT NULL,
        prompt_tokens INTEGER NOT NULL DEFAULT 0,
        completion_tokens INTEGER NOT NULL DEFAULT 0,
        latency_ms INTEGER NOT NULL DEFAULT 0,
        ok INTEGER NOT NULL,
        error TEXT
    );
    """,
    # 2: knowledge engine
    """
    CREATE TABLE code_files (
        project_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        language TEXT NOT NULL,
        size INTEGER NOT NULL,
        lines INTEGER NOT NULL,
        indexed_at TEXT NOT NULL,
        PRIMARY KEY (project_id, path)
    );
    CREATE TABLE symbols (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        line INTEGER NOT NULL,
        signature TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX symbols_name ON symbols(project_id, name);
    CREATE INDEX symbols_path ON symbols(project_id, path);
    CREATE TABLE file_refs (
        project_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        ref TEXT NOT NULL
    );
    CREATE INDEX file_refs_path ON file_refs(project_id, path);
    CREATE INDEX file_refs_ref ON file_refs(project_id, ref);
    CREATE VIRTUAL TABLE code_fts USING fts5(project_id UNINDEXED, path, content, tokenize='unicode61');
    CREATE TABLE embeddings (
        project_id INTEGER NOT NULL,
        path TEXT NOT NULL,
        chunk INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        model TEXT NOT NULL,
        vector TEXT NOT NULL,
        PRIMARY KEY (project_id, path, chunk)
    );
    CREATE TABLE business_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        rule_key TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        name TEXT NOT NULL,
        description TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '{}',
        source TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'draft',
        owner TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(project_id, rule_key, version)
    );
    CREATE TABLE data_matrix (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        screen TEXT NOT NULL,
        field TEXT NOT NULL,
        parent_fields TEXT NOT NULL DEFAULT '[]',
        body TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'draft',
        created_at TEXT NOT NULL,
        UNIQUE(project_id, screen, field)
    );
    CREATE TABLE decisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        ts TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        author TEXT NOT NULL
    );
    """,
    # 3: system state (kill switch, scheduler)
    """
    CREATE TABLE system_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        name TEXT NOT NULL,
        interval_minutes INTEGER NOT NULL,
        task_template TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        next_run_at TEXT NOT NULL,
        last_run_at TEXT,
        created_by TEXT NOT NULL
    );
    """,
    # 4: FTS rows addressed by rowid (fast re-index of changed files); embeddings by path index
    """
    ALTER TABLE code_files ADD COLUMN fts_rowid INTEGER;
    CREATE INDEX embeddings_path ON embeddings(project_id, path);
    """,
    # 5: scheduler bookkeeping (no overlapping runs; last outcome) and adapter connections
    """
    ALTER TABLE schedules ADD COLUMN last_task_id INTEGER;
    ALTER TABLE schedules ADD COLUMN created_at TEXT;
    CREATE TABLE connections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER REFERENCES projects(id),
        kind TEXT NOT NULL,
        name TEXT NOT NULL,
        config TEXT NOT NULL DEFAULT '{}',
        secret_ref TEXT,
        enabled INTEGER NOT NULL DEFAULT 1,
        last_test_at TEXT,
        last_test_ok INTEGER,
        last_test_message TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(kind, name)
    );
    """,
    # 6: lifecycle pipelines and change requests
    """
    CREATE TABLE pipelines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        template TEXT NOT NULL,
        title TEXT NOT NULL,
        request TEXT NOT NULL,
        status TEXT NOT NULL,
        context TEXT NOT NULL DEFAULT '{}',
        cycle INTEGER NOT NULL DEFAULT 1,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE pipeline_stages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pipeline_id INTEGER NOT NULL REFERENCES pipelines(id),
        seq INTEGER NOT NULL,
        key TEXT NOT NULL,
        type TEXT NOT NULL,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        task_id INTEGER,
        approval_id INTEGER,
        message TEXT,
        evidence TEXT NOT NULL DEFAULT '{}',
        attempts INTEGER NOT NULL DEFAULT 0,
        started_at TEXT,
        finished_at TEXT,
        UNIQUE(pipeline_id, key)
    );
    CREATE TABLE change_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        pipeline_id INTEGER REFERENCES pipelines(id),
        title TEXT NOT NULL,
        prompt TEXT NOT NULL,
        status TEXT NOT NULL,
        impact_task_id INTEGER,
        approval_id INTEGER,
        cycle INTEGER,
        message TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    # 7: production support assistant (documentation-grounded chat, public widget channels, tickets)
    """
    CREATE TABLE support_channels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        allowed_origins TEXT NOT NULL DEFAULT '[]',
        enabled INTEGER NOT NULL DEFAULT 1,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE support_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        channel_id INTEGER REFERENCES support_channels(id),
        visitor TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE support_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL REFERENCES support_conversations(id),
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        sources TEXT NOT NULL DEFAULT '[]',
        answered INTEGER,
        ts TEXT NOT NULL
    );
    CREATE INDEX idx_support_messages_conv ON support_messages(conversation_id);
    CREATE TABLE support_tickets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        conversation_id INTEGER REFERENCES support_conversations(id),
        summary TEXT NOT NULL,
        contact TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        change_request_id INTEGER,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    # 8: agent identities, sprints, stand-up meetings, action items, blockers, notifications
    """
    CREATE TABLE agent_identities (
        agent_id TEXT PRIMARY KEY,
        display_name TEXT NOT NULL,
        role_title TEXT NOT NULL DEFAULT '',
        department TEXT NOT NULL DEFAULT '',
        specialization TEXT NOT NULL DEFAULT '',
        icon TEXT NOT NULL DEFAULT '',
        avatar TEXT,
        voice_id TEXT,
        gender TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT 'auto',
        speaking_rate REAL NOT NULL DEFAULT 1.0,
        speaking_style TEXT NOT NULL DEFAULT '',
        preferences TEXT NOT NULL DEFAULT '',
        updated_by TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE sprints (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        name TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        start_date TEXT NOT NULL,
        end_date TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE meetings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER REFERENCES projects(id),
        sprint_id INTEGER REFERENCES sprints(id),
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        organizer TEXT NOT NULL,
        status TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT 'en',
        previous_meeting_id INTEGER,
        period_start TEXT,
        period_end TEXT NOT NULL,
        participants TEXT NOT NULL DEFAULT '[]',
        human_participants TEXT NOT NULL DEFAULT '[]',
        agenda TEXT NOT NULL DEFAULT '[]',
        cursor INTEGER NOT NULL DEFAULT 0,
        summary TEXT NOT NULL DEFAULT '{}',
        minutes_status TEXT NOT NULL DEFAULT 'none',
        minutes_approved_by TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        ended_at TEXT,
        paused_seconds INTEGER NOT NULL DEFAULT 0,
        paused_at TEXT
    );
    CREATE INDEX idx_meetings_project ON meetings(project_id, id);
    CREATE TABLE meeting_turns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        meeting_id INTEGER NOT NULL REFERENCES meetings(id),
        speaker_type TEXT NOT NULL,
        speaker_id TEXT NOT NULL,
        speaker_name TEXT NOT NULL,
        topic TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT 'en',
        evidence TEXT NOT NULL DEFAULT '[]',
        ts TEXT NOT NULL
    );
    CREATE INDEX idx_turns_meeting ON meeting_turns(meeting_id, id);
    CREATE TABLE action_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER REFERENCES projects(id),
        meeting_id INTEGER REFERENCES meetings(id),
        text TEXT NOT NULL,
        owner_type TEXT NOT NULL,
        owner TEXT NOT NULL,
        due_date TEXT,
        status TEXT NOT NULL DEFAULT 'open',
        related TEXT,
        tfs_id INTEGER,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        closed_at TEXT
    );
    CREATE TABLE blockers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_key TEXT NOT NULL UNIQUE,
        project_id INTEGER REFERENCES projects(id),
        sprint_id INTEGER,
        task_id INTEGER,
        agent_id TEXT,
        kind TEXT NOT NULL,
        waiting_on_type TEXT NOT NULL,
        waiting_on TEXT NOT NULL,
        blocking_ref TEXT,
        description TEXT NOT NULL,
        root_cause TEXT NOT NULL DEFAULT '',
        severity TEXT NOT NULL DEFAULT 'medium',
        priority INTEGER NOT NULL DEFAULT 5,
        required_action TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open',
        tfs_id INTEGER,
        escalation_level INTEGER NOT NULL DEFAULT 0,
        last_notified_at TEXT,
        created_at TEXT NOT NULL,
        resolved_at TEXT,
        resolution_evidence TEXT,
        manual INTEGER NOT NULL DEFAULT 0,
        created_by TEXT NOT NULL DEFAULT 'system'
    );
    CREATE INDEX idx_blockers_project ON blockers(project_id, status);
    CREATE TABLE notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recipient_type TEXT NOT NULL,
        recipient TEXT NOT NULL,
        project_id INTEGER,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        link TEXT,
        created_at TEXT NOT NULL,
        read_by TEXT NOT NULL DEFAULT '[]'
    );
    CREATE TABLE standup_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        time_of_day TEXT NOT NULL,
        timezone TEXT NOT NULL,
        weekdays TEXT NOT NULL DEFAULT '[0,1,2,3,4]',
        language TEXT NOT NULL DEFAULT 'en',
        recipients TEXT NOT NULL DEFAULT '[]',
        reminder_minutes INTEGER NOT NULL DEFAULT 15,
        auto_report INTEGER NOT NULL DEFAULT 1,
        enabled INTEGER NOT NULL DEFAULT 1,
        next_run_at TEXT NOT NULL,
        last_run_at TEXT,
        last_meeting_id INTEGER,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """,
    # 9: development workspace: checkpoints, per-project agent conversations
    """
    CREATE TABLE ws_checkpoints (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        label TEXT NOT NULL,
        task_id INTEGER,
        manifest TEXT NOT NULL,
        files INTEGER NOT NULL,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_ws_cp_project ON ws_checkpoints(project_id, id);
    CREATE TABLE ws_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        title TEXT NOT NULL,
        participants TEXT NOT NULL DEFAULT '[]',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE ws_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL REFERENCES ws_conversations(id),
        author_type TEXT NOT NULL,
        author TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        plan TEXT,
        status TEXT NOT NULL DEFAULT 'posted',
        evidence TEXT NOT NULL DEFAULT '[]',
        ts TEXT NOT NULL
    );
    CREATE INDEX idx_ws_msg_conv ON ws_messages(conversation_id, id);
    """,
    # 10: local LLM manager (managed model processes, imports) and model benchmarking
    """
    CREATE TABLE llm_processes (
        proc_id TEXT PRIMARY KEY,
        pid INTEGER,
        start_token TEXT,
        started_at TEXT,
        started_by TEXT,
        argv TEXT,
        log TEXT,
        status TEXT NOT NULL DEFAULT 'stopped',
        exit_code INTEGER,
        stopped_at TEXT
    );
    CREATE TABLE llm_imports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        verified INTEGER NOT NULL DEFAULT 0,
        size_mb INTEGER,
        imported_by TEXT NOT NULL,
        imported_at TEXT NOT NULL
    );
    CREATE TABLE llm_bench_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        models TEXT NOT NULL,
        categories TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued',
        progress TEXT NOT NULL DEFAULT '{}',
        environment TEXT NOT NULL DEFAULT '{}',
        summary TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE TABLE llm_bench_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id INTEGER NOT NULL REFERENCES llm_bench_runs(id),
        model_id TEXT NOT NULL,
        task_id TEXT NOT NULL,
        category TEXT NOT NULL,
        score REAL,
        status TEXT NOT NULL,
        measures TEXT NOT NULL DEFAULT '{}',
        detail TEXT,
        output TEXT,
        ts TEXT NOT NULL
    );
    CREATE INDEX idx_bench_results_run ON llm_bench_results(run_id, model_id);
    """,
    # 11: e-mail sent through the SMTP connection
    """
    CREATE TABLE email_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        connection_id INTEGER,
        kind TEXT NOT NULL,
        ref TEXT,
        recipients TEXT NOT NULL,
        subject TEXT NOT NULL,
        status TEXT NOT NULL,
        error TEXT,
        actor TEXT NOT NULL,
        project_id INTEGER,
        message_id TEXT
    );
    CREATE INDEX idx_email_log_ts ON email_log(ts);
    """,
    # 12: business function registry (AI Application Operations Agent)
    """
    CREATE TABLE business_functions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        definition TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(project_id, name)
    );
    CREATE TABLE ops_calls (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL,
        function_id INTEGER,
        name TEXT NOT NULL,
        params TEXT NOT NULL,
        actor TEXT NOT NULL,
        status TEXT NOT NULL,
        code INTEGER,
        output TEXT,
        approval_id INTEGER,
        ts TEXT NOT NULL
    );
    CREATE INDEX idx_ops_calls_project ON ops_calls(project_id, id);
    """,
    # 13: quality records (security scans, defects), reports and command-center questions
    """
    CREATE TABLE security_scans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        tools TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL,
        summary TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        created_by TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE TABLE security_findings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        scan_id INTEGER NOT NULL REFERENCES security_scans(id),
        project_id INTEGER NOT NULL,
        tool TEXT NOT NULL,
        rule TEXT NOT NULL,
        severity TEXT NOT NULL,
        file TEXT,
        line INTEGER,
        message TEXT NOT NULL,
        cwe TEXT,
        fingerprint TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        note TEXT,
        decided_by TEXT
    );
    CREATE INDEX idx_findings_project ON security_findings(project_id, scan_id);
    CREATE TABLE defects (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        severity TEXT NOT NULL DEFAULT 'medium',
        status TEXT NOT NULL DEFAULT 'open',
        source TEXT NOT NULL DEFAULT 'manual',
        ref TEXT,
        task_id INTEGER,
        fix_task_id INTEGER,
        tfs_id INTEGER,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        fixed_at TEXT,
        verified_at TEXT,
        closed_at TEXT
    );
    CREATE INDEX idx_defects_project ON defects(project_id, status);
    CREATE TABLE report_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        format TEXT NOT NULL,
        language TEXT NOT NULL,
        project_id INTEGER,
        params TEXT NOT NULL DEFAULT '{}',
        path TEXT,
        sha256 TEXT,
        size INTEGER,
        status TEXT NOT NULL,
        error TEXT,
        schedule_id INTEGER,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE report_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        format TEXT NOT NULL,
        language TEXT NOT NULL,
        project_id INTEGER,
        frequency TEXT NOT NULL,
        weekday INTEGER,
        time_of_day TEXT NOT NULL,
        recipients TEXT NOT NULL DEFAULT '[]',
        enabled INTEGER NOT NULL DEFAULT 1,
        last_run_at TEXT,
        next_run_at TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE command_questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        question TEXT NOT NULL,
        intent TEXT,
        answer TEXT NOT NULL,
        references_ TEXT NOT NULL DEFAULT '[]',
        ts TEXT NOT NULL
    );
    """,
    # 14: enterprise application catalogue and dependencies, patch history, offline map layers
    """
    CREATE TABLE app_catalog (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER UNIQUE REFERENCES projects(id),
        name TEXT NOT NULL UNIQUE,
        data TEXT NOT NULL DEFAULT '{}',
        created_by TEXT NOT NULL,
        updated_by TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE app_dependencies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        from_app INTEGER NOT NULL REFERENCES app_catalog(id),
        to_app INTEGER NOT NULL REFERENCES app_catalog(id),
        kind TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        evidence TEXT NOT NULL DEFAULT '',
        verified INTEGER NOT NULL DEFAULT 0,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(from_app, to_app, kind)
    );
    CREATE TABLE patches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        version TEXT NOT NULL,
        file_name TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        signer TEXT,
        manifest TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL,
        message TEXT,
        backup TEXT,
        uploaded_by TEXT NOT NULL,
        uploaded_at TEXT NOT NULL,
        applied_by TEXT,
        applied_at TEXT,
        rolled_back_at TEXT
    );
    CREATE TABLE map_layers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER REFERENCES projects(id),
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        size INTEGER NOT NULL,
        meta TEXT NOT NULL DEFAULT '{}',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """,    # 15: where an account signs in (local password, LDAP/Active Directory, OpenID Connect)
    """
    ALTER TABLE users ADD COLUMN auth_source TEXT NOT NULL DEFAULT 'local';
    """,
    # 16: record-level and field-level access (user groups/department, project department, defect group)
    """
    ALTER TABLE users ADD COLUMN groups TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE projects ADD COLUMN department TEXT;
    ALTER TABLE defects ADD COLUMN group_name TEXT;
    CREATE TABLE access_policies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        resource TEXT NOT NULL,
        roles TEXT NOT NULL DEFAULT '[]',
        condition TEXT NOT NULL DEFAULT '{}',
        hidden_fields TEXT NOT NULL DEFAULT '[]',
        description TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX access_policies_resource ON access_policies(resource, enabled);
    """,
    # 17: Universal Voice Orchestrator (sessions, transcripts, background-task watches, terminology dictionary)
    """
    CREATE TABLE voice_sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        token TEXT NOT NULL UNIQUE,
        username TEXT NOT NULL,
        project_id INTEGER REFERENCES projects(id),
        mode TEXT NOT NULL,
        agent_id TEXT,
        language TEXT NOT NULL DEFAULT 'auto',
        bind_type TEXT NOT NULL DEFAULT 'assistant',
        bind_id INTEGER,
        status TEXT NOT NULL DEFAULT 'active',
        settings TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        ended_at TEXT
    );
    CREATE INDEX voice_sessions_user ON voice_sessions(username, status);
    CREATE TABLE voice_segments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL REFERENCES voice_sessions(id) ON DELETE CASCADE,
        seq INTEGER NOT NULL DEFAULT 0,
        kind TEXT NOT NULL,
        speaker TEXT NOT NULL DEFAULT '',
        text TEXT NOT NULL,
        language TEXT,
        seconds REAL NOT NULL DEFAULT 0,
        meta TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    );
    CREATE INDEX voice_segments_session ON voice_segments(session_id, seq);
    CREATE TABLE voice_watches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL REFERENCES voice_sessions(id) ON DELETE CASCADE,
        task_id INTEGER NOT NULL REFERENCES tasks(id),
        username TEXT NOT NULL,
        project_id INTEGER,
        status TEXT NOT NULL DEFAULT 'watching',
        last_event_id INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        done_at TEXT
    );
    CREATE INDEX voice_watches_status ON voice_watches(status);
    CREATE TABLE voice_terms (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER REFERENCES projects(id),
        term TEXT NOT NULL,
        aliases TEXT NOT NULL DEFAULT '[]',
        spoken_as TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT '',
        category TEXT NOT NULL DEFAULT '',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """,
    # V1.0.25 merge: the per-release LLM usage window. V1.0.8-V1.0.25 created this table from the gateway's
    # constructor, which missed databases attached later; IF NOT EXISTS keeps installations that already have it.
    """
    CREATE TABLE IF NOT EXISTS llm_usage_patch_versions (
        usage_id BIGINT PRIMARY KEY,
        patch_version TEXT NOT NULL
    );
    """,
    # 19: indexes for the lists the dashboard asks for, reuse of build and test results, solution memory.
    # Only additions: a rolled-back older AAI works on this data unchanged.
    """
    CREATE INDEX idx_tasks_project_status ON tasks(project_id, status);
    CREATE INDEX idx_tasks_queue ON tasks(status, priority, id);
    CREATE INDEX idx_task_events_kind ON task_events(task_id, kind);
    CREATE INDEX idx_llm_usage_ts ON llm_usage(ts);
    CREATE INDEX idx_audit_project ON audit(project_id, id);
    CREATE INDEX idx_sessions_expires ON sessions(expires_at);
    CREATE TABLE command_results (
        key TEXT PRIMARY KEY,
        project_id INTEGER NOT NULL,
        task_id INTEGER,
        argv TEXT NOT NULL,
        source_hash TEXT NOT NULL,
        output TEXT NOT NULL,
        duration_ms INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX idx_command_results_project ON command_results(project_id, created_at);
    CREATE TABLE solution_memory (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL,
        task_id INTEGER,
        signature TEXT NOT NULL,
        error TEXT NOT NULL,
        files TEXT NOT NULL DEFAULT '[]',
        change TEXT NOT NULL DEFAULT '',
        outcome TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_solution_memory ON solution_memory(project_id, signature, id)
    """,
    # 20: who wrote a rule version (they cannot approve it) and who decided it
    """
    ALTER TABLE business_rules ADD COLUMN editors TEXT NOT NULL DEFAULT '[]';
    ALTER TABLE business_rules ADD COLUMN decided_by TEXT;
    ALTER TABLE business_rules ADD COLUMN decided_at TEXT;
    ALTER TABLE business_rules ADD COLUMN decision_comment TEXT;
    CREATE INDEX idx_audit_action ON audit(project_id, action, id)
    """,
    # 21: data models and workflows with their versions (aai/engineering/store.py)
    """
    CREATE TABLE eng_models (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        kind TEXT NOT NULL,
        item_key TEXT NOT NULL,
        version INTEGER NOT NULL,
        name TEXT NOT NULL,
        body TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'draft',
        editors TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        decided_by TEXT,
        decided_at TEXT,
        decision_comment TEXT,
        UNIQUE(project_id, kind, item_key, version)
    );
    CREATE INDEX idx_eng_models_status ON eng_models(project_id, kind, status)
    """,
    # 22: roles of the organization, second factor at sign-in, stand-ins for approvals
    """
    CREATE TABLE own_roles (
        name TEXT PRIMARY KEY,
        permissions TEXT NOT NULL,
        stages TEXT NOT NULL,
        updated_by TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE second_factors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
        confirmed_at TEXT,
        last_step INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        locked_until TEXT,
        recovery TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL
    );
    CREATE TABLE stand_ins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        principal TEXT NOT NULL,
        stand_in TEXT NOT NULL,
        stages TEXT NOT NULL,
        starts_at TEXT NOT NULL,
        ends_at TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        ended_at TEXT
    );
    ALTER TABLE approval_decisions ADD COLUMN on_behalf_of TEXT
    """,
    # 23: sessions that are renewed, remembered on trusted devices and protected against a copied cookie; the model a task
    # uses first when the usual one could not do the work
    """
    ALTER TABLE sessions ADD COLUMN remember INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE sessions ADD COLUMN active_at TEXT;
    ALTER TABLE sessions ADD COLUMN rotated_at TEXT;
    ALTER TABLE sessions ADD COLUMN previous_hash TEXT;
    ALTER TABLE sessions ADD COLUMN confirmed_at TEXT;
    ALTER TABLE sessions ADD COLUMN device TEXT;
    ALTER TABLE sessions ADD COLUMN address TEXT;
    CREATE INDEX idx_sessions_previous ON sessions(previous_hash);
    ALTER TABLE tasks ADD COLUMN prefer_model TEXT
    """,
    # 24: what agents and connected programs did, and the programs that may use the gateway
    """
    CREATE TABLE agent_actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        task_id INTEGER,
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        command TEXT,
        files TEXT NOT NULL DEFAULT '[]',
        result TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT '',
        approval_id INTEGER,
        ts TEXT NOT NULL
    );
    CREATE INDEX idx_agent_actions_project ON agent_actions(project_id, id);
    CREATE TABLE gateway_access (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        level TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        expires_at TEXT NOT NULL,
        last_used_at TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    # 25: an optional AI development team for a project: members, their work, messages, merges, checks and history
    """
    ALTER TABLE projects ADD COLUMN execution_mode TEXT NOT NULL DEFAULT 'single';
    ALTER TABLE projects ADD COLUMN profile TEXT NOT NULL DEFAULT '{}';
    ALTER TABLE tasks ADD COLUMN worktree TEXT;
    ALTER TABLE defects ADD COLUMN priority INTEGER NOT NULL DEFAULT 3;
    ALTER TABLE defects ADD COLUMN story_id TEXT;
    ALTER TABLE defects ADD COLUMN team_task_id INTEGER;
    ALTER TABLE defects ADD COLUMN assignee_id INTEGER;
    ALTER TABLE defects ADD COLUMN reporter_id INTEGER;
    ALTER TABLE defects ADD COLUMN accepted_by TEXT;
    ALTER TABLE defects ADD COLUMN accepted_reason TEXT;
    ALTER TABLE defects ADD COLUMN accepted_at TEXT;
    CREATE TABLE teams (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL UNIQUE REFERENCES projects(id),
        status TEXT NOT NULL DEFAULT 'setup',
        message TEXT NOT NULL DEFAULT '',
        request TEXT NOT NULL DEFAULT '',
        settings TEXT NOT NULL DEFAULT '{}',
        context TEXT NOT NULL DEFAULT '{}',
        main_branch TEXT NOT NULL DEFAULT 'main',
        integration_branch TEXT NOT NULL DEFAULT 'integration',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    );
    CREATE TABLE team_roles (
        key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        prefix TEXT NOT NULL,
        base TEXT NOT NULL,
        specialization TEXT NOT NULL DEFAULT '',
        skills TEXT NOT NULL DEFAULT '[]',
        responsibilities TEXT NOT NULL DEFAULT '',
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE team_members (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        code TEXT NOT NULL,
        name TEXT NOT NULL,
        role TEXT NOT NULL,
        specialization TEXT NOT NULL DEFAULT '',
        skills TEXT NOT NULL DEFAULT '[]',
        responsibilities TEXT NOT NULL DEFAULT '',
        modules TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL,
        last_activity_at TEXT,
        removed_at TEXT,
        UNIQUE(team_id, code)
    );
    CREATE TABLE team_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        project_id INTEGER NOT NULL REFERENCES projects(id),
        code TEXT NOT NULL,
        kind TEXT NOT NULL,
        area TEXT NOT NULL,
        epic TEXT NOT NULL DEFAULT '',
        module TEXT NOT NULL DEFAULT '',
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL,
        skill TEXT NOT NULL DEFAULT '',
        member_id INTEGER REFERENCES team_members(id),
        priority INTEGER NOT NULL DEFAULT 3,
        weight INTEGER NOT NULL DEFAULT 1,
        start_condition TEXT NOT NULL DEFAULT '',
        deliverable TEXT NOT NULL DEFAULT '',
        criteria TEXT NOT NULL DEFAULT '[]',
        stories TEXT NOT NULL DEFAULT '[]',
        data TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'backlog',
        blocked_reason TEXT NOT NULL DEFAULT '',
        review_status TEXT NOT NULL DEFAULT '',
        rounds INTEGER NOT NULL DEFAULT 0,
        branch TEXT,
        parent_id INTEGER,
        defect_id INTEGER,
        due_at TEXT,
        created_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        started_at TEXT,
        worked_at TEXT,
        checked_at TEXT,
        approved_at TEXT,
        completed_at TEXT,
        UNIQUE(team_id, code)
    );
    CREATE INDEX idx_team_tasks_status ON team_tasks(team_id, status);
    CREATE TABLE team_task_deps (
        task_id INTEGER NOT NULL REFERENCES team_tasks(id),
        depends_on INTEGER NOT NULL REFERENCES team_tasks(id),
        PRIMARY KEY (task_id, depends_on)
    );
    CREATE TABLE team_task_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        team_task_id INTEGER NOT NULL REFERENCES team_tasks(id),
        member_id INTEGER REFERENCES team_members(id),
        task_id INTEGER REFERENCES tasks(id),
        kind TEXT NOT NULL,
        merge_id INTEGER,
        message_id INTEGER,
        status TEXT NOT NULL DEFAULT 'queued',
        result TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE INDEX idx_team_runs_task ON team_task_runs(team_task_id, id);
    CREATE INDEX idx_team_runs_agent ON team_task_runs(task_id);
    CREATE TABLE team_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        team_task_id INTEGER,
        sender TEXT NOT NULL,
        recipient TEXT NOT NULL,
        kind TEXT NOT NULL,
        body TEXT NOT NULL,
        reply_to INTEGER,
        status TEXT NOT NULL DEFAULT 'open',
        created_at TEXT NOT NULL,
        handled_at TEXT
    );
    CREATE INDEX idx_team_messages ON team_messages(team_id, id);
    CREATE TABLE team_merges (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        team_task_id INTEGER REFERENCES team_tasks(id),
        member_id INTEGER REFERENCES team_members(id),
        reviewer_id INTEGER REFERENCES team_members(id),
        source TEXT NOT NULL,
        target TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        head_sha TEXT,
        base_sha TEXT,
        merged_sha TEXT,
        files TEXT NOT NULL DEFAULT '[]',
        additions INTEGER NOT NULL DEFAULT 0,
        deletions INTEGER NOT NULL DEFAULT 0,
        conflicts TEXT NOT NULL DEFAULT '[]',
        verdict TEXT NOT NULL DEFAULT '',
        reviewed_by TEXT,
        review_notes TEXT NOT NULL DEFAULT '',
        approval_id INTEGER,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        merged_at TEXT
    );
    CREATE INDEX idx_team_merges ON team_merges(team_id, status);
    CREATE TABLE team_checks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        team_task_id INTEGER,
        merge_id INTEGER,
        defect_id INTEGER,
        kind TEXT NOT NULL,
        branch TEXT NOT NULL,
        commit_sha TEXT,
        status TEXT NOT NULL,
        command TEXT NOT NULL DEFAULT '',
        output TEXT NOT NULL DEFAULT '',
        reused INTEGER NOT NULL DEFAULT 0,
        started_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE INDEX idx_team_checks ON team_checks(team_id, id);
    CREATE TABLE team_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL REFERENCES teams(id),
        ts TEXT NOT NULL,
        data TEXT NOT NULL
    )
    """,
    # 26: AAI Commander (one conversation that runs the whole factory) and the Help & Learning Centre
    """
    CREATE TABLE commander_conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL,
        title TEXT NOT NULL,
        project_id INTEGER REFERENCES projects(id),
        mode TEXT NOT NULL DEFAULT 'assisted',
        archived INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_commander_conversations ON commander_conversations(username, updated_at);
    CREATE TABLE commander_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL REFERENCES commander_conversations(id),
        author TEXT NOT NULL,
        text TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT 'en',
        via TEXT NOT NULL DEFAULT 'text',
        status TEXT NOT NULL DEFAULT 'done',
        attachments TEXT NOT NULL DEFAULT '[]',
        data TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_commander_messages ON commander_messages(conversation_id, id);
    CREATE INDEX idx_commander_messages_open ON commander_messages(status);
    CREATE TABLE commander_briefs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER REFERENCES commander_conversations(id),
        project_id INTEGER REFERENCES projects(id),
        version INTEGER NOT NULL,
        body TEXT NOT NULL,
        changes TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'draft',
        reason TEXT NOT NULL DEFAULT '',
        changed_by TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_commander_briefs ON commander_briefs(project_id, version);
    CREATE INDEX idx_commander_briefs_talk ON commander_briefs(conversation_id, version);
    CREATE TABLE commander_orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL REFERENCES commander_conversations(id),
        message_id INTEGER REFERENCES commander_messages(id),
        project_id INTEGER REFERENCES projects(id),
        username TEXT NOT NULL,
        title TEXT NOT NULL,
        language TEXT NOT NULL DEFAULT 'en',
        status TEXT NOT NULL,
        steps TEXT NOT NULL DEFAULT '[]',
        data TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX idx_commander_orders ON commander_orders(status);
    CREATE INDEX idx_commander_orders_project ON commander_orders(project_id, id);
    CREATE TABLE commander_agent_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        order_id INTEGER REFERENCES commander_orders(id),
        task_id INTEGER REFERENCES tasks(id),
        sender TEXT NOT NULL,
        recipient TEXT NOT NULL,
        kind TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE INDEX idx_commander_agent_messages ON commander_agent_messages(project_id, id);
    CREATE TABLE commander_releases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project_id INTEGER NOT NULL REFERENCES projects(id),
        environment TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'deploy',
        checkpoint_id INTEGER REFERENCES ws_checkpoints(id),
        approval_id INTEGER REFERENCES approvals(id),
        status TEXT NOT NULL,
        requested_by TEXT NOT NULL,
        result TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE INDEX idx_commander_releases ON commander_releases(project_id, environment, id);
    CREATE TABLE library_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL UNIQUE,
        project_id INTEGER REFERENCES projects(id),
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        language TEXT NOT NULL DEFAULT 'en',
        module TEXT NOT NULL DEFAULT '',
        pages TEXT NOT NULL DEFAULT '{}',
        version TEXT NOT NULL DEFAULT '',
        duration INTEGER,
        size INTEGER NOT NULL DEFAULT 0,
        sha256 TEXT NOT NULL DEFAULT '',
        download INTEGER NOT NULL DEFAULT 1,
        missing INTEGER NOT NULL DEFAULT 0,
        made_at TEXT NOT NULL,
        indexed_at TEXT NOT NULL
    );
    CREATE INDEX idx_library_items ON library_items(kind, project_id)
    """,
]


class Database:
    """Thread-safe SQLite wrapper (one connection, serialized with a lock)."""

    dialect = "sqlite"
    backup_name = "aai.db"

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connect()
        self.migrate()

    def _connect(self) -> None:
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys=ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")

    def reopen(self) -> None:
        """Connect again after the file was replaced (a data restore). Every holder of this object keeps working.
        No migration runs: the code that matches the restored data decides that at its next start."""
        with self._lock:
            self._connect()

    def migrate(self) -> int:
        with self._lock:
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            if 0 < version < len(MIGRATIONS):
                self._keep_copy(version)
            for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
                self._conn.execute("BEGIN")
                try:
                    for statement in [s.strip() for s in script.split(";") if s.strip()]:
                        self._conn.execute(statement)
                    self._conn.execute(f"PRAGMA user_version={i}")
                    self._conn.execute("COMMIT")
                except Exception:
                    self._conn.execute("ROLLBACK")
                    raise
            return len(MIGRATIONS)

    def _keep_copy(self, version: int, keep: int = 2) -> Path | None:
        """A copy of the data file before an upgrade changes its structure (``aai.db.before-v19``); the newest two
        are kept. The upgrade does not start when the copy cannot be made."""
        if self.path == ":memory:":
            return None
        path = Path(self.path)
        target = path.with_name(f"{path.name}.before-v{len(MIGRATIONS)}")
        if not target.exists():
            partial = target.with_name(target.name + ".partial")
            partial.unlink(missing_ok=True)
            self.backup_to(partial)
            partial.replace(target)
        copies = sorted(path.parent.glob(f"{path.name}.before-v*"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in [c for c in copies if c != target and not c.name.endswith(".partial")][keep - 1:]:
            old.unlink(missing_ok=True)
        return target

    def schema_status(self) -> dict[str, Any]:
        with self._lock:
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        return {"version": version, "expected": len(MIGRATIONS), "newer_than_program": version > len(MIGRATIONS)}

    def integrity(self) -> dict[str, Any]:
        """SQLite's own check of the data file (``quick_check``) and of the links between tables."""
        with self._lock:
            found = [r[0] for r in self._conn.execute("PRAGMA quick_check(20)").fetchall()]
            links = len(self._conn.execute("PRAGMA foreign_key_check").fetchall())
        return {"ok": found == ["ok"], "problems": [] if found == ["ok"] else found, "broken_links": links}

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            self._conn.executemany(sql, [tuple(r) for r in rows])

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def transaction(self) -> "_Tx":
        return _Tx(self)

    def backup_to(self, target: Path) -> None:
        with self._lock:
            dest = sqlite3.connect(str(target))
            try:
                self._conn.backup(dest)
            finally:
                dest.close()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


class _Tx:
    def __init__(self, db: Database) -> None:
        self.db = db

    def __enter__(self) -> Database:
        self.db._lock.acquire()
        try:
            self.db._conn.execute("BEGIN IMMEDIATE")
        except BaseException:
            # A locked file or a transaction inside a transaction: without this release every later database call,
            # in every thread, would wait for ever.
            self.db._lock.release()
            raise
        return self.db

    def __exit__(self, exc_type, exc, tb) -> None:
        try:
            self.db._conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.db._lock.release()
