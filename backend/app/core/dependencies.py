from typing import List, Optional
from datetime import datetime, timezone
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.core.security import decode_access_token
from app.models.all_models import User, UserSession, Project, ProjectMembership, UserRole, AuditLog

DEMO_ACCOUNT_EMAILS = {"demo@continuum.ai"}

def is_demo_account(user: Optional[User]) -> bool:
    """Identifies shared demonstration accounts that must remain isolated from private user projects."""
    return bool(user and (user.email or "").strip().lower() in DEMO_ACCOUNT_EMAILS)

security_scheme = HTTPBearer(auto_error=False)

def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db)
) -> User:
    """
    Validates the bearer access token and returns the authenticated User.
    Rejects missing, expired, invalid, or deactivated user accounts.
    """
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    payload = decode_access_token(credentials.credentials)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    user_id_str = payload.get("sub")
    if not user_id_str:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token claims.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        user_id = int(user_id_str)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user identifier.",
        )
        
    session_id = payload.get("sid")
    if session_id is not None:
        try:
            sid_int = int(session_id)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid session identifier.",
            )
        row = (
            db.query(User, UserSession)
            .outerjoin(
                UserSession,
                (UserSession.user_id == User.id) & (UserSession.id == sid_int),
            )
            .filter(User.id == user_id)
            .first()
        )
        user = row[0] if row else None
        session = row[1] if row else None
    else:
        user = db.query(User).filter(User.id == user_id).first()
        session = None

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account no longer exists.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated. Please contact your system administrator.",
        )

    if session_id is not None:
        exp_dt = session.expires_at if session else None
        if exp_dt is not None and exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
        if not session or session.is_revoked or (exp_dt is not None and exp_dt < datetime.now(timezone.utc)):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has expired or been revoked. Please log in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return user

def require_role(allowed_roles: List[str]):
    """
    Dependency checking global user roles (e.g. ADMIN).
    Shared demo accounts are never permitted on administrative system endpoints.
    """
    def role_checker(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> User:
        if current_user.role == UserRole.ADMIN.value and not is_demo_account(current_user):
            return current_user
        if is_demo_account(current_user):
            audit = AuditLog(
                user_id=current_user.id,
                action="ACCESS_DENIED_DEMO_ROLE",
                details=f"Shared demo account blocked from privileged endpoint requiring {allowed_roles}.",
            )
            db.add(audit)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: Shared demo account cannot perform privileged system actions.",
            )
        if current_user.role not in allowed_roles:
            audit = AuditLog(
                user_id=current_user.id,
                action="ACCESS_DENIED_ROLE",
                details=f"User {current_user.email} (role: {current_user.role}) denied access. Required: {allowed_roles}."
            )
            db.add(audit)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: Required role in {allowed_roles}."
            )
        return current_user
    return role_checker

def check_project_access(
    project_id: int,
    user: User,
    db: Session,
    allowed_roles: Optional[List[str]] = None
) -> Project:
    """
    Strict Tenant & Project Isolation Guard:
    1. Looks up project by ID.
    2. Allows global ADMIN full access.
    3. Allows Project Owner (treated as PROJECT_MANAGER).
    4. Checks explicit ProjectMembership.
    5. Validates role permissions if allowed_roles is specified.
    6. Logs ACCESS_DENIED audit entry upon unauthorized access attempts.
    """
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found."
        )
    
    # Global admin has full access across all projects, EXCEPT shared demo accounts
    # which must never read or modify projects they do not own or hold membership in.
    if user.role == UserRole.ADMIN.value:
        if is_demo_account(user) and project.owner_id != user.id:
            membership = db.query(ProjectMembership).filter(
                ProjectMembership.project_id == project_id,
                ProjectMembership.user_id == user.id
            ).first()
            if not membership:
                audit = AuditLog(
                    user_id=user.id,
                    project_id=project_id,
                    action="ACCESS_DENIED_DEMO_ISOLATION",
                    details="Demo account attempted access to another user's project."
                )
                db.add(audit)
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: Demo accounts cannot access other users' projects."
                )
        return project

    # Project owner has PROJECT_MANAGER privileges for this project
    if project.owner_id == user.id:
        if allowed_roles and UserRole.PROJECT_MANAGER.value not in allowed_roles and UserRole.ADMIN.value in allowed_roles and len(allowed_roles) == 1:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Action restricted to global administrators."
            )
        return project

    # Check project membership
    membership = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project_id,
        ProjectMembership.user_id == user.id
    ).first()

    if not membership:
        audit = AuditLog(
            user_id=user.id,
            project_id=project_id,
            action="ACCESS_DENIED_PROJECT_ISOLATION",
            details=f"User {user.email} attempted unauthorized access to Project {project_id} without membership."
        )
        db.add(audit)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You are not an authorized member of this project."
        )

    user_effective_role = membership.role or user.role
    if allowed_roles and user_effective_role not in allowed_roles:
        audit = AuditLog(
            user_id=user.id,
            project_id=project_id,
            action="ACCESS_DENIED_INSUFFICIENT_PROJECT_ROLE",
            details=f"User {user.email} with project role '{user_effective_role}' attempted action requiring {allowed_roles}."
        )
        db.add(audit)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: Insufficient project permissions. Required role: {allowed_roles}."
        )

    return project


def get_effective_project_role(project_id: int, user: User, db: Session) -> str:
    """Returns the user's effective role within a specific project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if user.role == UserRole.ADMIN.value and not is_demo_account(user):
        return UserRole.ADMIN.value
    if project and project.owner_id == user.id:
        return UserRole.PROJECT_MANAGER.value
    membership = db.query(ProjectMembership).filter(
        ProjectMembership.project_id == project_id,
        ProjectMembership.user_id == user.id,
    ).first()
    if membership and membership.role:
        return membership.role
    return user.role
