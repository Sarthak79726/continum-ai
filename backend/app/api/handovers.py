import json
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Response, Body
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, get_effective_project_role
from app.models.all_models import (
    HandoverReport, Review, Project, User, UserRole, ReportStatus, AuditLog,
    EmployeeProfile, EmployeeHandover, HandoverReviewComment,
)
from app.schemas.all_schemas import (
    HandoverCreate, HandoverUpdate, HandoverResponse, ReviewCreate, ReviewResponse
)
from app.services.handover_generator.generator import build_handover_content
from app.services.handover_generator.pdf_exporter import generate_handover_pdf

router = APIRouter(tags=["Handover Reports & Review Centre"])

@router.post("/projects/{project_id}/handovers", response_model=HandoverResponse, status_code=status.HTTP_201_CREATED)
def generate_handover_report(
    project_id: int,
    req: HandoverCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value]
    )

    # Compute monotonically increasing version number safe against prior deletions
    last_report = (
        db.query(HandoverReport)
        .filter(HandoverReport.project_id == project.id)
        .order_by(HandoverReport.version.desc())
        .first()
    )
    version = (last_report.version if last_report else 0) + 1

    departing_id = req.departing_employee_id
    successor_id = req.successor_employee_id

    if req.handover_id is not None:
        h = (
            db.query(EmployeeHandover)
            .filter(EmployeeHandover.id == req.handover_id, EmployeeHandover.project_id == project.id)
            .first()
        )
        if not h:
            raise HTTPException(status_code=404, detail="Handover record not found in this project")
        departing_id = h.departing_employee_id
        successor_id = h.successor_employee_id
    else:
        if departing_id is not None:
            dep_emp = (
                db.query(EmployeeProfile)
                .filter(EmployeeProfile.id == departing_id, EmployeeProfile.project_id == project.id)
                .first()
            )
            if not dep_emp:
                raise HTTPException(status_code=400, detail="Departing employee does not belong to this project")
            if successor_id is None:
                successor_id = dep_emp.assigned_successor_id
        if successor_id is not None:
            succ_emp = (
                db.query(EmployeeProfile)
                .filter(EmployeeProfile.id == successor_id, EmployeeProfile.project_id == project.id)
                .first()
            )
            if not succ_emp:
                raise HTTPException(status_code=400, detail="Successor employee does not belong to this project")
        if departing_id is None:
            latest_h = (
                db.query(EmployeeHandover)
                .filter(EmployeeHandover.project_id == project.id)
                .order_by(EmployeeHandover.updated_at.desc(), EmployeeHandover.id.desc())
                .first()
            )
            if latest_h:
                departing_id = latest_h.departing_employee_id
                successor_id = successor_id or latest_h.successor_employee_id

    content = build_handover_content(
        db=db,
        project=project,
        view_mode=req.view_mode or "incoming_member_view",
        creator_name=current_user.name,
        departing_employee_id=departing_id,
        successor_employee_id=successor_id,
    )

    report_title = req.title or f"Knowledge Handover & Continuity Plan — {project.name} (v{version})"

    report = HandoverReport(
        project_id=project.id,
        created_by=current_user.id,
        title=report_title,
        report_content=content,
        status=ReportStatus.PENDING_REVIEW.value,
        version=version,
        view_mode=req.view_mode or "incoming_member_view",
        departing_employee_id=departing_id,
        successor_id=successor_id,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    audit = AuditLog(
        user_id=current_user.id,
        project_id=project.id,
        action="HANDOVER_REPORT_GENERATED",
        details=f"Generated Handover Report v{version} for '{project.name}'."
    )
    db.add(audit)
    db.commit()

    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=current_user.name,
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=[]
    )

