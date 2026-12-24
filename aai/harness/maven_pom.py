"""Deterministic pom.xml for Spring Boot projects, so a build never depends on the coder model getting the parent right.

Found on the intranet PC (V1.0.26, task #39): the model wrote a pom.xml with Spring Boot starters but no
spring-boot-starter-parent (and no BOM), so every dependency lacked its version and `mvn -o verify` stopped before
compiling anything. It also set the project's own version to 2.7.5 and Java to 1.8. Small local models do not fix
this reliably by editing, so AAI repairs it itself:

* a Java/Maven project without pom.xml starts from ``template``;
* ``repair`` adds the Spring Boot parent when Spring Boot dependencies have no version and nothing manages them,
  moves the parent to a version the offline Maven repository holds, and raises an old Java level to 17;
* a pom.xml that is not valid XML is rebuilt from the template, keeping its groupId, artifactId and dependencies.

The Spring Boot version is the newest spring-boot-starter-parent in the offline repository (the portable runtime's
caches/maven-repository, AAI_MAVEN_REPO or ~/.m2/repository); 3.5.16, the version the portable runtime is seeded
with (docs/verification/portable_runtime/spring_boot_seed_pom.xml), when none is found.
"""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET  # nosec B405 - parses the project's own pom.xml, no entity expansion
from pathlib import Path

from ..workspace import human

SEED_BOOT_VERSION = "3.5.16"
PARENT_PATH = ("org", "springframework", "boot", "spring-boot-starter-parent")
NS = "{http://maven.apache.org/POM/4.0.0}"
# Starters every generated Spring Boot / SQL Server application needs; the model's own list is added to these.
DEFAULT_DEPS = [("org.springframework.boot", "spring-boot-starter-web", ""),
                ("org.springframework.boot", "spring-boot-starter-data-jpa", ""),
                ("org.springframework.boot", "spring-boot-starter-validation", ""),
                ("com.microsoft.sqlserver", "mssql-jdbc", "runtime"),
                ("com.h2database", "h2", "runtime"),  # fix v26: run.json starts app.jar on H2
                ("org.springframework.boot", "spring-boot-starter-test", "test")]
# Group ids whose versions spring-boot-dependencies manages (enough for the stack AAI generates).
MANAGED = ("org.springframework", "com.microsoft.sqlserver", "com.h2database", "org.flywaydb", "org.hibernate",
           "jakarta.", "org.thymeleaf", "com.fasterxml", "org.junit", "org.mockito", "org.assertj", "org.postgresql",
           "com.mysql", "org.mariadb", "com.oracle.database", "org.projectlombok", "org.liquibase")


def _version_key(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else -1 for x in re.split(r"[.-]", v))


def repositories() -> list[Path]:
    out = []
    if os.environ.get("AAI_MAVEN_REPO"):
        out.append(Path(os.environ["AAI_MAVEN_REPO"]))
    try:
        from .portable_runtime import CACHES, root
        out.append(root() / "caches" / CACHES["maven"])
    except Exception:  # noqa: BLE001 - no portable runtime: the user's own repository below
        pass
    out.append(Path.home() / ".m2" / "repository")
    return [p for p in out if p.is_dir()]


def available_boot_versions(repos: list[Path] | None = None) -> list[str]:
    found = set()
    for repo in repositories() if repos is None else repos:
        base = repo.joinpath(*PARENT_PATH)
        if base.is_dir():
            found |= {d.name for d in base.iterdir() if d.is_dir() and any(d.glob("*.pom"))}
    return sorted(found, key=_version_key)


def boot_version(repos: list[Path] | None = None) -> str:
    versions = [v for v in available_boot_versions(repos) if re.fullmatch(r"\d+\.\d+\.\d+", v)]
    return versions[-1] if versions else SEED_BOOT_VERSION


def _java(boot: str) -> str:
    return "17" if int(boot.split(".")[0]) >= 3 else "11"


def template(group: str = "com.example", artifact: str = "application", boot: str | None = None,
             deps: list[tuple[str, str, str]] | None = None) -> str:
    boot = boot or boot_version()
    wanted, seen = [], set()
    for g, a, scope in DEFAULT_DEPS + list(deps or []):
        if (g, a) not in seen:
            seen.add((g, a))
            wanted.append((g, a, scope))
    dep_xml = "\n".join(
        "    <dependency>\n"
        f"      <groupId>{g}</groupId>\n"
        f"      <artifactId>{a}</artifactId>\n"
        + (f"      <scope>{scope}</scope>\n" if scope else "")
        + "    </dependency>" for g, a, scope in wanted)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
  <modelVersion>4.0.0</modelVersion>
  <parent>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-parent</artifactId>
    <version>{boot}</version>
    <relativePath/>
  </parent>
  <groupId>{group}</groupId>
  <artifactId>{artifact}</artifactId>
  <version>0.0.1-SNAPSHOT</version>
  <packaging>jar</packaging>
  <properties>
    <java.version>{_java(boot)}</java.version>
  </properties>
  <dependencies>
{dep_xml}
  </dependencies>
  <build>
    <plugins>
      <plugin>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-maven-plugin</artifactId>
      </plugin>
    </plugins>
  </build>
