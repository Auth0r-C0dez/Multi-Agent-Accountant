"""Secure, versioned, atomic file manager with validation and path-traversal protection."""
from __future__ import annotations
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4
import yaml

from app.compliance.governance import PROTECTED_CEILINGS, PROTECTED_FLOORS
from app.database.models import ManagedFileRow
from app.instructions.schema import FORBIDDEN_OVERRIDE_KEYS

ALLOWED_CATEGORIES: frozenset[str] = frozenset(
    {"configs", "instructions", "client_data", "market_data", "exports", "documents"}
)
ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {".csv", ".json", ".yaml", ".yml", ".txt", ".md", ".xlsx", ".parquet"}
)
TEXT_EXTENSIONS: frozenset[str] = frozenset({".csv", ".json", ".yaml", ".yml", ".txt", ".md"})
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
DEFAULT_MAX_BYTES = 5 * 1024 * 1024  # 5 MiB


class FileValidationError(ValueError):
    """Raised when an upload or edit violates type, size, path, or policy rules."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".fm_", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _check_policy_overrides(obj) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_OVERRIDE_KEYS:
                raise FileValidationError(f"configuration cannot override protected rule: {k}", status_code=400)
            if k in PROTECTED_FLOORS and v != PROTECTED_FLOORS[k]:
                raise FileValidationError(f"protected compliance floor cannot be weakened: {k}", status_code=400)
            if k in PROTECTED_CEILINGS and isinstance(v, (int, float)) and v > PROTECTED_CEILINGS[k]:
                raise FileValidationError(f"protected compliance ceiling exceeded: {k}", status_code=400)
            _check_policy_overrides(v)
    elif isinstance(obj, list):
        for item in obj:
            _check_policy_overrides(item)


class FileManager:
    def __init__(
        self,
        root_dir: Path | str = Path("storage/files"),
        backup_dir: Path | str = Path("storage/file_backups"),
        max_bytes: int = DEFAULT_MAX_BYTES,
    ):
        self.root_dir = Path(root_dir).resolve()
        self.backup_dir = Path(backup_dir).resolve()
        self.max_bytes = int(max_bytes)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def _validate_category(self, category: str) -> str:
        if category not in ALLOWED_CATEGORIES:
            raise FileValidationError(f"unsupported file category: {category}", status_code=400)
        return category

    def _validate_filename(self, filename: str) -> tuple[str, str]:
        if not filename or "\x00" in filename or "/" in filename or "\\" in filename or ".." in filename:
            raise FileValidationError("invalid or unsafe filename (path traversal blocked)", status_code=400)
        if not SAFE_FILENAME_RE.fullmatch(filename):
            raise FileValidationError("filename contains disallowed characters", status_code=400)
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise FileValidationError(f"unsupported file type: {ext}", status_code=400)
        return filename, ext

    def _safe_target_path(self, category: str, filename: str) -> Path:
        cat_dir = (self.root_dir / category).resolve()
        cat_dir.mkdir(parents=True, exist_ok=True)
        target = (cat_dir / filename).resolve()
        if not target.is_relative_to(cat_dir):
            raise FileValidationError("path traversal blocked", status_code=400)
        return target

    def _validate_content(self, category: str, ext: str, data: bytes) -> dict:
        if len(data) > self.max_bytes:
            raise FileValidationError(
                f"file exceeds maximum allowed size ({len(data)} > {self.max_bytes} bytes)",
                status_code=413,
            )
        if ext in (".yaml", ".yml"):
            try:
                text = data.decode("utf-8")
                parsed = yaml.safe_load(text)
            except (UnicodeDecodeError, yaml.YAMLError) as exc:
                raise FileValidationError(f"invalid YAML content: {exc}", status_code=400) from exc
            _check_policy_overrides(parsed)
            return {"format": "yaml"}
        if ext == ".json":
            try:
                text = data.decode("utf-8")
                parsed = json.loads(text)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise FileValidationError(f"invalid JSON content: {exc}", status_code=400) from exc
            _check_policy_overrides(parsed)
            return {"format": "json"}
        if ext == ".csv":
            try:
                text = data.decode("utf-8")
                rows = list(csv.reader(io.StringIO(text)))
            except (UnicodeDecodeError, csv.Error) as exc:
                raise FileValidationError(f"invalid CSV content: {exc}", status_code=400) from exc
            return {"format": "csv", "rows": len(rows)}
        if ext in (".txt", ".md"):
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise FileValidationError(f"file must be valid UTF-8 text: {exc}", status_code=400) from exc
            if ext == ".md" and text.startswith("---\n"):
                from app.instructions.parser import parse_instruction
                try:
                    parse_instruction(text, require_sections=False)
                except ValueError as exc:
                    raise FileValidationError(f"invalid markdown front matter: {exc}", status_code=400) from exc
            return {"format": ext.lstrip(".")}
        if ext == ".xlsx":
            # ZIP container signature PK\x03\x04
            if not data.startswith(b"PK\x03\x04"):
                raise FileValidationError("invalid XLSX file header", status_code=400)
            return {"format": "xlsx"}
        if ext == ".parquet":
            if not (data.startswith(b"PAR1") and data.endswith(b"PAR1")):
                raise FileValidationError("invalid Parquet file header", status_code=400)
            return {"format": "parquet"}
        return {"format": ext.lstrip(".")}

    def upload(self, session, category: str, filename: str, data: bytes, *, metadata: dict | None = None) -> dict:
        cat = self._validate_category(category)
        clean_name, ext = self._validate_filename(filename)
        parsed_meta = self._validate_content(cat, ext, data)
        file_id = f"file-{uuid4().hex[:12]}"
        target = self._safe_target_path(cat, f"{file_id}_{clean_name}")
        _atomic_write_bytes(target, data)
        digest = hashlib.sha256(data).hexdigest()
        now = datetime.now(timezone.utc)
        meta = {**(metadata or {}), **parsed_meta}
        row = ManagedFileRow(
            id=file_id,
            category=cat,
            filename=clean_name,
            storage_path=str(target),
            size_bytes=len(data),
            sha256=digest,
            version=1,
            metadata_json=json.dumps(meta, sort_keys=True),
            deleted=False,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return self._row_to_dict(row)

    def _get_row(self, session, file_id: str) -> ManagedFileRow:
        row = session.query(ManagedFileRow).filter_by(id=file_id, deleted=False).one_or_none()
        if row is None:
            raise FileValidationError(f"file not found: {file_id}", status_code=404)
        return row

    def list_files(self, session, category: str | None = None) -> list[dict]:
        q = session.query(ManagedFileRow).filter_by(deleted=False)
        if category is not None:
            self._validate_category(category)
            q = q.filter_by(category=category)
        rows = q.order_by(ManagedFileRow.created_at.desc()).all()
        return [self._row_to_dict(r) for r in rows]

    def get_metadata(self, session, file_id: str) -> dict:
        return self._row_to_dict(self._get_row(session, file_id))

    def preview(self, session, file_id: str, max_chars: int = 4000) -> dict:
        row = self._get_row(session, file_id)
        path = Path(row.storage_path)
        ext = Path(row.filename).suffix.lower()
        if ext in TEXT_EXTENSIONS:
            text = path.read_text(encoding="utf-8")
            return {
                "file_id": row.id,
                "filename": row.filename,
                "preview_type": "text",
                "content": text[:max_chars],
                "truncated": len(text) > max_chars,
            }
        return {
            "file_id": row.id,
            "filename": row.filename,
            "preview_type": "binary",
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
        }

    def download(self, session, file_id: str) -> tuple[str, bytes]:
        row = self._get_row(session, file_id)
        return row.filename, Path(row.storage_path).read_bytes()

    def _backup_current(self, row: ManagedFileRow) -> None:
        src = Path(row.storage_path)
        if src.exists():
            bpath = self.backup_dir / row.id / f"v{row.version}_{row.sha256[:12]}.bak"
            _atomic_write_bytes(bpath, src.read_bytes())

    def replace(self, session, file_id: str, data: bytes, *, filename: str | None = None) -> dict:
        row = self._get_row(session, file_id)
        target_name = row.filename if filename is None else self._validate_filename(filename)[0]
        ext = Path(target_name).suffix.lower()
        parsed_meta = self._validate_content(row.category, ext, data)
        self._backup_current(row)

        target_path = Path(row.storage_path)
        if filename is not None and target_name != row.filename:
            target_path = self._safe_target_path(row.category, f"{row.id}_{target_name}")
        _atomic_write_bytes(target_path, data)

        row.filename = target_name
        row.storage_path = str(target_path)
        row.size_bytes = len(data)
        row.sha256 = hashlib.sha256(data).hexdigest()
        row.version += 1
        meta = json.loads(row.metadata_json or "{}")
        meta.update(parsed_meta)
        row.metadata_json = json.dumps(meta, sort_keys=True)
        row.updated_at = datetime.now(timezone.utc)
        session.commit()
        return self._row_to_dict(row)

    def edit_text(self, session, file_id: str, content: str) -> dict:
        row = self._get_row(session, file_id)
        ext = Path(row.filename).suffix.lower()
        if ext not in TEXT_EXTENSIONS:
            raise FileValidationError(f"cannot text-edit binary file type {ext}", status_code=400)
        return self.replace(session, file_id, content.encode("utf-8"))

    def list_versions(self, session, file_id: str) -> list[dict]:
        row = self._get_row(session, file_id)
        bdir = self.backup_dir / row.id
        versions = []
        if bdir.exists():
            for bpath in sorted(bdir.glob("v*.bak"), key=lambda p: int(p.stem.split("_")[0][1:])):
                ver = int(bpath.stem.split("_")[0][1:])
                raw = bpath.read_bytes()
                versions.append(
                    {
                        "version": ver,
                        "size_bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "active": False,
                    }
                )
        versions.append(
            {
                "version": row.version,
                "size_bytes": row.size_bytes,
                "sha256": row.sha256,
                "active": True,
            }
        )
        return versions

    def restore(self, session, file_id: str, version: int) -> dict:
        row = self._get_row(session, file_id)
        if version == row.version:
            return self._row_to_dict(row)
        bdir = self.backup_dir / row.id
        matches = list(bdir.glob(f"v{version}_*.bak")) if bdir.exists() else []
        if not matches:
            raise FileValidationError(f"version {version} not found for {file_id}", status_code=404)
        return self.replace(session, file_id, matches[0].read_bytes())

    def delete(self, session, file_id: str) -> dict:
        row = self._get_row(session, file_id)
        self._backup_current(row)
        path = Path(row.storage_path)
        if path.exists():
            path.unlink()
        row.deleted = True
        row.updated_at = datetime.now(timezone.utc)
        session.commit()
        return {"file_id": row.id, "deleted": True}

    @staticmethod
    def _row_to_dict(row: ManagedFileRow) -> dict:
        return {
            "id": row.id,
            "category": row.category,
            "filename": row.filename,
            "size_bytes": row.size_bytes,
            "sha256": row.sha256,
            "version": row.version,
            "metadata": json.loads(row.metadata_json or "{}"),
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }
