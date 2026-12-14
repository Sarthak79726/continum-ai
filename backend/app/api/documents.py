import os
import re
import uuid
import shutil
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.config import settings
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import (
    Document, DocumentChunk, Project, User, UserRole, DocumentStatus, AuditLog, EmployeeProfile
)
from app.schemas.all_schemas import DocumentResponse, DocumentChunkResponse, DocumentUpdateRequest
from app.services.document_processor.pipeline import process_document_file
from app.services.vector_store.chroma_service import vector_store

router = APIRouter(tags=["Documents"])

SUPPORTED_EXTENSIONS = {"pdf", "docx", "txt", "csv", "md"}


def _serialize_document(doc: Document, chunk_count: int) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        project_id=doc.project_id,
        uploaded_by=doc.uploaded_by,
        filename=doc.filename,
        file_type=doc.file_type,
        file_size=doc.file_size,
        processing_status=doc.processing_status,
        category=getattr(doc, "category", None) or "general",
        contributor_id=getattr(doc, "contributor_id", None),
        version=int(getattr(doc, "version", None) or 1),
        preview_text=getattr(doc, "preview_text", None),
        error_message=doc.error_message,
        chunk_count=chunk_count,
        created_at=doc.created_at,
    )

def validate_file_signature(ext: str, header: bytes) -> bool:
    """Validate file magic bytes / signature against declared extension."""
    if ext == "pdf":
        return header.startswith(b"%PDF-")
    elif ext in ("docx", "doc"):
        return header.startswith(b"PK\x03\x04") or header.startswith(b"\xd0\xcf\x11\xe0")
    elif ext in ("csv", "txt", "md"):
        if b"\x00" in header:
            return False
        try:
            header.decode("utf-8")
            return True
        except UnicodeDecodeError:
            try:
                header.decode("latin-1")
                return True
            except UnicodeDecodeError:
                return False
    return False

@router.post("/projects/{project_id}/documents", response_model=List[DocumentResponse])
async def upload_documents(
    project_id: int,
    files: List[UploadFile] = File(...),
    category: Optional[str] = Form(default="general"),
    contributor_id: Optional[int] = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value]
    )

    if contributor_id is not None:
        emp = db.query(EmployeeProfile).filter(
            EmployeeProfile.id == contributor_id,
            EmployeeProfile.project_id == project.id,
        ).first()
        if not emp:
            raise HTTPException(status_code=400, detail="Selected contributor does not belong to this project.")

    clean_category = (category or "general").strip().lower()[:60] or "general"
    uploaded_docs = []

    for file in files:
        raw_name = file.filename or "unnamed_file"
        clean_basename = os.path.basename(raw_name)
        safe_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', clean_basename)
        ext = safe_name.split(".")[-1].lower() if "." in safe_name else ""

        if ext == "doc":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Legacy binary .doc format for '{safe_name}' is not supported. Convert to .docx, .pdf, or .txt.",
            )
        if ext not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format for '{safe_name}'. Allowed formats: PDF, DOCX, TXT, CSV, MD."
            )

        # Track document version if a previous version with the same filename exists
        prev_max_ver = (
            db.query(func.max(Document.version))
            .filter(Document.project_id == project.id, Document.filename == safe_name)
            .scalar()
            or 0
        )
        next_version = int(prev_max_ver) + 1

        # Create project upload dir with path verification
        proj_upload_dir = os.path.join(settings.UPLOAD_DIRECTORY, f"project_{project_id}")
        os.makedirs(proj_upload_dir, exist_ok=True)
        canonical_dir = os.path.abspath(proj_upload_dir)

        disk_filename = f"{uuid.uuid4().hex}_{safe_name}"
        saved_path = os.path.join(proj_upload_dir, disk_filename)
        if not os.path.abspath(saved_path).startswith(canonical_dir):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid file path."
            )

        # Validate header magic bytes
        first_chunk = await file.read(1024)
        if not first_chunk:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Uploaded file '{safe_name}' is empty."
            )

        if not validate_file_signature(ext, first_chunk):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File signature does not match declared extension for '{safe_name}'."
            )

        size = len(first_chunk)
        if size > settings.MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File '{safe_name}' exceeds maximum allowed size of 20MB."
            )

        try:
            with open(saved_path, "wb") as f_out:
                f_out.write(first_chunk)
                while chunk := await file.read(1024 * 64):
                    size += len(chunk)
                    if size > settings.MAX_UPLOAD_SIZE:
                        f_out.close()
                        if os.path.exists(saved_path):
                            os.remove(saved_path)
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"File '{safe_name}' exceeds maximum allowed size of 20MB."
                        )
                    f_out.write(chunk)
        except HTTPException:
            raise
        except Exception as e:
            if os.path.exists(saved_path):
                os.remove(saved_path)
            raise HTTPException(status_code=500, detail=f"Failed to save file: {str(e)}")

        doc = Document(
            project_id=project.id,
            uploaded_by=current_user.id,
            filename=safe_name,
            file_type=ext,
            file_size=size,
            storage_path=saved_path,
            processing_status=DocumentStatus.PROCESSING.value,
            category=clean_category,
            contributor_id=contributor_id,
            version=next_version,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)

        chunk_cnt = 0
        try:
            chunks_data = process_document_file(saved_path, ext)
            if not chunks_data:
                raise ValueError("Document contained no extractable text.")

            chunk_records: List[DocumentChunk] = []
            for c in chunks_data:
                db_chunk = DocumentChunk(
                    document_id=doc.id,
                    project_id=project.id,
                    chunk_index=c["chunk_index"],
                    page_number=c.get("page_number", 1),
                    section_title=c.get("section_title"),
                    extracted_text=c["text"],
                    token_count=c.get("token_count", 0)
                )
                db.add(db_chunk)
                chunk_records.append(db_chunk)

            db.commit()
            all_chunks_to_index = []
            for db_chunk in chunk_records:
                db.refresh(db_chunk)
                all_chunks_to_index.append({
                    "id": str(db_chunk.id),
                    "text": db_chunk.extracted_text,
                    "document_id": doc.id,
                    "filename": doc.filename,
                    "page_number": db_chunk.page_number,
                    "chunk_index": db_chunk.chunk_index
                })

            vector_store.add_chunks(project.id, all_chunks_to_index)
            doc.preview_text = "\n\n".join(c["text"] for c in chunks_data[:3])[:4000]
            doc.processing_status = DocumentStatus.PROCESSED.value
            doc.error_message = None
            db.commit()
            chunk_cnt = len(chunk_records)
        except Exception as e:
            doc.processing_status = DocumentStatus.FAILED.value
            doc.error_message = str(e)
            db.commit()

        uploaded_docs.append(_serialize_document(doc, chunk_cnt))

    audit = AuditLog(
        user_id=current_user.id,
        project_id=project.id,
        action="DOCUMENTS_UPLOADED",
        details=f"Uploaded {len(files)} document(s) to project '{project.name}'."
    )
    db.add(audit)
    db.commit()

    return uploaded_docs

