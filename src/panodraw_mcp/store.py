"""Workspace confinement and atomic project revisions."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock
from pydantic import TypeAdapter

from .integrity import require_claim_continuity, require_integrity
from .model import Digest, Key, Project
from .project_codec import ProjectV2, decode_project

WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *("COM" + str(n) for n in range(1, 10)),
    *("LPT" + str(n) for n in range(1, 10)),
}


def slug(name: str) -> str:
    TypeAdapter(Key).validate_python(name, strict=True)
    if name != name.lower() or name.upper() in WINDOWS_RESERVED:
        raise ValueError(f"INVALID_WORKSPACE_ID {name}")
    return name


def json_bytes(obj) -> bytes:
    return (
        json.dumps(
            obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=".tmp-", delete=False
    ) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class Workspace:
    def __init__(self, path: Path):
        self.root = path.expanduser().resolve()

    def inside(self, *parts: str) -> Path:
        current = self.root
        for part in parts:
            if part in {"", ".", ".."} or "/" in part or "\\" in part or ":" in part:
                raise ValueError("INVALID_WORKSPACE_PATH")
            current = current / part
            if current.is_symlink() or current.is_junction():
                raise ValueError("LINKED_WORKSPACE_PATH")
        if not current.resolve().is_relative_to(self.root):
            raise ValueError("WORKSPACE_PATH_ESCAPE")
        return current

    @contextmanager
    def lock(self) -> Iterator[None]:
        self.root.mkdir(parents=True, exist_ok=True)
        with FileLock(self.inside(".panodraw.lock"), timeout=10):
            yield

    def create(self, project: Project) -> tuple[Project, str]:
        if getattr(project, "migration", None):
            raise ValueError("MIGRATION_OPERATION_REQUIRED")
        if project.revision != 1 or project.parent is not None:
            raise ValueError("INVALID_INITIAL_REVISION")
        require_integrity(project)
        path = self.inside("projects", slug(project.id), "project.json")
        with self.lock():
            path.parent.mkdir(parents=True, exist_ok=False)
            try:
                payload = json_bytes(project.model_dump(mode="json"))
                atomic_write(path, payload)
            except BaseException:
                path.parent.rmdir()
                raise
        return project, digest(payload)

    def read(self, project_id: str) -> tuple[Project, str]:
        path = self.inside("projects", slug(project_id), "project.json")
        payload = path.read_bytes()
        p = decode_project(payload)
        if p.id != project_id:
            raise ValueError("PROJECT_ID_MISMATCH")
        sha = digest(payload)
        if isinstance(p, ProjectV2) and p.migration:
            from .migration import audit

            audit(self, p, sha)
        return p, sha

    def list(self) -> list[str]:
        projects = self.inside("projects")
        if not projects.exists():
            return []
        return sorted(
            p.name
            for p in projects.iterdir()
            if p.is_dir()
            and not p.is_symlink()
            and not p.is_junction()
            and self.inside("projects", p.name, "project.json").is_file()
        )

    def commit(
        self, project: Project, expected: str, candidate: dict
    ) -> tuple[Project, str]:
        if candidate.get("id") != project.id:
            raise ValueError("PROJECT_ID_IMMUTABLE")
        candidate["revision"] = project.revision + 1
        candidate["parent"] = expected
        payload = json_bytes(candidate)
        result = decode_project(payload)
        if result.schema_version != project.schema_version or any(
            getattr(result, name, None) != getattr(project, name, None)
            for name in ("migration", "imported")
        ):
            raise ValueError("IMMUTABLE_PROJECT_ORIGIN")
        result._proposed_wires = project.proposed_wires
        require_claim_continuity(project, result)
        require_integrity(result)
        if getattr(result, "automation", None):
            from .evidence import require_automation_evidence

            require_automation_evidence(self, result)
        path = self.inside("projects", slug(project.id), "project.json")
        history = self.inside("projects", project.id, "history", expected + ".json")
        history.parent.mkdir(exist_ok=True)
        old_payload = path.read_bytes()
        if digest(old_payload) != expected:
            raise ValueError("STALE_MODEL")
        if history.exists():
            if history.read_bytes() != old_payload:
                raise ValueError("REVISION_HISTORY_MISMATCH")
        else:
            atomic_write(history, old_payload)
        atomic_write(path, payload)
        return result, digest(payload)

    def history(self, project: Project, current: str):
        yield project, current
        seen = {current}
        while project.parent:
            predecessor = project.parent
            TypeAdapter(Digest).validate_python(predecessor)
            if predecessor in seen:
                raise ValueError("REVISION_CYCLE")
            path = self.inside("projects", project.id, "history", predecessor + ".json")
            payload = path.read_bytes()
            if digest(payload) != predecessor:
                raise ValueError("REVISION_HISTORY_MISMATCH")
            old = decode_project(payload)
            if old.schema_version != project.schema_version or any(
                getattr(old, name, None) != getattr(project, name, None)
                for name in ("migration", "imported")
            ):
                raise ValueError("REVISION_ORIGIN_MISMATCH")
            if old.id != project.id or old.revision != project.revision - 1:
                raise ValueError("REVISION_SEQUENCE_MISMATCH")
            # The validated immutable import above owns these proposal IDs.
            old._proposed_wires = project.proposed_wires
            seen.add(predecessor)
            yield old, predecessor
            project = old
        if project.revision != 1:
            raise ValueError("REVISION_ROOT_MISMATCH")

    def build_path(self, project: str, build: str) -> Path:
        return self.inside("projects", slug(project), "builds", slug(build))
