from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, selectinload

from app.database.session import get_db
from app.core.dependencies import get_current_user, is_demo_account, get_effective_project_role
from app.models.all_models import (
    HandoverReport, Project, ProjectMembership, ReportStatus, User, UserRole, Review,
    Evidence, ConflictItem, Document
)
from app.schemas.all_schemas import HandoverResponse, ReviewResponse, EvidenceResponse, ConflictItemResponse

router = APIRouter(tags=["Review Centre"])


@router.get("/reviews")
def list_review_center_reports(
    project_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> Dict[str, Any]:
    if current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
        reports_q = (
            db.query(HandoverReport)
            .options(
                selectinload(HandoverReport.project),
                selectinload(HandoverReport.creator),
                selectinload(HandoverReport.reviews).selectinload(Review.reviewer),
            )
        )
        allowed_project_ids = None
    else:
        member_project_ids = [
            m[0]
            for m in db.query(ProjectMembership.project_id).filter(ProjectMembership.user_id == current_user.id).all()
        ]
        allowed_projects = db.query(Project.id).filter(
            (Project.owner_id == current_user.id) | (Project.id.in_(member_project_ids))
        ).all()
        allowed_project_ids = [p[0] for p in allowed_projects]
        reports_q = (
            db.query(HandoverReport)
            .options(
                selectinload(HandoverReport.project),
                selectinload(HandoverReport.creator),
                selectinload(HandoverReport.reviews).selectinload(Review.reviewer),
            )
            .filter(HandoverReport.project_id.in_(allowed_project_ids))
        )

    if project_id is not None:
        reports_q = reports_q.filter(HandoverReport.project_id == project_id)

    reports = reports_q.order_by(HandoverReport.updated_at.desc()).all()

    pending = []
    approved = []
    rejected = []
    role_cache: Dict[int, str] = {}

    for r in reports:
        eff_role = role_cache.get(r.project_id)
        if eff_role is None:
            eff_role = get_effective_project_role(r.project_id, current_user, db)
            role_cache[r.project_id] = eff_role

        if eff_role == UserRole.INCOMING_MEMBER.value and r.status != ReportStatus.APPROVED.value:
            continue

        reviews_list = [
            ReviewResponse(
                id=rev.id,
                report_id=rev.report_id,
                reviewer_id=rev.reviewer_id,
                reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
                action=rev.action,
                comments=rev.comments,
                created_at=rev.created_at
            ) for rev in r.reviews
        ]
        item = HandoverResponse(
            id=r.id,
            project_id=r.project_id,
            project_name=r.project.name if r.project else "Project",
            created_by=r.created_by,
            creator_name=r.creator.name if r.creator else "Unknown",
            title=r.title,
            report_content=r.report_content,
            status=r.status,
            version=r.version,
            view_mode=r.view_mode,
            created_at=r.created_at,
            updated_at=r.updated_at,
            departing_employee_id=r.departing_employee_id,
            successor_id=r.successor_id,
            reviews=reviews_list
        )
        if r.status == ReportStatus.APPROVED.value:
            approved.append(item)
        elif r.status == ReportStatus.REJECTED.value:
            rejected.append(item)
        else:
            pending.append(item)

    # Evidence claims requiring review or flagged, plus open/investigating conflicts
    ev_q = db.query(Evidence).filter(
        (Evidence.flagged == True) | (Evidence.verification_status.in_(["NEEDS_REVIEW", "CONFLICTING"]))
    )
    conf_q = db.query(ConflictItem).filter(ConflictItem.resolution_status.in_(["open", "investigating"]))
    if project_id is not None:
        ev_q = ev_q.filter(Evidence.project_id == project_id)
        conf_q = conf_q.filter(ConflictItem.project_id == project_id)
    elif allowed_project_ids is not None:
        if not allowed_project_ids:
            return {
                "pending": pending,
                "approved": approved,
                "rejected": rejected,
                "flagged_evidence": [],
                "open_conflicts": [],
                "total_reviews": len(pending) + len(approved) + len(rejected),
            }
        ev_q = ev_q.filter(Evidence.project_id.in_(allowed_project_ids))
        conf_q = conf_q.filter(ConflictItem.project_id.in_(allowed_project_ids))

    ev_rows = ev_q.order_by(Evidence.flagged.desc(), Evidence.id.desc()).limit(25).all()
    doc_ids = {e.document_id for e in ev_rows}
    doc_map = {d.id: d.filename for d in db.query(Document).filter(Document.id.in_(list(doc_ids))).all()} if doc_ids else {}
    flagged_evidence = [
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
            flagged=bool(getattr(ev, "flagged", False)),
            flagged_reason=getattr(ev, "flagged_reason", None),
            verified_by=getattr(ev, "verified_by", None),
            verified_at=getattr(ev, "verified_at", None),
            verification_notes=getattr(ev, "verification_notes", None),
            created_at=ev.created_at,
        )
        for ev in ev_rows
    ]
    open_conflicts = [ConflictItemResponse.model_validate(c) for c in conf_q.order_by(ConflictItem.id.desc()).limit(25).all()]

    return {
        "pending": pending,
        "approved": approved,
        "rejected": rejected,
        "flagged_evidence": flagged_evidence,
        "open_conflicts": open_conflicts,
        "total_reviews": len(pending) + len(approved) + len(rejected),
    }