@router.get("/projects/{project_id}/documents", response_model=List[DocumentResponse])
def list_project_documents(
    project_id: int,
    q: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(project_id, current_user, db)
    query = db.query(Document).filter(Document.project_id == project.id)
    if q and q.strip():
        pat = f"%{q.strip()}%"
        query = query.filter((Document.filename.ilike(pat)) | (Document.preview_text.ilike(pat)))
    if category and category.strip() and category.strip().lower() != "all":
        query = query.filter(Document.category == category.strip().lower())
    if status_filter and status_filter.strip() and status_filter.strip().lower() != "all":
        query = query.filter(Document.processing_status == status_filter.strip().lower())

    docs = query.order_by(Document.created_at.desc()).all()
    if not docs:
        return []
    doc_ids = [d.id for d in docs]
    chunk_counts = dict(
        db.query(DocumentChunk.document_id, func.count(DocumentChunk.id))
        .filter(DocumentChunk.document_id.in_(doc_ids))
        .group_by(DocumentChunk.document_id)
        .all()
    )
    return [_serialize_document(d, int(chunk_counts.get(d.id, 0))) for d in docs]

@router.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    check_project_access(doc.project_id, current_user, db)
    cnt = db.query(func.count(DocumentChunk.id)).filter(DocumentChunk.document_id == doc.id).scalar() or 0
    return _serialize_document(doc, int(cnt))


@router.put("/documents/{document_id}", response_model=DocumentResponse)
def update_document_metadata(
    document_id: int,
    req: DocumentUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    check_project_access(
        doc.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    if req.filename is not None and req.filename.strip():
        doc.filename = re.sub(r'[^a-zA-Z0-9_.-]', '_', req.filename.strip())[:255]
    if req.category is not None and req.category.strip():
        doc.category = req.category.strip().lower()[:60]
    if req.contributor_id is not None:
        if req.contributor_id == 0:
            doc.contributor_id = None
        else:
            emp = db.query(EmployeeProfile).filter(
                EmployeeProfile.id == req.contributor_id, EmployeeProfile.project_id == doc.project_id
            ).first()
            if not emp:
                raise HTTPException(status_code=400, detail="Contributor does not belong to this project.")
            doc.contributor_id = emp.id
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=doc.project_id,
            action="DOCUMENT_UPDATED",
            details=f"Updated metadata for document '{doc.filename}' (category={doc.category}).",
        )
    )
    db.commit()
    db.refresh(doc)
    cnt = db.query(func.count(DocumentChunk.id)).filter(DocumentChunk.document_id == doc.id).scalar() or 0
    return _serialize_document(doc, int(cnt))


@router.get("/documents/{document_id}/preview")
def preview_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    check_project_access(doc.project_id, current_user, db)
    chunks = (
        db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
        .limit(12)
        .all()
    )
    full_preview = doc.preview_text or "\n\n---\n\n".join(c.extracted_text for c in chunks)
    distinct_pages = sorted({int(c.page_number or 1) for c in db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).all()})
    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_type": doc.file_type,
        "category": doc.category,
        "processing_status": doc.processing_status,
        "error_message": doc.error_message,
        "preview_text": full_preview,
        "total_chunks": db.query(func.count(DocumentChunk.id)).filter(DocumentChunk.document_id == document_id).scalar() or 0,
        "indexing_diagnostics": {
            "pages_extracted": len(distinct_pages),
            "page_numbers": distinct_pages[:50],
            "vector_store_provider": settings.VECTOR_STORE_PROVIDER,
            "embedding_model": settings.EMBEDDING_MODEL,
            "low_memory_mode": settings.LOW_MEMORY_MODE,
        },
    }