@router.get("/projects/{project_id}/handovers", response_model=List[HandoverResponse])
def list_project_handovers(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(project_id, current_user, db)
    eff_role = get_effective_project_role(project.id, current_user, db)
    query = db.query(HandoverReport).filter(HandoverReport.project_id == project.id)
    if eff_role == UserRole.INCOMING_MEMBER.value:
        query = query.filter(HandoverReport.status == ReportStatus.APPROVED.value)

    reports = query.order_by(HandoverReport.version.desc()).all()

    result = []
    for r in reports:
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
        result.append(HandoverResponse(
            id=r.id,
            project_id=r.project_id,
            project_name=project.name,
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
        ))
    return result

@router.get("/handovers/{report_id}", response_model=HandoverResponse)
def get_handover_report(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    project = check_project_access(report.project_id, current_user, db)
    eff_role = get_effective_project_role(project.id, current_user, db)

    if eff_role == UserRole.INCOMING_MEMBER.value and report.status != ReportStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming team members can only access approved handover reports."
        )

    reviews_list = [
        ReviewResponse(
            id=rev.id,
            report_id=rev.report_id,
            reviewer_id=rev.reviewer_id,
            reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
            action=rev.action,
            comments=rev.comments,
            created_at=rev.created_at
        ) for rev in report.reviews
    ]

    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=report.creator.name if report.creator else "Unknown",
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=reviews_list
    )

@router.put("/handovers/{report_id}", response_model=HandoverResponse)
def update_handover_report(
    report_id: int,
    report_in: HandoverUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    project = check_project_access(
        report.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    if report.status == ReportStatus.APPROVED.value:
        raise HTTPException(
            status_code=400,
            detail="Approved handover reports are immutable. Generate a new version or reopen review first.",
        )

    if report_in.title is not None:
        report.title = report_in.title
    if report_in.report_content is not None:
        report.report_content = report_in.report_content
    if report_in.status is not None:
        valid_statuses = {s.value for s in ReportStatus}
        if report_in.status not in valid_statuses:
            raise HTTPException(status_code=400, detail=f"Invalid report status. Allowed: {sorted(valid_statuses)}")
        report.status = report_in.status

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="HANDOVER_REPORT_UPDATED",
            details=f"Updated handover report '{report.title}' (v{report.version}).",
        )
    )
    db.commit()
    db.refresh(report)

    reviews_list = [
        ReviewResponse(
            id=rev.id,
            report_id=rev.report_id,
            reviewer_id=rev.reviewer_id,
            reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
            action=rev.action,
            comments=rev.comments,
            created_at=rev.created_at,
        )
        for rev in report.reviews
    ]

    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=report.creator.name if report.creator else "Unknown",
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=reviews_list
    )

@router.post("/handovers/{report_id}/approve", response_model=HandoverResponse)
def approve_handover_report(
    report_id: int,
    rev_in: ReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    project = check_project_access(
        report.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    report.status = ReportStatus.APPROVED.value
    if isinstance(report.report_content, dict):
        rc = dict(report.report_content)
        meta = dict(rc.get("metadata") or {})
        meta["status"] = "approved"
        rc["metadata"] = meta
        report.report_content = rc

    review = Review(
        report_id=report.id,
        reviewer_id=current_user.id,
        action="APPROVED",
        comments=rev_in.comments or "Report thoroughly inspected, claims verified against source documents, and approved."
    )
    db.add(review)

    audit = AuditLog(
        user_id=current_user.id,
        project_id=project.id,
        action="HANDOVER_APPROVED",
        details=f"Handover report '{report.title}' marked APPROVED by {current_user.name}."
    )
    db.add(audit)
    db.commit()
    db.refresh(report)

    reviews_list = [
        ReviewResponse(
            id=rev.id,
            report_id=rev.report_id,
            reviewer_id=rev.reviewer_id,
            reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
            action=rev.action,
            comments=rev.comments,
            created_at=rev.created_at
        ) for rev in report.reviews
    ]

    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=report.creator.name if report.creator else "Unknown",
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=reviews_list
    )

@router.post("/handovers/{report_id}/reject", response_model=HandoverResponse)
def reject_handover_report(
    report_id: int,
    rev_in: ReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    project = check_project_access(
        report.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    report.status = ReportStatus.REJECTED.value
    if isinstance(report.report_content, dict):
        rc = dict(report.report_content)
        meta = dict(rc.get("metadata") or {})
        meta["status"] = "rejected"
        rc["metadata"] = meta
        report.report_content = rc

    review = Review(
        report_id=report.id,
        reviewer_id=current_user.id,
        action="REJECTED",
        comments=rev_in.comments or "Report returned for revisions. Inconsistencies or missing context identified."
    )
    db.add(review)

    audit = AuditLog(
        user_id=current_user.id,
        project_id=project.id,
        action="HANDOVER_REJECTED",
        details=f"Handover report '{report.title}' REJECTED with comments."
    )
    db.add(audit)
    db.commit()
    db.refresh(report)

    reviews_list = [
        ReviewResponse(
            id=rev.id,
            report_id=rev.report_id,
            reviewer_id=rev.reviewer_id,
            reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
            action=rev.action,
            comments=rev.comments,
            created_at=rev.created_at
        ) for rev in report.reviews
    ]

    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=report.creator.name if report.creator else "Unknown",
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=reviews_list
    )

@router.get("/handovers/{report_id}/pdf")
def export_handover_pdf(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    check_project_access(report.project_id, current_user, db)
    eff_role = get_effective_project_role(report.project_id, current_user, db)

    if eff_role == UserRole.INCOMING_MEMBER.value and report.status != ReportStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming team members can only export approved handover reports."
        )

    pdf_buffer = generate_handover_pdf(report.report_content)
    
    clean_filename = f"Continuum_Handover_{report.project_id}_v{report.version}.pdf"
    
    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename={clean_filename}"
        }
    )


