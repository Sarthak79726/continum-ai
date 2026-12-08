from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Body, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, is_demo_account
from app.core.security import get_password_hash, validate_password_strength
from app.models.all_models import (
    Project, ProjectMembership, User, UserRole, AuditLog, EmployeeProfile, HandoverLifecycleStatus
)
from app.schemas.all_schemas import ProjectMemberAdd, ProjectMemberResponse, ProjectMemberRoleUpdate

router = APIRouter(tags=["Team & Access Management"])


class TeamInviteRequest(BaseModel):
    name: str
    email: str
    password: Optional[str] = None
    role: str = "INCOMING_MEMBER"
    role_title: Optional[str] = None
    create_employee_profile: bool = True

ASSIGNABLE_PROJECT_ROLES = {
    UserRole.PROJECT_MANAGER.value,
    UserRole.TEAM_MEMBER.value,
    UserRole.INCOMING_MEMBER.value,
}

@router.get("/projects/{project_id}/members", response_model=List[ProjectMemberResponse])
def get_project_members(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(project_id, current_user, db)

    memberships = (
        db.query(ProjectMembership)
        .options(selectinload(ProjectMembership.user))
        .filter(ProjectMembership.project_id == project.id)
        .all()
    )

    result = []
    # Include owner first
    if project.owner:
        result.append(ProjectMemberResponse(
            id=0,
            user_id=project.owner.id,
            project_id=project.id,
            name=f"{project.owner.name} (Project Owner)",
            email=project.owner.email,
            role="PROJECT_MANAGER",
            created_at=project.created_at
        ))

    for m in memberships:
        if m.user_id != project.owner_id and m.user:
            result.append(ProjectMemberResponse(
                id=m.id,
                user_id=m.user_id,
                project_id=m.project_id,
                name=m.user.name,
                email=m.user.email,
                role=m.role,
                created_at=m.created_at
            ))

    return result

@router.post("/projects/{project_id}/members", response_model=ProjectMemberResponse, status_code=status.HTTP_201_CREATED)
def add_project_member(
    project_id: int,
    member_in: ProjectMemberAdd,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    user = db.query(User).filter(User.email == member_in.email.strip().lower()).first()
    if not user:
        raise HTTPException(status_code=404, detail=f"No user found with email '{member_in.email}'")

    if is_demo_account(user) and not project.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Shared demo accounts cannot be added to private user projects.",
        )

    requested_role = (member_in.role or UserRole.TEAM_MEMBER.value).strip().upper()
    if requested_role not in ASSIGNABLE_PROJECT_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid project role '{requested_role}'. Allowed: {sorted(ASSIGNABLE_PROJECT_ROLES)}",
        )

    existing = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project.id,
        ProjectMembership.user_id == user.id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="User is already a member of this project")

    membership = ProjectMembership(
        project_id=project.id,
        user_id=user.id,
        role=requested_role
    )
    db.add(membership)

    audit = AuditLog(
        user_id=current_user.id,
        project_id=project.id,
        action="MEMBER_ADDED",
        details=f"Added '{user.name}' ({user.email}) as {requested_role} to '{project.name}'."
    )
    db.add(audit)
    db.commit()
    db.refresh(membership)

    return ProjectMemberResponse(
        id=membership.id,
        user_id=membership.user_id,
        project_id=membership.project_id,
        name=user.name,
        email=user.email,
        role=membership.role,
        created_at=membership.created_at
    )

@router.put("/projects/{project_id}/members/{user_id}", response_model=ProjectMemberResponse)
def update_project_member_role(
    project_id: int,
    user_id: int,
    role: Optional[str] = Query(default=None),
    role_body: Optional[ProjectMemberRoleUpdate] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )
    if user_id == project.owner_id:
        raise HTTPException(status_code=400, detail="Cannot change project owner's role via membership endpoint.")

    raw_role = (role_body.role if role_body else role) or ""
    requested_role = raw_role.strip().upper()
    if requested_role not in ASSIGNABLE_PROJECT_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid project role '{requested_role}'. Allowed: {sorted(ASSIGNABLE_PROJECT_ROLES)}"
        )

    membership = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project.id,
        ProjectMembership.user_id == user_id
    ).first()
    if not membership or not membership.user:
        raise HTTPException(status_code=404, detail="Membership record not found")

    prev_role = membership.role
    membership.role = requested_role
    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="MEMBER_ROLE_UPDATED",
            details=f"Updated '{membership.user.name}' role from {prev_role} to {requested_role}.",
        )
    )
    db.commit()
    db.refresh(membership)
    return ProjectMemberResponse(
        id=membership.id,
        user_id=membership.user_id,
        project_id=membership.project_id,
        name=membership.user.name,
        email=membership.user.email,
        role=membership.role,
        created_at=membership.created_at,
    )


