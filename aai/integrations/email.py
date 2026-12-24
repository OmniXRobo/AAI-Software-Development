"""Internal e-mail through the organisation's SMTP server, and approval e-mails.

An ``smtp`` connection is defined by an administrator (permission ``integrations.manage``):

    {"host": "mail.company.local", "port": 587, "security": "starttls", "username": "aai-service",
     "from_address": "aai@company.local", "allowed_domains": ["company.local"],
     "public_base_url": "https://aai.company.local:8790", "send_notifications": true}

The password is kept in the secret store only. Mail goes only to addresses in ``allowed_domains`` (internal
mail; the default is the domain of ``from_address``), at most ``max_per_hour`` messages per hour, and every
message is recorded in ``email_log`` and the audit log. Secrets are redacted from bodies before sending.

Approval links point at the approval page of AAI. They carry no token: the reader signs in to AAI and decides
there with their own permissions, so a forwarded e-mail never lets anyone else approve.
"""

from __future__ import annotations

import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult, _obj
from ..security.rbac import STAGE_APPROVERS, can_access_project
from ..security.redaction import redact
from ..storage.db import Database, loads, now_iso

EMAIL_RX = re.compile(r"^[A-Za-z0-9._%+'-]{1,64}@([A-Za-z0-9-]{1,63}\.)*[A-Za-z0-9-]{1,63}$")
TOOL_NAMES = {"email_send", "approvals_pending", "email_approval_reminder"}


class EmailError(ValueError):
    pass


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower()


def validate_smtp(cfg: dict[str, Any]) -> dict[str, Any]:
    from .connections import ConnectionError_, _http_url

    host = str(cfg.get("host", "")).strip()
    if not host or not re.match(r"^[A-Za-z0-9.-]{1,253}$", host):
        raise ConnectionError_("'host' must be the SMTP server name or IP address")
    security = cfg.get("security", "starttls")
    if security not in ("starttls", "ssl", "none"):
        raise ConnectionError_("security must be starttls, ssl or none")
    port = int(cfg.get("port") or {"starttls": 587, "ssl": 465, "none": 25}[security])
    if not 0 < port < 65536:
        raise ConnectionError_("'port' must be between 1 and 65535")
    sender = str(cfg.get("from_address", "")).strip()
    if not EMAIL_RX.match(sender):
        raise ConnectionError_("'from_address' must be an e-mail address, e.g. aai@company.local")
    domains = [str(d).strip().lower().lstrip("@") for d in cfg.get("allowed_domains") or [] if str(d).strip()]
    base = cfg.get("public_base_url") or None
    return {"host": host, "port": port, "security": security, "username": str(cfg.get("username", "")).strip(),
            "from_address": sender, "from_name": str(cfg.get("from_name", "AAI Software Development"))[:80],
            "allowed_domains": domains or [_domain(sender)],
            "public_base_url": _http_url(base, "public_base_url") if base else None,
            "send_notifications": bool(cfg.get("send_notifications", True)),
            "verify_tls": bool(cfg.get("verify_tls", True)), "ca_bundle": cfg.get("ca_bundle") or None,
            "timeout_seconds": int(cfg.get("timeout_seconds", 30)), "max_per_hour": int(cfg.get("max_per_hour", 60))}


def _open(cfg: dict[str, Any], secret: str | None) -> smtplib.SMTP:
    ctx = ssl.create_default_context(cafile=cfg.get("ca_bundle"))
    if not cfg.get("verify_tls", True):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    timeout = cfg.get("timeout_seconds", 30)
    if cfg["security"] == "ssl":
        s: smtplib.SMTP = smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=timeout, context=ctx)
    else:
        s = smtplib.SMTP(cfg["host"], cfg["port"], timeout=timeout)
    try:
        s.ehlo()
        if cfg["security"] == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
        if cfg.get("username"):
            if cfg["security"] == "none":
                raise EmailError("Refusing to send the SMTP password without encryption (security is 'none').")
            if not secret:
                raise EmailError("The SMTP connection has a username but no password stored.")
            s.login(cfg["username"], secret)
    except Exception:
        s.close()
        raise
    return s