@router.get("/handovers/{report_id}/markdown")
def export_handover_markdown(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export the 14-section structured handover report in portable Markdown format."""
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    check_project_access(report.project_id, current_user, db)
    eff_role = get_effective_project_role(report.project_id, current_user, db)
    if eff_role == UserRole.INCOMING_MEMBER.value and report.status != ReportStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming team members can only export approved handover reports.",
        )

    c = report.report_content or {}
    meta = c.get("metadata") or {}
    lines = [
        "**Continuum AI** — *People Change. Knowledge Continues.*",
        "",
        f"# {meta.get('report_title') or report.title}",
        "",
        f"- **Project**: {meta.get('project_name', report.project_id)}",
        f"- **Departing Employee**: {meta.get('departing_employee_name') or 'Project-Wide'}",
        f"- **Successor**: {meta.get('successor_employee_name') or 'Unassigned'}",
        f"- **Status**: {report.status} (v{report.version})",
        f"- **Generated At**: {meta.get('generated_at', '')}",
        "",
    ]
    for key, val in c.items():
        if key == "metadata" or not isinstance(val, dict):
            continue
        lines.append(f"## {val.get('title', key)}")
        lines.append("")
        for sub_k, sub_v in val.items():
            if sub_k == "title":
                continue
            if isinstance(sub_v, list):
                if not sub_v:
                    lines.append(f"- *{sub_k.replace('_', ' ')}*: None documented.")
                else:
                    for item in sub_v:
                        if isinstance(item, dict):
                            summary_bits = [f"{k}: {v}" for k, v in item.items() if v is not None and v != "" and not isinstance(v, (dict, list))]
                            lines.append(f"- " + " | ".join(summary_bits))
                        else:
                            lines.append(f"- {item}")
            elif sub_v:
                lines.append(f"- **{sub_k.replace('_', ' ').title()}**: {sub_v}")
        lines.append("")

    md_text = "\n".join(lines)
    clean_filename = f"Continuum_Handover_{report.project_id}_v{report.version}.md"
    return Response(
        content=md_text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={clean_filename}"},
    )


@router.post("/handovers/{report_id}/reopen", response_model=HandoverResponse)
def reopen_handover_report(
    report_id: int,
    rev_in: ReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Explicitly reopen an approved or rejected handover dossier back into pending_review."""
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")

    project = check_project_access(
        report.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    report.status = ReportStatus.PENDING_REVIEW.value
    if isinstance(report.report_content, dict):
        rc = dict(report.report_content)
        meta = dict(rc.get("metadata") or {})
        meta["status"] = "pending_review"
        rc["metadata"] = meta
        report.report_content = rc
    db.add(
        Review(
            report_id=report.id,
            reviewer_id=current_user.id,
            action="REOPENED",
            comments=rev_in.comments or "Handover report reopened for verification/updates.",
        )
    )
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="HANDOVER_REOPENED",
            details=f"Handover report '{report.title}' (v{report.version}) reopened by {current_user.name}.",
        )
    )
    db.commit()
    db.refresh(report)

    reviews_list = [
        ReviewResponse(
            id=rev.id,
            report_id=rev.report_id,
            reviewer_id=rev.reviewer_id,
            reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
            action=rev.action,
            comments=rev.comments,
            created_at=rev.created_at,
        )
        for rev in report.reviews
    ]
    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=report.creator.name if report.creator else "Unknown",
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=reviews_list,
    )