@router.post("/projects/{project_id}/members/invite", response_model=Dict[str, Any], status_code=status.HTTP_201_CREATED)
def invite_or_register_project_member(
    project_id: int,
    req: TeamInviteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Invite existing user or register & assign a new project member (including zero-commit successors)."""
    project = check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    clean_email = (req.email or "").strip().lower()
    if "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Valid email address is required.")

    requested_role = (req.role or UserRole.INCOMING_MEMBER.value).strip().upper()
    if requested_role not in ASSIGNABLE_PROJECT_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid project role '{requested_role}'.")

    user = db.query(User).filter(User.email == clean_email).first()
    created_new_user = False
    if not user:
        if not req.password:
            raise HTTPException(status_code=400, detail="Initial password is required when registering a new employee account.")
        try:
            validate_password_strength(req.password)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
        user = User(
            name=(req.name or clean_email.split("@")[0]).strip()[:100],
            email=clean_email[:120],
            password_hash=get_password_hash(req.password),
            role=requested_role if requested_role == UserRole.INCOMING_MEMBER.value else UserRole.TEAM_MEMBER.value,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        created_new_user = True

    if is_demo_account(user) and not project.is_demo:
        raise HTTPException(status_code=403, detail="Shared demo account cannot be added to private projects.")

    existing = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project.id,
        ProjectMembership.user_id == user.id,
    ).first()
    if existing:
        existing.role = requested_role
        membership = existing
    else:
        membership = ProjectMembership(project_id=project.id, user_id=user.id, role=requested_role)
        db.add(membership)
        db.flush()

    emp_profile = db.query(EmployeeProfile).filter(
        EmployeeProfile.project_id == project.id,
        (EmployeeProfile.user_id == user.id) | (EmployeeProfile.name == user.name),
    ).first()
    if req.create_employee_profile and not emp_profile:
        emp_profile = EmployeeProfile(
            project_id=project.id,
            user_id=user.id,
            name=user.name,
            role_title=req.role_title or ("Incoming Successor Engineer" if requested_role == UserRole.INCOMING_MEMBER.value else "Software Engineer"),
            department="Engineering",
            handover_status=HandoverLifecycleStatus.ACTIVE.value,
            contribution_summary="Assigned team member registered via Continuum AI team governance.",
        )
        db.add(emp_profile)
        db.flush()

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="MEMBER_INVITED_OR_ASSIGNED",
            details=f"{'Registered & assigned' if created_new_user else 'Assigned'} {user.email} as {requested_role}.",
        )
    )
    db.commit()
    db.refresh(membership)

    return {
        "member": ProjectMemberResponse(
            id=membership.id,
            user_id=user.id,
            project_id=project.id,
            name=user.name,
            email=user.email,
            role=membership.role,
            created_at=membership.created_at,
        ),
        "employee_profile_id": emp_profile.id if emp_profile else None,
        "created_user": created_new_user,
    }


@router.get("/projects/{project_id}/members/audit")
def get_project_member_audit(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = check_project_access(
        project_id,
        current_user,
        db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value],
    )
    logs = (
        db.query(AuditLog)
        .options(selectinload(AuditLog.user))
        .filter(
            AuditLog.project_id == project.id,
            AuditLog.action.in_([
                "MEMBER_ADDED",
                "MEMBER_ROLE_UPDATED",
                "MEMBER_REMOVED",
                "MEMBER_INVITED_OR_ASSIGNED",
                "ACCESS_DENIED_INSUFFICIENT_PROJECT_ROLE",
            ]),
        )
        .order_by(AuditLog.created_at.desc())
        .limit(40)
        .all()
    )
    return [
        {
            "id": l.id,
            "action": l.action,
            "details": l.details,
            "user_name": l.user.name if l.user else "System",
            "created_at": l.created_at,
        }
        for l in logs
    ]

@router.delete("/projects/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_project_member(
    project_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = check_project_access(
        project_id, current_user, db,
        allowed_roles=[UserRole.ADMIN.value, UserRole.PROJECT_MANAGER.value]
    )

    if user_id == project.owner_id:
        raise HTTPException(status_code=400, detail="Cannot remove project owner from membership.")

    membership = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project.id,
        ProjectMembership.user_id == user_id
    ).first()
    if not membership:
        raise HTTPException(status_code=404, detail="Membership record not found")

    db.add(
        AuditLog(
            user_id=current_user.id,
            project_id=project.id,
            action="MEMBER_REMOVED",
            details=f"Removed user ID {user_id} from '{project.name}'.",
        )
    )
    db.delete(membership)
    db.commit()
    return None