@router.post("/projects/{project_id}/documents/reindex-all")
def reindex_all_project_documents(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """Re-extracts and repairs vector indexing across all uploaded non-GitHub project documents."""
    check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    docs = (
        db.query(Document)
        .filter(Document.project_id == project_id, ~Document.filename.like("[GitHub] %"))
        .all()
    )
    reindexed: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []
    for doc in docs:
        if not doc.storage_path or not os.path.exists(doc.storage_path):
            failed.append({"document_id": doc.id, "filename": doc.filename, "reason": "Source file missing on disk."})
            continue
        vector_store.delete_document_chunks(doc.project_id, doc.id)
        db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete(synchronize_session=False)
        doc.processing_status = DocumentStatus.PROCESSING.value
        doc.error_message = None
        db.commit()
        try:
            chunks_data = process_document_file(doc.storage_path, doc.file_type)
            chunk_records = []
            for c in chunks_data:
                ch = DocumentChunk(
                    document_id=doc.id,
                    project_id=doc.project_id,
                    chunk_index=c["chunk_index"],
                    page_number=c.get("page_number", 1),
                    section_title=c.get("section_title"),
                    extracted_text=c["text"],
                    token_count=c.get("token_count", 0),
                )
                db.add(ch)
                chunk_records.append(ch)
            db.commit()
            payload = []
            for ch in chunk_records:
                db.refresh(ch)
                payload.append({
                    "id": str(ch.id),
                    "text": ch.extracted_text,
                    "document_id": doc.id,
                    "filename": doc.filename,
                    "page_number": ch.page_number,
                    "chunk_index": ch.chunk_index,
                })
            vector_store.add_chunks(doc.project_id, payload)
            doc.preview_text = "\n\n".join(c["text"] for c in chunks_data[:3])[:4000]
            doc.processing_status = DocumentStatus.PROCESSED.value
            db.commit()
            reindexed.append({"document_id": doc.id, "filename": doc.filename, "chunks": len(chunk_records)})
        except Exception as exc:
            doc.processing_status = DocumentStatus.FAILED.value
            doc.error_message = str(exc)
            db.commit()
            failed.append({"document_id": doc.id, "filename": doc.filename, "reason": str(exc)})
    return {"project_id": project_id, "reindexed": reindexed, "failed": failed}


@router.post("/documents/{document_id}/reindex", response_model=DocumentResponse)
def reindex_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Re-extracts text chunks and re-indexes embeddings for a document cleanly."""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    check_project_access(
        doc.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    if not os.path.exists(doc.storage_path):
        raise HTTPException(status_code=404, detail="Stored file no longer exists on disk.")

    vector_store.delete_document_chunks(doc.project_id, doc.id)
    db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete(synchronize_session=False)
    doc.processing_status = DocumentStatus.PROCESSING.value
    doc.error_message = None
    db.commit()

    chunk_cnt = 0
    try:
        chunks_data = process_document_file(doc.storage_path, doc.file_type)
        if not chunks_data:
            raise ValueError("Document yielded no extractable text during reindex.")
        chunk_records = []
        for c in chunks_data:
            db_chunk = DocumentChunk(
                document_id=doc.id,
                project_id=doc.project_id,
                chunk_index=c["chunk_index"],
                page_number=c.get("page_number", 1),
                section_title=c.get("section_title"),
                extracted_text=c["text"],
                token_count=c.get("token_count", 0),
            )
            db.add(db_chunk)
            chunk_records.append(db_chunk)
        db.commit()
        all_chunks = []
        for ch in chunk_records:
            db.refresh(ch)
            all_chunks.append({
                "id": str(ch.id),
                "text": ch.extracted_text,
                "document_id": doc.id,
                "filename": doc.filename,
                "page_number": ch.page_number,
                "chunk_index": ch.chunk_index,
            })
        vector_store.add_chunks(doc.project_id, all_chunks)
        doc.preview_text = "\n\n".join(c["text"] for c in chunks_data[:3])[:4000]
        doc.processing_status = DocumentStatus.PROCESSED.value
        chunk_cnt = len(chunk_records)
    except Exception as exc:
        doc.processing_status = DocumentStatus.FAILED.value
        doc.error_message = str(exc)

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=doc.project_id,
            action="DOCUMENT_REINDEXED",
            details=f"Reindexed '{doc.filename}' -> status={doc.processing_status} ({chunk_cnt} chunks).",
        )
    )
    db.commit()
    db.refresh(doc)
    return _serialize_document(doc, chunk_cnt)

@router.get("/documents/{document_id}/chunks", response_model=List[DocumentChunkResponse])
def get_document_chunks(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    check_project_access(doc.project_id, current_user, db)

    chunks = db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).order_by(DocumentChunk.chunk_index).all()
    return chunks

@router.get("/documents/{document_id}/download")
def download_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    check_project_access(doc.project_id, current_user, db)

    canonical_upload_root = os.path.abspath(settings.UPLOAD_DIRECTORY)
    canonical_sample_root = os.path.abspath("./data/sample_documents")
    canonical_file_path = os.path.abspath(doc.storage_path)
    allowed_roots = [canonical_upload_root, canonical_sample_root]
    is_allowed = any(
        os.path.commonpath([root, canonical_file_path]) == root
        for root in allowed_roots
    )
    if not is_allowed:
        raise HTTPException(status_code=403, detail="Access to file path is forbidden.")

    if not os.path.exists(doc.storage_path):
        raise HTTPException(status_code=404, detail="Document file does not exist on storage.")

    media_types = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "csv": "text/csv",
        "txt": "text/plain",
        "md": "text/markdown"
    }
    media_type = media_types.get(doc.file_type.lower(), "application/octet-stream")

    return FileResponse(
        path=doc.storage_path,
        filename=doc.filename,
        media_type=media_type
    )

@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    check_project_access(
        doc.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    # Delete from ChromaDB
    vector_store.delete_document_chunks(doc.project_id, doc.id)

    # Delete local file if exists within canonical upload root
    canonical_upload_root = os.path.abspath(settings.UPLOAD_DIRECTORY)
    canonical_file_path = os.path.abspath(doc.storage_path)
    if os.path.commonpath([canonical_upload_root, canonical_file_path]) == canonical_upload_root and os.path.exists(doc.storage_path):
        try:
            os.remove(doc.storage_path)
        except Exception:
            pass

    # Clean up dependent task evidence pointers & evidence rows before deleting document (PostgreSQL FK safe)
    from app.models.all_models import Evidence, Task, AuditLog
    ev_ids = [
        ev_id for (ev_id,) in db.query(Evidence.id).filter(Evidence.document_id == doc.id).all()
    ]
    if ev_ids:
        db.query(Task).filter(Task.evidence_id.in_(ev_ids)).update(
            {"evidence_id": None}, synchronize_session=False
        )
        db.query(Evidence).filter(Evidence.id.in_(ev_ids)).delete(synchronize_session=False)

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=doc.project_id,
            action="DOCUMENT_DELETED",
            details=f"Deleted document '{doc.filename}' (id={doc.id}).",
        )
    )
    db.delete(doc)
    db.commit()
    return None

