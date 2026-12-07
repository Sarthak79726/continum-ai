from typing import List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import Evidence, Document, DocumentChunk, User, UserRole, AuditLog, VerificationStatus
from app.schemas.all_schemas import EvidenceResponse, EvidenceVerifyRequest

router = APIRouter(tags=["Evidence Passport"])

@router.get("/projects/{project_id}/evidence", response_model=List[EvidenceResponse])
def get_project_evidence(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(project_id, current_user, db)

    items = db.query(Evidence).filter(
        Evidence.project_id == project.id
    ).order_by(Evidence.id.desc()).all()

    doc_map = {
        d.id: d.filename
        for d in db.query(Document).filter(Document.project_id == project.id).all()
    }

    return [
        EvidenceResponse(
            id=ev.id,
            project_id=ev.project_id,
            document_id=ev.document_id,
            document_name=doc_map.get(ev.document_id, "Document"),
            chunk_id=ev.chunk_id,
            claim_text=ev.claim_text,
            source_snippet=ev.source_snippet,
            page_number=ev.page_number,
            verification_status=ev.verification_status,
            quality_label=ev.quality_label,
            created_at=ev.created_at
        )
        for ev in items
    ]

@router.post("/projects/{project_id}/evidence/verify")
def verify_project_evidence_staleness(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Runs deterministic continuous-verification check across all Evidence claims in a project,
    marking claims whose supporting text snippet is missing/changed in current chunks as NEEDS_REVIEW.
    """
    check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    items = db.query(Evidence).filter(Evidence.project_id == project_id).all()
    chunks_by_doc: Dict[int, List[str]] = {}
    for ch in db.query(DocumentChunk).filter(DocumentChunk.project_id == project_id).all():
        chunks_by_doc.setdefault(ch.document_id, []).append((ch.extracted_text or "").lower())

    verified_count = 0
    stale_count = 0
    for ev in items:
        snippet = (ev.source_snippet or "").strip().lower()
        doc_texts = chunks_by_doc.get(ev.document_id, [])
        if snippet and len(snippet) >= 12 and any(snippet[:35] in t for t in doc_texts):
            verified_count += 1
        else:
            ev.verification_status = VerificationStatus.NEEDS_REVIEW.value
            ev.quality_label = "Stale / Source Changed"
            stale_count += 1

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project_id,
            action="EVIDENCE_STALENESS_CHECK",
            details=f"Verified {verified_count} claims; flagged {stale_count} stale or ungrounded claims.",
        )
    )
    db.commit()
    return {
        "status": "success",
        "total_checked": len(items),
        "verified": verified_count,
        "stale_or_needs_review": stale_count,
    }

@router.put("/evidence/{evidence_id}", response_model=EvidenceResponse)
def update_evidence_status(
    evidence_id: int,
    req: EvidenceVerifyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    ev = db.query(Evidence).filter(Evidence.id == evidence_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Evidence record not found")

    check_project_access(
        ev.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    valid_statuses = {s.value for s in VerificationStatus}
    if req.verification_status not in valid_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid verification status '{req.verification_status}'. Allowed: {sorted(valid_statuses)}",
        )

    ev.verification_status = req.verification_status
    if req.quality_label:
        ev.quality_label = req.quality_label

    audit = AuditLog(
        user_id=current_user.id,
        project_id=ev.project_id,
        action="EVIDENCE_VERIFIED",
        details=f"Updated evidence {ev.id} claim status to '{req.verification_status}'."
    )
    db.add(audit)
    db.commit()
    db.refresh(ev)

    doc = db.query(Document).filter(Document.id == ev.document_id).first()
    return EvidenceResponse(
        id=ev.id,
        project_id=ev.project_id,
        document_id=ev.document_id,
        document_name=doc.filename if doc else "Document",
        chunk_id=ev.chunk_id,
        claim_text=ev.claim_text,
        source_snippet=ev.source_snippet,
        page_number=ev.page_number,
        verification_status=ev.verification_status,
        quality_label=ev.quality_label,
        created_at=ev.created_at
    )

