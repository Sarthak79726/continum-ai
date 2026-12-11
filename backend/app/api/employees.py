import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

logger = logging.getLogger("continuum.employees")

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access
from app.models.all_models import (
    AuditLog, User, UserRole, Project, ProjectMembership, EmployeeProfile, EmployeeHandover,
    ContinuationActionItem, HandoverLifecycleStatus
)
from app.schemas.all_schemas import (
    EmployeeProfileCreate, EmployeeProfileUpdate, EmployeeProfileResponse,
    EmployeePassportResponse, ContinuationActionItemResponse,
    HandoverInitiateRequest, HandoverAcknowledgeRequest, HandoverTransitionRequest,
    EmployeeHandoverResponse, IncomingWorkspaceResponse,
)
from app.services.employee_passport.passport_service import passport_service

router = APIRouter(prefix="/employees", tags=["Employees & Knowledge Passports"])

@router.get("/project/{project_id}", response_model=List[EmployeeProfileResponse])
def list_project_employees(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """List all employees associated with a project."""
    check_project_access(project_id, current_user, db)
    employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()
    results = []
    for emp in employees:
        succ_name = None
        if emp.assigned_successor_id:
            succ = db.query(EmployeeProfile).filter(EmployeeProfile.id == emp.assigned_successor_id).first()
            if succ:
                succ_name = succ.name
        res = EmployeeProfileResponse.model_validate(emp)
        res.successor_name = succ_name
        results.append(res)
    return results


@router.get("/project/{project_id}/handovers", response_model=List[EmployeeHandoverResponse])
def list_project_employee_handovers(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all explicit directional employee handovers (departing -> successor) for a project."""
    check_project_access(project_id, current_user, db)
    return passport_service.list_project_handovers(project_id, db)


@router.get("/project/{project_id}/incoming-workspace", response_model=IncomingWorkspaceResponse)
def get_project_incoming_workspace(
    project_id: int,
    handover_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Returns the Incoming Workspace payload scoped strictly to the selected directional handover
    and compiled exclusively from the departing employee's reconstructed knowledge.
    """
    check_project_access(project_id, current_user, db)
    try:
        return passport_service.get_incoming_workspace(project_id=project_id, db=db, handover_id=handover_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/handovers/{handover_id}/complete", response_model=EmployeeHandoverResponse)
def complete_employee_handover(
    handover_id: int,
    req: Optional[HandoverAcknowledgeRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Marks an already-acknowledged handover as formally COMPLETED."""
    handover = db.query(EmployeeHandover).filter(EmployeeHandover.id == handover_id).first()
    if not handover:
        raise HTTPException(status_code=404, detail="Handover not found")

    check_project_access(
        handover.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    try:
        res = passport_service.complete_handover(
            handover_id=handover_id,
            project_id=handover.project_id,
            comments=req.comments if req else None,
            db=db,
            actor_user=current_user,
        )
        db.add(
            AuditLog(
                user_id=current_user.id,
                project_id=handover.project_id,
                action="HANDOVER_COMPLETED",
                details=f"Handover #{handover_id} marked COMPLETED by {current_user.name}.",
            )
        )
        db.commit()
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/handovers/{handover_id}/transition", response_model=EmployeeHandoverResponse)
def transition_employee_handover(
    handover_id: int,
    req: HandoverTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manager/admin lifecycle transition (submit_review, approve, request_changes, reopen, cancel)."""
    handover = db.query(EmployeeHandover).filter(EmployeeHandover.id == handover_id).first()
    if not handover:
        raise HTTPException(status_code=404, detail="Handover not found")

    check_project_access(
        handover.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    try:
        res = passport_service.transition_handover(
            handover_id=handover_id,
            project_id=handover.project_id,
            action=req.action,
            comments=req.comments,
            db=db,
            actor_user=current_user,
        )
        db.add(
            AuditLog(
                user_id=current_user.id,
                project_id=handover.project_id,
                action="HANDOVER_TRANSITION",
                details=f"Handover #{handover_id} transitioned via '{req.action}' by {current_user.name}.",
            )
        )
        db.commit()
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

def _validate_project_user_link(project: Project, user_id: Optional[int], db: Session) -> None:
    if user_id is None:
        return
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Linked user account not found.")
    if project.owner_id == user_id:
        return
    is_member = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project.id,
        ProjectMembership.user_id == user_id,
    ).first()
    if not is_member:
        raise HTTPException(
            status_code=400,
            detail="Linked user must already be an owner or member of this project.",
        )

def _validate_project_successor(project_id: int, employee_id: Optional[int], successor_id: Optional[int], db: Session) -> Optional[str]:
    if successor_id is None:
        return None
    if employee_id is not None and successor_id == employee_id:
        raise HTTPException(status_code=400, detail="An employee cannot be assigned as their own successor.")
    succ = db.query(EmployeeProfile).filter(
        EmployeeProfile.id == successor_id,
        EmployeeProfile.project_id == project_id,
    ).first()
    if not succ:
        raise HTTPException(status_code=400, detail="Successor employee does not belong to this project.")
    return succ.name

@router.post("/project/{project_id}", response_model=EmployeeProfileResponse)
def create_employee_profile(
    project_id: int,
    emp_in: EmployeeProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new employee profile under a project (supports zero-commit new joiners & optional work email linking)."""
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )
    resolved_user_id = emp_in.user_id
    if resolved_user_id is None and emp_in.email:
        email_clean = emp_in.email.strip().lower()
        matched_user = db.query(User).filter(User.email == email_clean).first()
        if matched_user:
            resolved_user_id = matched_user.id
            if project.owner_id != matched_user.id:
                existing_m = db.query(ProjectMembership).filter(
                    ProjectMembership.project_id == project.id,
                    ProjectMembership.user_id == matched_user.id,
                ).first()
                if not existing_m:
                    req_role = (emp_in.project_role or UserRole.INCOMING_MEMBER.value).strip().upper()
                    if req_role not in (
                        UserRole.PROJECT_MANAGER.value,
                        UserRole.TEAM_MEMBER.value,
                        UserRole.INCOMING_MEMBER.value,
                    ):
                        req_role = UserRole.INCOMING_MEMBER.value
                    db.add(ProjectMembership(project_id=project.id, user_id=matched_user.id, role=req_role))
                    db.flush()

    _validate_project_user_link(project, resolved_user_id, db)
    succ_name = _validate_project_successor(project_id, None, emp_in.assigned_successor_id, db)

    emp = EmployeeProfile(
        project_id=project_id,
        user_id=resolved_user_id,
        name=emp_in.name,
        employee_id_code=emp_in.employee_id_code,
        role_title=emp_in.role_title,
        department=emp_in.department or "Engineering",
        responsibilities=emp_in.responsibilities or [],
        date_joined=emp_in.date_joined,
        handover_status=emp_in.handover_status or HandoverLifecycleStatus.ACTIVE.value,
        assigned_successor_id=emp_in.assigned_successor_id,
        contribution_summary=emp_in.contribution_summary
    )
    db.add(emp)
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="EMPLOYEE_PROFILE_CREATED",
            details=f"Added employee profile '{emp.name}' ({emp.role_title}) to '{project.name}'.",
        )
    )
    db.commit()
    db.refresh(emp)
    res = EmployeeProfileResponse.model_validate(emp)
    res.successor_name = succ_name
    return res

@router.delete("/{employee_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_employee_profile(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an employee profile cleanly while preserving project integrity."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    check_project_access(
        emp.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    db.query(EmployeeProfile).filter(
        EmployeeProfile.project_id == emp.project_id,
        EmployeeProfile.assigned_successor_id == employee_id,
    ).update({"assigned_successor_id": None})
    db.query(EmployeeHandover).filter(
        (EmployeeHandover.departing_employee_id == employee_id)
        | (EmployeeHandover.successor_employee_id == employee_id)
    ).delete(synchronize_session=False)
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=emp.project_id,
            action="EMPLOYEE_PROFILE_DELETED",
            details=f"Removed employee profile '{emp.name}' (id={employee_id}).",
        )
    )
    db.delete(emp)
    db.commit()
    return None

@router.get("/{employee_id}", response_model=EmployeeProfileResponse)
def get_employee_profile(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve an employee profile."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    
    check_project_access(emp.project_id, current_user, db)

    succ_name = None
    if emp.assigned_successor_id:
        succ = db.query(EmployeeProfile).filter(
            EmployeeProfile.id == emp.assigned_successor_id,
            EmployeeProfile.project_id == emp.project_id,
        ).first()
        if succ:
            succ_name = succ.name
    res = EmployeeProfileResponse.model_validate(emp)
    res.successor_name = succ_name
    return res

@router.put("/{employee_id}", response_model=EmployeeProfileResponse)
def update_employee_profile(
    employee_id: int,
    emp_update: EmployeeProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update employee metadata, role, or successor."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    project = check_project_access(
        emp.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    updates = emp_update.model_dump(exclude_unset=True)
    if "user_id" in updates:
        _validate_project_user_link(project, updates["user_id"], db)
    if "assigned_successor_id" in updates:
        _validate_project_successor(emp.project_id, emp.id, updates["assigned_successor_id"], db)

    for field, val in updates.items():
        setattr(emp, field, val)

    db.commit()
    db.refresh(emp)
    res = EmployeeProfileResponse.model_validate(emp)
    if emp.assigned_successor_id:
        succ = db.query(EmployeeProfile).filter(
            EmployeeProfile.id == emp.assigned_successor_id,
            EmployeeProfile.project_id == emp.project_id,
        ).first()
        res.successor_name = succ.name if succ else None
    return res

def _log_passport_validation_error(action: str, employee_id: int, ve: ValidationError) -> None:
    """Log safe Pydantic field paths and error types without exposing confidential payload values."""
    safe_errors = [
        {
            "field": ".".join(str(p) for p in err.get("loc", ())),
            "type": err.get("type", "validation_error"),
        }
        for err in ve.errors()
    ]
    logger.error(
        "%s validation failed for employee_id=%s: %s",
        action,
        employee_id,
        safe_errors,
    )


@router.get("/{employee_id}/passport", response_model=EmployeePassportResponse)
def get_employee_passport(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retrieve the complete technical Employee Knowledge Passport, compiling work timeline,
    commits, PRs, API inventory, database schema, bugs & technical debt, blockers,
    and continuation action items.
    """
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    check_project_access(emp.project_id, current_user, db)

    try:
        data = passport_service.get_full_passport(employee_id, db)
        EmployeePassportResponse.model_validate(data)
        return data
    except ValidationError as ve:
        _log_passport_validation_error("Passport response", employee_id, ve)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Employee passport data failed schema validation.",
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

from app.services.job_runner import create_job, submit_background_job


@router.post("/{employee_id}/reconstruct/async")
def reconstruct_employee_knowledge_async(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Queue asynchronous background reconstruction for an Employee Passport."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")
    check_project_access(
        emp.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value],
    )
    job = create_job(
        db,
        job_type="reconstruct_employee",
        user_id=current_user.id,
        project_id=emp.project_id,
        target_id=employee_id,
        current_step=f"Queued knowledge reconstruction for {emp.name}",
    )
    emp_name = emp.name
    proj_id = emp.project_id

    def _worker(job_db: Session, progress_cb):
        progress_cb(25, f"Collecting commits, PRs, AST APIs & evidence for {emp_name}...")
        passport_service.reconstruct_employee_knowledge(employee_id, job_db)
        progress_cb(90, "Rebuilding Knowledge Graph and continuity plan...")
        return {"status": "completed", "employee_id": employee_id, "project_id": proj_id, "message": f"Reconstructed passport for {emp_name}"}

    submit_background_job(job_id=job.id, worker_fn=_worker)
    return {"status": "queued", "job_id": job.id, "employee_id": employee_id, "message": f"Reconstruction queued for {emp_name}."}


@router.post("/{employee_id}/reconstruct", response_model=EmployeePassportResponse)
def reconstruct_employee_knowledge(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Trigger end-to-end knowledge reconstruction for an employee, analyzing
    authorized project evidence, code changes, and task history.
    """
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    check_project_access(
        emp.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value]
    )

    try:
        data = passport_service.reconstruct_employee_knowledge(employee_id, db)
        EmployeePassportResponse.model_validate(data)
        return data
    except ValidationError as ve:
        _log_passport_validation_error("Passport reconstruction", employee_id, ve)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Reconstructed passport data failed schema validation.",
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as exc:
        logger.error(
            "Passport reconstruction failed for employee_id=%s: %s",
            employee_id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Knowledge reconstruction failed safely; existing passport state preserved.",
        )

@router.post("/{employee_id}/handover/initiate")
def initiate_employee_handover(
    employee_id: int,
    req: HandoverInitiateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Initiate handover process for a departing employee to a designated successor."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    check_project_access(
        emp.project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    if req.departing_employee_id is not None and req.departing_employee_id != employee_id:
        raise HTTPException(
            status_code=400,
            detail="departing_employee_id in request body does not match endpoint employee_id.",
        )

    try:
        data = passport_service.initiate_handover(
            project_id=emp.project_id,
            departing_id=employee_id,
            successor_id=req.successor_id,
            notes=req.notes,
            db=db,
            initiated_by_user_id=current_user.id,
        )
        return {"status": "success", "message": "Handover initiated and knowledge reconstructed", "data": data}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/{employee_id}/handover/acknowledge")
def acknowledge_employee_handover(
    employee_id: int,
    req: HandoverAcknowledgeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Acknowledge receipt of handover by the authorized incoming successor or manager."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    check_project_access(emp.project_id, current_user, db)

    try:
        res = passport_service.acknowledge_handover(
            employee_id=employee_id,
            comments=req.comments,
            db=db,
            handover_id=req.handover_id,
            actor_user=current_user,
        )
        return res
    except PermissionError as pe:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(pe))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/{employee_id}/actions", response_model=List[ContinuationActionItemResponse])
def get_employee_continuation_actions(
    employee_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve continuation action items for an employee transition."""
    emp = db.query(EmployeeProfile).filter(EmployeeProfile.id == employee_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    check_project_access(emp.project_id, current_user, db)

    actions = db.query(ContinuationActionItem).filter(
        ContinuationActionItem.departing_employee_id == employee_id
    ).all()
    return actions

@router.put("/actions/{action_id}/toggle", response_model=ContinuationActionItemResponse)
def toggle_continuation_action(
    action_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Toggle completion status of an incoming developer continuation checklist item."""
    from datetime import datetime, timezone
    act = db.query(ContinuationActionItem).filter(ContinuationActionItem.id == action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail="Action item not found")

    check_project_access(
        act.project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value, UserRole.TEAM_MEMBER.value, UserRole.INCOMING_MEMBER.value],
    )

    act.is_completed = not act.is_completed
    act.completed_at = datetime.now(timezone.utc) if act.is_completed else None
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=act.project_id,
            action="CONTINUATION_TASK_TOGGLED",
            details=f"Toggled continuation task #{act.id} ('{act.title[:100]}') -> {'completed' if act.is_completed else 'pending'}.",
        )
    )
    db.commit()
    db.refresh(act)
    return act


@router.put("/actions/{action_id}", response_model=ContinuationActionItemResponse)
def update_continuation_action(
    action_id: int,
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update notes, priority, title, or description on a continuation checklist item."""
    act = db.query(ContinuationActionItem).filter(ContinuationActionItem.id == action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail="Action item not found")
    check_project_access(act.project_id, current_user, db)

    if "notes" in payload:
        act.notes = (payload.get("notes") or "").strip() or None
    if payload.get("title"):
        act.title = str(payload["title"]).strip()[:255]
    if "description" in payload:
        act.description = (payload.get("description") or "").strip() or None
    if payload.get("priority"):
        act.priority = str(payload["priority"]).strip().lower()[:40]

    db.commit()
    db.refresh(act)
    return act


@router.get("/actions/{action_id}/comments")
def list_continuation_action_comments(
    action_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.all_models import ContinuationTaskComment
    act = db.query(ContinuationActionItem).filter(ContinuationActionItem.id == action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail="Action item not found")
    check_project_access(act.project_id, current_user, db)
    rows = (
        db.query(ContinuationTaskComment)
        .filter(ContinuationTaskComment.action_id == action_id)
        .order_by(ContinuationTaskComment.created_at.asc())
        .all()
    )
    return [
        {"id": r.id, "action_id": r.action_id, "author_name": r.author_name, "comment": r.comment, "created_at": r.created_at}
        for r in rows
    ]


@router.post("/actions/{action_id}/comments", status_code=status.HTTP_201_CREATED)
def add_continuation_action_comment(
    action_id: int,
    payload: Dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.all_models import ContinuationTaskComment
    act = db.query(ContinuationActionItem).filter(ContinuationActionItem.id == action_id).first()
    if not act:
        raise HTTPException(status_code=404, detail="Action item not found")
    check_project_access(act.project_id, current_user, db)
    text = str(payload.get("comment") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Comment cannot be empty.")
    row = ContinuationTaskComment(
        action_id=action_id,
        project_id=act.project_id,
        author_id=current_user.id,
        author_name=current_user.name,
        comment=text,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "action_id": row.action_id, "author_name": row.author_name, "comment": row.comment, "created_at": row.created_at}


@router.get("/handovers/{handover_id}/snapshot")
def get_handover_snapshot(
    handover_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.models.all_models import HandoverSnapshot
    handover = db.query(EmployeeHandover).filter(EmployeeHandover.id == handover_id).first()
    if not handover:
        raise HTTPException(status_code=404, detail="Handover not found")
    check_project_access(handover.project_id, current_user, db)
    snap = (
        db.query(HandoverSnapshot)
        .filter(HandoverSnapshot.handover_id == handover_id)
        .order_by(HandoverSnapshot.id.desc())
        .first()
    )
    if not snap:
        raise HTTPException(status_code=404, detail="No snapshot captured for this handover yet.")
    return {
        "id": snap.id,
        "handover_id": snap.handover_id,
        "snapshot_reason": snap.snapshot_reason,
        "created_at": snap.created_at,
        "snapshot": snap.snapshot_json,
    }

