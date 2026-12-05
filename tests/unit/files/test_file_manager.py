import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.database.models import Base
from app.files.manager import FileManager, FileValidationError


def _setup_fm(tmp_path, max_bytes=1024):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    fm = FileManager(root_dir=tmp_path / "files", backup_dir=tmp_path / "backups", max_bytes=max_bytes)
    return session, fm


@pytest.mark.parametrize("bad_name", ["../secret.txt", "sub/file.txt", "sub\\file.txt", "bad\x00.txt", ".hidden.txt"])
def test_path_traversal_and_unsafe_filenames_are_blocked(tmp_path, bad_name):
    session, fm = _setup_fm(tmp_path)
    with pytest.raises(FileValidationError) as exc:
        fm.upload(session, "documents", bad_name, b"hello")
    assert exc.value.status_code == 400


def test_oversize_and_wrong_type_uploads_are_rejected(tmp_path):
    session, fm = _setup_fm(tmp_path, max_bytes=64)
    with pytest.raises(FileValidationError) as exc_size:
        fm.upload(session, "documents", "big.txt", b"x" * 100)
    assert exc_size.value.status_code == 413

    with pytest.raises(FileValidationError) as exc_type:
        fm.upload(session, "documents", "payload.py", b"print('hi')")
    assert exc_type.value.status_code == 400


def test_invalid_yaml_and_protected_floor_override_are_rejected(tmp_path):
    session, fm = _setup_fm(tmp_path, max_bytes=4096)
    with pytest.raises(FileValidationError):
        fm.upload(session, "configs", "broken.yaml", b"foo: [unclosed")

    with pytest.raises(FileValidationError, match="protected"):
        fm.upload(session, "configs", "override.yaml", b"require_approval: false\n")

    with pytest.raises(FileValidationError, match="protected"):
        fm.upload(session, "configs", "limits.json", b'{"max_var_fraction": 2.5}')


def test_upload_preview_edit_replace_download_versions_restore_and_delete(tmp_path):
    session, fm = _setup_fm(tmp_path, max_bytes=4096)
    created = fm.upload(session, "configs", "policy.yaml", b"rebalance_threshold: 0.05\n")
    fid = created["id"]
    assert created["version"] == 1

    preview = fm.preview(session, fid)
    assert preview["preview_type"] == "text" and "0.05" in preview["content"]

    edited = fm.edit_text(session, fid, "rebalance_threshold: 0.08\n")
    assert edited["version"] == 2

    replaced = fm.replace(session, fid, b"rebalance_threshold: 0.12\n")
    assert replaced["version"] == 3

    versions = fm.list_versions(session, fid)
    assert [v["version"] for v in versions] == [1, 2, 3] and versions[-1]["active"] is True

    restored = fm.restore(session, fid, 1)
    assert restored["version"] == 4
    fname, content = fm.download(session, fid)
    assert fname == "policy.yaml" and content == b"rebalance_threshold: 0.05\n"

    deleted = fm.delete(session, fid)
    assert deleted["deleted"] is True
    with pytest.raises(FileValidationError) as exc_missing:
        fm.get_metadata(session, fid)
    assert exc_missing.value.status_code == 404
