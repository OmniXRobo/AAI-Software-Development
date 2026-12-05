"""Security foundation kits: reviewed sign-in, password, session, permission and audit code copied into a new
application's workspace before development starts, so a local model integrates tested security instead of
writing its own (the Bus Trip acceptance test produced SHA-256 password hashes, a token equal to
'<username>-token' and an approval endpoint without any check).

Kits exist for Python (FastAPI) and PHP. For Java and .NET the platform's standard frameworks are named instead
(Spring Security, ASP.NET Core Identity): their kits are listed as a known limitation of V1.0.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).parent
KITS = {
    "python": (ROOT / "python" / "aai_security", "aai_security",
               "aai_security/ (Python package; read aai_security/README.md)"),
    "php": (ROOT / "php" / "AaiSecurity", "lib/AaiSecurity",
            "lib/AaiSecurity/ (namespace AaiSecurity; read lib/AaiSecurity/README.md)"),
}
FRAMEWORK = {
    "java": "no AAI kit yet for Java: use Spring Security (BCryptPasswordEncoder, method security with"
            " @PreAuthorize, server-side sessions) and an audit table; never write your own token scheme",
    "dotnet": "no AAI kit yet for .NET: use ASP.NET Core Identity (PasswordHasher, cookie authentication,"
              " [Authorize(Policy=...)] policies) and an audit table; never write your own token scheme",
    "node": "no AAI kit yet for Node.js: use bcrypt or argon2, express-session with a server-side store and"
            " role middleware on every route; never write your own token scheme",
}


def describe(tech_id: str) -> str:
    if tech_id in KITS:
        return KITS[tech_id][2]
    return FRAMEWORK.get(tech_id, "the framework's standard security components")


def install(workspace: Path, tech_id: str) -> str | None:
    """Copy the kit into the workspace (never over an existing copy). Returns the workspace path or None."""
    if tech_id not in KITS:
        return None
    src, rel, _ = KITS[tech_id]
    dest = workspace / rel
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
    return rel


def changed_files(workspace: Path, tech_id: str) -> list[str]:
    """Kit files in the workspace that differ from the reviewed originals (the kit is read-only for agents)."""
    if tech_id not in KITS:
        return []
    src, rel, _ = KITS[tech_id]
    dest = Path(workspace) / rel
    if not dest.exists():
        return []
    out = []
    for f in sorted(src.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            g = dest / f.relative_to(src)
            if not g.is_file() or g.read_bytes() != f.read_bytes():
                out.append(f"{rel}/{f.relative_to(src).as_posix()}")
    return out
