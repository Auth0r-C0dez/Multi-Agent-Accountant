import base64
from email.parser import BytesParser
from email.policy import default as email_default
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.dependencies import get_file_manager, get_session
from app.files.manager import FileManager, FileValidationError

router = APIRouter(prefix="/api/files", tags=["files"])


class FileEditBody(BaseModel):
    content: str


class FileRestoreBody(BaseModel):
    version: int = Field(ge=1)


def _extract_upload_payload(content_type: str, body_bytes: bytes) -> tuple[str, str, bytes]:
    if content_type.startswith("multipart/form-data"):
        raw = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + body_bytes
        msg = BytesParser(policy=email_default).parsebytes(raw)
        if not msg.is_multipart():
            raise FileValidationError("invalid multipart payload", status_code=400)
        category = "documents"
        filename = ""
        file_bytes = b""
        for part in msg.iter_parts():
            disp = part.get_param("name", header="content-disposition")
            if disp == "category":
                category = part.get_content().strip()
            elif disp == "file":
                filename = part.get_filename() or ""
                payload = part.get_payload(decode=True)
                file_bytes = payload if payload is not None else b""
        if not filename:
            raise FileValidationError("missing uploaded file", status_code=400)
        return category, filename, file_bytes

    import json
    try:
        data = json.loads(body_bytes.decode("utf-8"))
    except Exception as exc:
        raise FileValidationError(f"invalid upload payload: {exc}", status_code=400) from exc
    category = str(data.get("category", "documents"))
    filename = str(data.get("filename", ""))
    if "content_base64" in data:
        try:
            raw_bytes = base64.b64decode(data["content_base64"], validate=True)
        except Exception as exc:
            raise FileValidationError(f"invalid base64 content: {exc}", status_code=400) from exc
    else:
        raw_bytes = str(data.get("content", "")).encode("utf-8")
    return category, filename, raw_bytes


@router.get("")
def list_files(
    category: str | None = Query(default=None),
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return {"files": fm.list_files(session, category=category)}
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/upload")
async def upload_file(
    request: Request,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        body_bytes = await request.body()
        category, filename, raw_bytes = _extract_upload_payload(
            request.headers.get("content-type", ""),
            body_bytes,
        )
        return fm.upload(session, category, filename, raw_bytes)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/{file_id}")
def get_file_metadata(
    file_id: str,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return fm.get_metadata(session, file_id)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/{file_id}/preview")
def preview_file(
    file_id: str,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return fm.preview(session, file_id)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.put("/{file_id}")
def edit_file_text(
    file_id: str,
    body: FileEditBody,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return fm.edit_text(session, file_id, body.content)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{file_id}/replace")
async def replace_file(
    file_id: str,
    request: Request,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        body_bytes = await request.body()
        _, filename, raw_bytes = _extract_upload_payload(
            request.headers.get("content-type", ""),
            body_bytes,
        )
        return fm.replace(session, file_id, raw_bytes, filename=filename or None)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/{file_id}/download")
def download_file(
    file_id: str,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        filename, content = fm.download(session, file_id)
        return Response(
            content=content,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.delete("/{file_id}")
def delete_file(
    file_id: str,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return fm.delete(session, file_id)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/{file_id}/versions")
def list_file_versions(
    file_id: str,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return {"file_id": file_id, "versions": fm.list_versions(session, file_id)}
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.post("/{file_id}/restore")
def restore_file_version(
    file_id: str,
    body: FileRestoreBody,
    fm: FileManager = Depends(get_file_manager),
    session: Session = Depends(get_session),
):
    try:
        return fm.restore(session, file_id, body.version)
    except FileValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