@router.get("/handovers/{report_id}/json")
def export_handover_json(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export the structured handover dossier as sanitized JSON."""
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")
    check_project_access(report.project_id, current_user, db)
    eff_role = get_effective_project_role(report.project_id, current_user, db)
    if eff_role == UserRole.INCOMING_MEMBER.value and report.status != ReportStatus.APPROVED.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Incoming team members can only export approved handover reports.",
        )
    payload = {
        "id": report.id,
        "project_id": report.project_id,
        "title": report.title,
        "status": report.status,
        "version": report.version,
        "view_mode": report.view_mode,
        "departing_employee_id": report.departing_employee_id,
        "successor_id": report.successor_id,
        "report_content": report.report_content,
    }
    clean_filename = f"Continuum_Handover_{report.project_id}_v{report.version}.json"
    return Response(
        content=json.dumps(payload, indent=2, default=str),
        media_type="application/json",
        headers={"Content-Disposition": f"attachment; filename={clean_filename}"},
    )


@router.post("/handovers/{report_id}/request-changes", response_model=HandoverResponse)
def request_changes_handover_report(
    report_id: int,
    rev_in: ReviewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")
    project = check_project_access(
        report.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    report.status = ReportStatus.REJECTED.value
    comment_txt = (rev_in.comments or "").strip() or "Changes requested during peer review."
    db.add(Review(report_id=report.id, reviewer_id=current_user.id, action="REVISION_REQUESTED", comments=comment_txt))
    db.add(HandoverReviewComment(report_id=report.id, author_id=current_user.id, author_name=current_user.name, comment=comment_txt))
    db.add(AuditLog(user_id=current_user.id, project_id=project.id, action="HANDOVER_CHANGES_REQUESTED", details=comment_txt[:200]))
    db.commit()
    db.refresh(report)
    reviews_list = [
        ReviewResponse(
            id=rev.id,
            report_id=rev.report_id,
            reviewer_id=rev.reviewer_id,
            reviewer_name=rev.reviewer.name if rev.reviewer else "Unknown",
            action=rev.action,
            comments=rev.comments,
            created_at=rev.created_at,
        )
        for rev in report.reviews
    ]
    return HandoverResponse(
        id=report.id,
        project_id=report.project_id,
        project_name=project.name,
        created_by=report.created_by,
        creator_name=report.creator.name if report.creator else "Unknown",
        title=report.title,
        report_content=report.report_content,
        status=report.status,
        version=report.version,
        view_mode=report.view_mode,
        created_at=report.created_at,
        updated_at=report.updated_at,
        departing_employee_id=report.departing_employee_id,
        successor_id=report.successor_id,
        reviews=reviews_list,
    )


@router.get("/handovers/{report_id}/comments")
def list_handover_review_comments(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")
    check_project_access(report.project_id, current_user, db)
    rows = (
        db.query(HandoverReviewComment)
        .filter(HandoverReviewComment.report_id == report_id)
        .order_by(HandoverReviewComment.created_at.asc())
        .all()
    )
    return [{"id": r.id, "report_id": r.report_id, "author_name": r.author_name, "comment": r.comment, "created_at": r.created_at} for r in rows]


@router.post("/handovers/{report_id}/comments", status_code=status.HTTP_201_CREATED)
def add_handover_review_comment(
    report_id: int,
    payload: Dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = db.query(HandoverReport).filter(HandoverReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Handover report not found")
    check_project_access(report.project_id, current_user, db)
    txt = str(payload.get("comment") or "").strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Review comment cannot be empty.")
    row = HandoverReviewComment(
        report_id=report_id,
        author_id=current_user.id,
        author_name=current_user.name,
        comment=txt,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "report_id": row.report_id, "author_name": row.author_name, "comment": row.comment, "created_at": row.created_at}