def tester(config: dict[str, Any], secret: str | None) -> tuple[bool, str]:
    """Connect, encrypt and sign in, without sending anything."""
    try:
        s = _open(config, secret)
    except (OSError, smtplib.SMTPException, EmailError) as e:
        return False, f"{type(e).__name__}: {e}"
    try:
        code, _ = s.noop()
    finally:
        s.quit()
    who = f", signed in as {config['username']}" if config.get("username") else ""
    return code == 250, f"Connected to {config['host']}:{config['port']} ({config['security']}){who}"


class Mailer:
    def __init__(self, db: Database, connections: Any, audit: Any) -> None:
        self.db, self.connections, self.audit = db, connections, audit
        self.conflict: Any = None  # ApprovalEngine.conflict, set by the Factory
        self.approver_names: Any = None  # ApprovalEngine.approvers: also stand-ins

    # ------------------------------------------------------------------ basics
    def connection(self, project_id: int | None = None) -> dict[str, Any]:
        from .connections import ConnectionError_
        try:
            return self.connections.for_project(project_id, "smtp")
        except ConnectionError_ as e:
            raise EmailError(str(e)) from None

    def configured(self) -> bool:
        return "smtp" in self.connections.kinds_configured()

    def sent_last_hour(self) -> int:
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="milliseconds")
        row = self.db.one("SELECT COUNT(*) AS n FROM email_log WHERE ts > ? AND status != 'failed'", (since,))
        return int(row["n"])

    def link(self, cfg: dict[str, Any], path: str | None) -> str | None:
        if not path:
            return None
        if path.startswith("http"):
            return path
        return f"{cfg['public_base_url']}/{path.lstrip('/')}" if cfg.get("public_base_url") else None

    def send(self, to: list[str], subject: str, body: str, *, actor: str, kind: str = "message",
             project_id: int | None = None, ref: str | None = None,
             attachments: list[tuple[str, bytes, str]] = ()) -> dict[str, Any]:
        """``attachments``: (file name, content, MIME type); at most 15 MB in total."""
        conn = self.connection(project_id)
        cfg = conn["config"]
        rcpt = sorted({a.strip() for a in to if a and a.strip()})
        if not rcpt:
            raise EmailError("No recipients.")
        if len(rcpt) > 50:
            raise EmailError("At most 50 recipients per message.")
        bad = [a for a in rcpt if not EMAIL_RX.match(a)]
        if bad:
            raise EmailError(f"Not e-mail addresses: {', '.join(bad)}")
        outside = [a for a in rcpt if _domain(a) not in cfg["allowed_domains"]]
        if outside:
            raise EmailError(f"Only internal addresses ({', '.join(cfg['allowed_domains'])}) are allowed;"
                             f" refused: {', '.join(outside)}")
        if self.sent_last_hour() >= cfg["max_per_hour"]:
            raise EmailError(f"E-mail limit reached ({cfg['max_per_hour']} per hour). Try later.")
        subject = re.sub(r"[\r\n]+", " ", subject).strip()[:200] or "(no subject)"
        text = redact(body)[:20000]
        msg = EmailMessage()
        msg["From"] = formataddr((cfg["from_name"], cfg["from_address"]))
        msg["To"] = ", ".join(rcpt)
        msg["Subject"] = subject
        msg["Message-ID"] = make_msgid(domain=_domain(cfg["from_address"]))
        msg["Auto-Submitted"] = "auto-generated"
        msg.set_content(text + "\n\n-- \nSent by AAI Software Development. Do not reply to this message.\n")
        if sum(len(a[1]) for a in attachments) > 15 * 1024 * 1024:
            raise EmailError("Attachments are larger than 15 MB.")
        for name, content, mime in attachments:
            main, _, sub = mime.partition("/")
            msg.add_attachment(content, maintype=main, subtype=sub or "octet-stream",
                               filename=re.sub(r"[^\w.\- ]", "_", name)[:120])
        status, error = "sent", None
        try:
            s = _open(cfg, self.connections.secret(conn["id"]))
            try:
                refused = s.send_message(msg)
            finally:
                s.quit()
            if refused:
                status, error = "partial", f"refused by the server: {', '.join(refused)}"
        except (OSError, smtplib.SMTPException, EmailError) as e:
            status, error = "failed", f"{type(e).__name__}: {e}"
        cur = self.db.execute("INSERT INTO email_log (ts, connection_id, kind, ref, recipients, subject, status, error,"
                              " actor, project_id, message_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              (now_iso(), conn["id"], kind, ref, ", ".join(rcpt), subject, status, error, actor,
                               project_id, msg["Message-ID"]))
        self.audit.record(actor=actor, actor_type="agent" if actor.startswith("agent:") else "user",
                          action="email.send", project_id=project_id, target=ref or f"email:{cur.lastrowid}",
                          result="ok" if status == "sent" else "failed",
                          details={"kind": kind, "recipients": len(rcpt), "subject": subject})
        out = {"id": int(cur.lastrowid), "status": status, "recipients": rcpt, "error": error}
        if status == "failed":
            raise EmailError(f"Sending failed: {error}")
        return out

    def log(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM email_log ORDER BY id DESC LIMIT ?", (limit,))

    # ------------------------------------------------------------------ recipients
    def _users(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT username, email, roles, projects FROM users WHERE active=1 AND email IS NOT NULL"
                             " AND email != ''")
        for r in rows:
            r["roles"], r["projects"] = loads(r["roles"], []), loads(r["projects"], [])
        return rows

    def addresses(self, *, users: list[str] = (), roles: list[str] = (), project_id: int | None = None,
                  exclude: list[str] = ()) -> list[str]:
        out = []
        for u in self._users():
            if u["username"] in exclude:
                continue
            if u["username"] in users or set(u["roles"]) & set(roles):
                if project_id is None or can_access_project(u["roles"], u["projects"], project_id):
                    out.append(u["email"])
        return sorted(set(out))

    def not_allowed(self, approval: dict[str, Any]) -> list[str]:
        """People whose approval would be refused (segregation of duties): they are not asked for it."""
        return [u["username"] for u in self._users() if self.conflict and self.conflict(approval, u["username"])]

    def approvers(self, approval: dict[str, Any]) -> list[str]:
        roles = set(STAGE_APPROVERS.get(approval["stage"], set()))
        policy = approval.get("policy") or {}
        if policy.get("type") == "roles":
            roles &= set(policy.get("roles", []))
        done = {d["username"] for d in approval.get("decisions", [])}
        others = [u for u in self.approver_names(approval) if policy.get("type") != "roles"] if self.approver_names else []
        return self.addresses(users=others, roles=sorted(roles), project_id=approval["project_id"],
                              exclude=[approval["requested_by"], *done, *self.not_allowed(approval)])

    # ------------------------------------------------------------------ hooks
    def on_notification(self, note: dict[str, Any]) -> None:
        """Notifier hook: copy in-app notifications to e-mail when an SMTP connection allows it."""
        if not self.configured():
            return
        conn = self.connection(note.get("project_id"))
        if not conn["config"].get("send_notifications"):
            return
        to = self.addresses(users=[note["recipient"]] if note["recipient_type"] == "user" else [],
                            roles=[note["recipient"]] if note["recipient_type"] == "role" else [],
                            project_id=note.get("project_id"))
        if not to:
            return
        link = self.link(conn["config"], note.get("link"))
        body = (note.get("body") or "") + (f"\n\nOpen in AAI: {link}" if link else "")
        self.send(to, f"[AAI] {note['title']}", body, actor="system", kind=f"notification:{note['kind']}",
                  project_id=note.get("project_id"), ref=f"notification:{note['id']}")

    def approval_email(self, approval: dict[str, Any], *, actor: str, reminder: bool = False) -> dict[str, Any]:
        if approval["status"] != "pending":
            raise EmailError(f"Approval #{approval['id']} is {approval['status']}, not pending.")
        conn = self.connection(approval["project_id"])
        to = self.approvers(approval)
        if not to:
            raise EmailError(f"No active approver for stage '{approval['stage']}' has an e-mail address.")
        link = self.link(conn["config"], f"#/approvals/{approval['id']}")
        body = (f"{'Reminder: ' if reminder else ''}an approval is waiting for you in AAI Software Development.\n\n"
                f"Approval #{approval['id']}: {approval['title']}\nStage: {approval['stage']}\n"
                f"Requested by: {approval['requested_by']} on {approval['requested_at'][:16].replace('T', ' ')} UTC\n"
                f"Artifact: {approval['artifact_ref']}\n\n"
                + (f"Review and decide here (sign-in required): {link}\n" if link else
                   "Open AAI Software Development, page Approvals, to review and decide.\n")
                + "\nThis e-mail cannot approve anything by itself; the decision is made in AAI with your own"
                  " account.")
        return self.send(to, f"[AAI] {'Reminder: ' if reminder else ''}approval needed: {approval['title']}", body,
                         actor=actor, kind="approval_reminder" if reminder else "approval_request",
                         project_id=approval["project_id"], ref=f"approval:{approval['id']}")


# ---------------------------------------------------------------------- agent tools
def _mailer(ctx: ToolContext) -> Mailer:
    m = ctx.services.get("mailer")
    if m is None:
        raise RuntimeError("E-mail is not available.")
    return m


def _send(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    m = _mailer(ctx)
    sent = int(ctx.services.setdefault("_emails_by_task", {}).get(ctx.task_id, 0))
    if sent >= 10:
        raise PermissionError("An agent task may send at most 10 e-mails.")
    res = m.send([str(a) for a in args["to"]], str(args["subject"]), str(args["body"]),
                 actor=f"agent:task{ctx.task_id}", kind="agent", project_id=ctx.project_id,
                 ref=f"task:{ctx.task_id}")
    ctx.services["_emails_by_task"][ctx.task_id] = sent + 1
    return ToolResult(True, f"E-mail #{res['id']} {res['status']} to {', '.join(res['recipients'])}"
                      + (f" ({res['error']})" if res["error"] else ""), res)


def _pending(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    approvals = ctx.services.get("approvals")
    if approvals is None:
        raise RuntimeError("Approvals are not available.")
    rows = approvals.list(status="pending", project_id=ctx.project_id)
    if not rows:
        return ToolResult(True, "No pending approvals.", {"count": 0})
    m = ctx.services.get("mailer")
    lines = []
    for a in rows:
        full = approvals.get(a["id"])
        who = ", ".join(m.approvers(full)) if m else "unknown"
        lines.append(f"#{a['id']} [{a['stage']}] {a['title']} requested by {a['requested_by']} at"
                     f" {a['requested_at'][:16]}; approvers with e-mail: {who or 'none'}")
    return ToolResult(True, "\n".join(lines), {"count": len(rows), "ids": [a["id"] for a in rows]})


def _reminder(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    approvals = ctx.services.get("approvals")
    a = approvals.get(int(args["approval_id"]))
    if ctx.project_id is not None and a["project_id"] != ctx.project_id:
        raise PermissionError("That approval belongs to another project.")
    res = _mailer(ctx).approval_email(a, actor=f"agent:task{ctx.task_id}", reminder=True)
    return ToolResult(True, f"Reminder for approval #{a['id']} sent to {', '.join(res['recipients'])}", res)


def register(reg: ToolRegistry) -> None:
    s = {"type": "string"}
    reg.register(Tool("email_send", "Send an internal e-mail through the organisation's SMTP server. Only internal"
                      " addresses are accepted; at most 10 per task. Every message is logged.",
                      _obj({"to": {"type": "array", "items": s}, "subject": s, "body": s}, ["to", "subject", "body"]),
                      "external", _send))
    reg.register(Tool("approvals_pending", "List this project's pending approvals with the approvers who have an"
                      " e-mail address.", _obj({}, []), "read", _pending))
    reg.register(Tool("email_approval_reminder", "E-mail the authorised approvers of a pending approval a reminder"
                      " with a sign-in link to the approval page. The e-mail cannot approve anything itself.",
                      _obj({"approval_id": {"type": "integer"}}, ["approval_id"]), "external", _reminder))