</project>
"""


def _salvage(text: str) -> tuple[str, str, list[tuple[str, str, str]]]:
    """groupId, artifactId and dependencies from a pom.xml that does not parse."""
    head = re.sub(r"(?s)<parent>.*?</parent>|<dependencies>.*", "", text)
    group = re.search(r"<groupId>\s*([\w.-]+)\s*</groupId>", head)
    artifact = re.search(r"<artifactId>\s*([\w.-]+)\s*</artifactId>", head)
    deps = []
    for block in re.findall(r"(?s)<dependency>(.*?)</dependency>", text):
        g = re.search(r"<groupId>\s*([\w.-]+)\s*</groupId>", block)
        a = re.search(r"<artifactId>\s*([\w.-]+)\s*</artifactId>", block)
        s = re.search(r"<scope>\s*(\w+)\s*</scope>", block)
        if g and a and g.group(1).startswith(MANAGED):
            deps.append((g.group(1), a.group(1), s.group(1) if s else ""))
    return (group.group(1) if group else "com.example", artifact.group(1) if artifact else "application", deps)


def _find(el: ET.Element, *path: str) -> ET.Element | None:
    for name in path:
        if el is None:
            return None
        el = el.find(NS + name) if el.find(NS + name) is not None else el.find(name)
    return el


def _text(el: ET.Element | None) -> str:
    return (el.text or "").strip() if el is not None else ""


def is_spring_boot(text: str) -> bool:
    return "org.springframework.boot" in text


def repair(text: str, boot: str | None = None) -> tuple[str, list[str]]:
    """The repaired pom.xml and what was changed ([] when it needed nothing). Only Spring Boot projects are touched."""
    if not is_spring_boot(text):
        return text, []
    boot = boot or boot_version()
    try:
        root = ET.fromstring(text.encode("utf-8"))  # nosec B314 - the project's own file
    except ET.ParseError:
        group, artifact, deps = _salvage(text)
        return template(group, artifact, boot, deps), [
            f"pom.xml was not valid XML: rebuilt from AAI's Spring Boot {boot} template (groupId {group}, artifactId"
            f" {artifact}, {len(deps)} of its dependencies kept)"]
    notes: list[str] = []
    parent = _find(root, "parent")
    boot_parent = parent is not None and _text(_find(parent, "artifactId")) == "spring-boot-starter-parent"
    imports_bom = any(_text(_find(d, "artifactId")) == "spring-boot-dependencies"
                      for d in (root.iter(NS + "dependency") if root.tag.startswith(NS) else root.iter("dependency")))
    deps_el = _find(root, "dependencies")
    unversioned = [d for d in (list(deps_el) if deps_el is not None else [])
                   if _find(d, "version") is None and _text(_find(d, "groupId")).startswith(MANAGED)]
    out = text
    if not boot_parent and not imports_bom and unversioned and parent is None:
        block = ("\n  <parent>\n    <groupId>org.springframework.boot</groupId>\n"
                 "    <artifactId>spring-boot-starter-parent</artifactId>\n"
                 f"    <version>{boot}</version>\n    <relativePath/>\n  </parent>")
        m = re.search(r"<modelVersion>[^<]*</modelVersion>", out) or re.search(r"<project\b[^>]*>", out)
        out = out[:m.end()] + block + out[m.end():]
        notes.append(f"added the Spring Boot parent {boot} (the dependencies "
                     + ", ".join(_text(_find(d, "artifactId")) for d in unversioned[:6]) + " had no version)")
        artifact = re.escape(_text(_find(root, "artifactId")))
        own = re.search(rf"(<artifactId>\s*{artifact}\s*</artifactId>\s*<version>)\s*(\d+\.\d+\.\d+)\s*(</version>)",
                        out) if artifact else None
        if own and re.fullmatch(r"[23]\.\d+\.\d+", own.group(2)):
            out = out[:own.start()] + own.group(1) + "0.0.1-SNAPSHOT" + own.group(3) + out[own.end():]
            notes.append(f"the project's own version {own.group(2)} looked like a Spring Boot version: set to"
                         " 0.0.1-SNAPSHOT")
    elif boot_parent:
        have = available_boot_versions()
        current = _text(_find(parent, "version"))
        if have and current not in have:
            out = re.sub(r"(<artifactId>\s*spring-boot-starter-parent\s*</artifactId>\s*<version>)[^<]*(</version>)",
                         rf"\g<1>{boot}\g<2>", out, count=1)
            notes.append(f"Spring Boot parent {current or '(no version)'} is not in the offline Maven repository:"
                         f" changed to {boot}")
    if int(boot.split(".")[0]) >= 3 and (notes or boot_parent):
        for prop in ("java.version", "maven.compiler.source", "maven.compiler.target", "maven.compiler.release"):
            m = re.search(rf"<{re.escape(prop)}>\s*([\d.]+)\s*</{re.escape(prop)}>", out)
            if m and _version_key(m.group(1).removeprefix("1.")) < (17,):
                out = out[:m.start()] + f"<{prop}>17</{prop}>" + out[m.end():]
                notes.append(f"{prop} {m.group(1)} raised to 17 (Spring Boot 3 needs Java 17)")
    return out, notes


@human.kept
def repair_file(workspace: Path) -> list[str]:
    """Repair the project's top-level pom.xml in place; a copy of the old one is kept in docs/aai/backups."""
    pom = Path(workspace) / "pom.xml"
    if not pom.is_file():
        return []
    text = pom.read_text(encoding="utf-8", errors="replace")
    new, notes = repair(text)
    if notes and new != text:
        backup = Path(workspace) / "docs" / "aai" / "backups" / "pom.xml.before-repair"
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(text, encoding="utf-8")
        pom.write_text(new, encoding="utf-8")
    return notes


def scaffold(workspace: Path, name: str) -> bool:
    """Write the template pom.xml into a Java/Maven project that has none yet."""
    pom = Path(workspace) / "pom.xml"
    if pom.exists():
        return False
    artifact = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "application"
    pom.parent.mkdir(parents=True, exist_ok=True)
    pom.write_text(template("com.example", artifact[:60]), encoding="utf-8")
    return True


# -- offline build problems in pom.xml (fix v24) -------------------------------------------------------------------------
# Found on the intranet PC (#64, after fix v23): pom.xml had gained maven-failsafe-plugin and maven-surefire-plugin
# 3.0.0-M5, which the offline Maven repository does not hold, so `mvn -o verify` stopped before compiling.
PLUGIN_UNRESOLVED = re.compile(r"Plugin ([\w.\-]+):([\w.\-]+):([\w.\-${}]+) or one of its dependencies could not be"
                               r" resolved|Failed to read artifact descriptor for ([\w.\-]+):([\w.\-]+):(?:jar|pom|maven-plugin):")
POM_PROBLEM = re.compile(r"could not be resolved|Non-resolvable|Non-parseable POM|Malformed POM|"
                         r"'dependencies\.dependency\.version'|Unresolveable build extension|"
                         r"Some problems were encountered while processing the POMs|The build could not read \d+ project|"
                         r"PluginResolutionException|DependencyResolutionException|ProjectBuildingException|"
                         r"Unknown packaging|Could not find artifact|in offline mode", re.I)


def pom_problem(output: str) -> bool:
    """Does Maven's output say the build stopped on pom.xml (resolution or parsing), before any code ran?"""
    return bool(POM_PROBLEM.search(output or ""))


def drop_plugins(text: str, output: str) -> tuple[str, list[str]]:
    """Remove the <plugin> blocks Maven could not resolve offline (spring-boot-maven-plugin only loses its version:
    the Spring Boot parent manages it). Maven's built-in lifecycle plugins then come from the parent."""
    bad = set()
    for m in PLUGIN_UNRESOLVED.finditer(output or ""):
        g, a = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(5))
        bad.add((g, a))
    notes = []
    for g, a in sorted(bad):
        block = re.compile(r"\s*<plugin>(?:(?!</plugin>).)*?<artifactId>\s*" + re.escape(a) + r"\s*</artifactId>"
                           r"(?:(?!</plugin>).)*?</plugin>", re.S)
        if a == "spring-boot-maven-plugin":
            for m in list(block.finditer(text))[::-1]:
                inner = re.sub(r"\s*<version>[^<]*</version>", "", m.group(0), count=1)
                text = text[:m.start()] + inner + text[m.end():]
            notes.append(f"{g}:{a}: version removed (the Spring Boot parent manages it)")
            continue
        text, n = block.subn("", text)
        if n:
            notes.append(f"{g}:{a}: removed ({n} block(s); not in the offline Maven repository)")
    return text, notes


def rebuild(text: str, extra: list[tuple[str, str, str]] | None = None) -> tuple[str, list[str]]:
    """pom.xml from AAI's template, keeping groupId, artifactId and the dependencies the template's stack manages."""
    group, artifact, deps = _salvage(text)
    try:
        root = ET.fromstring(text.encode("utf-8"))  # nosec B314 - the project's own file
        g, a = _text(_find(root, "groupId")), _text(_find(root, "artifactId"))
        group, artifact = g or group, a or artifact
    except ET.ParseError:
        pass
    kept = [d for d in deps if d[1] not in ("spring-boot-starter-parent", "spring-boot-dependencies")]
    return template(group, artifact, None, kept + list(extra or [])), [
        f"pom.xml rebuilt from AAI's Spring Boot {boot_version()} template (groupId {group}, artifactId {artifact},"
        f" {len(kept)} of its dependencies kept; plugins, repositories and versions it set were dropped)"]
