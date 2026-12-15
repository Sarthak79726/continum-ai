import logging
import os
import shutil
import time
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.all_models import (
    APIEndpointRecord,
    AskAIConversation,
    AskAIMessage,
    AuditLog,
    BackgroundJob,
    BlockerItem,
    BugDebtItem,
    CommitRecord,
    ConflictItem,
    ContinuationActionItem,
    ContinuationTaskComment,
    DatabaseSchemaRecord,
    Decision,
    Dependency,
    Document,
    DocumentChunk,
    EmployeeHandover,
    EmployeeProfile,
    Evidence,
    ExtractedKnowledge,
    GitHubOAuthState,
    HandoverReport,
    HandoverReviewComment,
    HandoverSnapshot,
    KnowledgeGapItem,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    Project,
    ProjectMembership,
    PullRequestRecord,
    Review,
    Risk,
    SourceConnection,
    Task,
    User,
    WorkTimelineEvent,
)
from app.services.vector_store.chroma_service import vector_store

logger = logging.getLogger("continuum.project_deletion")

# Topological deletion order documented for auditability and testing:
# 1. Nullify cross-table/self-referential pointers & detach audit logs (preserving audit trail)
# 2. Leaf children: continuation_task_comments, handover_review_comments, reviews,
#    handover_snapshots, ask_ai_messages, tasks
# 3. Evidence (must precede document_chunks, documents, and extracted_knowledge)
# 4. Document chunks (must precede documents)
# 5. Documents & extracted_knowledge
# 6. Handover reports, employee handovers, continuation_action_items, ask_ai_conversations
# 7. Employee code-intelligence children (commits, pull_requests, api_endpoints, schema_records,
#    bugs_and_debt, blockers, knowledge_gaps, timeline_events)
# 8. Employee profiles
# 9. Knowledge graph edges/nodes, decisions, dependencies, risks, conflict_items,
#    source_connections, background_jobs, project_memberships
# 10. Project row + preserved audit log entry
DELETION_ENTITY_ORDER: Sequence[str] = (
    "continuation_task_comments",
    "handover_review_comments",
    "reviews",
    "handover_snapshots",
    "ask_ai_messages",
    "tasks",
    "evidence",
    "document_chunks",
    "documents",
    "extracted_knowledge",
    "handover_reports",
    "employee_handovers",
    "continuation_action_items",
    "ask_ai_conversations",
    "commit_records",
    "pull_request_records",
    "api_endpoint_records",
    "database_schema_records",
    "bug_debt_items",
    "blocker_items",
    "knowledge_gap_items",
    "work_timeline_events",
    "employee_profiles",
    "knowledge_graph_edges",
    "knowledge_graph_nodes",
    "decisions",
    "dependencies",
    "risks",
    "conflict_items",
    "source_connections",
    "background_jobs",
    "project_memberships",
    "projects",
)


class ProjectDeletionError(Exception):
    """Domain error raised when a transactional project deletion fails safely."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 500,
        constraint: Optional[str] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.constraint = constraint


def _extract_constraint_name(exc: Exception) -> Optional[str]:
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    constraint = getattr(diag, "constraint_name", None) if diag is not None else None
    if constraint:
        return str(constraint)
    text = str(exc)
    if "constraint " in text:
        parts = text.split("constraint ", 1)[1].split()[0].strip('".:;()')
        return parts or None
    return None


def _collect_cleanup_targets(db: Session, project_id: int) -> Dict[str, Any]:
    upload_root = os.path.abspath(settings.UPLOAD_DIRECTORY)
    proj_upload_dir = os.path.abspath(os.path.join(upload_root, f"project_{project_id}"))

    doc_paths: List[str] = []
    for (storage_path,) in (
        db.query(Document.storage_path).filter(Document.project_id == project_id).all()
    ):
        if not storage_path:
            continue
        abs_path = os.path.abspath(storage_path)
        if os.path.commonpath([upload_root, abs_path]) == upload_root:
            doc_paths.append(abs_path)

    return {
        "project_id": project_id,
        "upload_root": upload_root,
        "proj_upload_dir": proj_upload_dir,
        "doc_paths": doc_paths,
    }


def cleanup_external_project_artifacts(target: Dict[str, Any]) -> Dict[str, Any]:
    """
    Safely removes vector store collections and local uploaded files AFTER the DB
    transaction has committed, using bounded retries so transient vector-store errors
    never leave partial DB deletions or trigger unhandled HTTP 500s.
    """
    pid = int(target["project_id"])
    vector_cleaned = False
    vector_error: Optional[str] = None

    for attempt, delay in enumerate((0.0, 0.25, 0.75), start=1):
        if delay > 0:
            time.sleep(delay)
        try:
            vector_store.delete_project_collection(pid)
            vector_cleaned = True
            vector_error = None
            break
        except Exception as exc:
            vector_error = f"{type(exc).__name__}"
            logger.warning(
                "Post-commit vector cleanup attempt %d failed for project_id=%d: %s",
                attempt,
                pid,
                vector_error,
            )

    files_removed = 0
    upload_root = target["upload_root"]
    proj_upload_dir = target["proj_upload_dir"]

    for file_path in target.get("doc_paths", []):
        if os.path.commonpath([upload_root, file_path]) == upload_root and os.path.isfile(file_path):
            for _ in range(2):
                try:
                    os.remove(file_path)
                    files_removed += 1
                    break
                except FileNotFoundError:
                    break
                except Exception as exc:
                    logger.warning(
                        "Post-commit file cleanup failed for project_id=%d (%s): %s",
                        pid,
                        os.path.basename(file_path),
                        type(exc).__name__,
                    )
                    time.sleep(0.1)

    if os.path.commonpath([upload_root, proj_upload_dir]) == upload_root and os.path.isdir(proj_upload_dir):
        try:
            shutil.rmtree(proj_upload_dir, ignore_errors=True)
        except Exception as exc:
            logger.warning(
                "Post-commit directory cleanup failed for project_id=%d: %s",
                pid,
                type(exc).__name__,
            )

    return {
        "vector_cleaned": vector_cleaned,
        "vector_error": vector_error,
        "files_removed": files_removed,
    }


def _delete_single_project_in_tx(
    db: Session,
    project: Project,
    actor_user: Optional[User] = None,
    record_audit: bool = True,
) -> Dict[str, Any]:
    """
    Deletes a single project and every project-scoped child row inside the active
    SQLAlchemy transaction in strict PostgreSQL FK topological order.
    """
    pid = int(project.id)
    proj_name = project.name
    is_demo = bool(project.is_demo)
    deleted_counts: Dict[str, int] = {}

    def _rec(table_key: str, count: int) -> None:
        deleted_counts[table_key] = int(count or 0)

    # Pre-collect parent IDs scoped strictly to this project for safe nested child cleanup
    doc_ids = [r[0] for r in db.query(Document.id).filter(Document.project_id == pid).all()]
    chunk_ids = [r[0] for r in db.query(DocumentChunk.id).filter(DocumentChunk.project_id == pid).all()]
    knowledge_ids = [
        r[0] for r in db.query(ExtractedKnowledge.id).filter(ExtractedKnowledge.project_id == pid).all()
    ]
    report_ids = [r[0] for r in db.query(HandoverReport.id).filter(HandoverReport.project_id == pid).all()]
    conv_ids = [
        r[0] for r in db.query(AskAIConversation.id).filter(AskAIConversation.project_id == pid).all()
    ]
    action_ids = [
        r[0] for r in db.query(ContinuationActionItem.id).filter(ContinuationActionItem.project_id == pid).all()
    ]

    # Collect Evidence IDs referencing this project, its docs, its chunks, or its knowledge
    ev_filters = [Evidence.project_id == pid]
    if doc_ids:
        ev_filters.append(Evidence.document_id.in_(doc_ids))
    if chunk_ids:
        ev_filters.append(Evidence.chunk_id.in_(chunk_ids))
    if knowledge_ids:
        ev_filters.append(Evidence.knowledge_id.in_(knowledge_ids))

    from sqlalchemy import or_

    ev_ids = [r[0] for r in db.query(Evidence.id).filter(or_(*ev_filters)).all()]

    # 1. Nullify self-referential / nullable cross-entity pointers & preserve historical AuditLogs
    db.query(EmployeeProfile).filter(EmployeeProfile.project_id == pid).update(
        {"assigned_successor_id": None}, synchronize_session=False
    )
    db.query(Document).filter(Document.project_id == pid).update(
        {"contributor_id": None}, synchronize_session=False
    )
    if ev_ids:
        db.query(Task).filter(or_(Task.project_id == pid, Task.evidence_id.in_(ev_ids))).update(
            {"evidence_id": None}, synchronize_session=False
        )
    else:
        db.query(Task).filter(Task.project_id == pid).update(
            {"evidence_id": None}, synchronize_session=False
        )
    db.query(AskAIConversation).filter(AskAIConversation.project_id == pid).update(
        {"employee_id": None}, synchronize_session=False
    )
    # Detach existing project audit logs (project_id -> NULL) so compliance audit history is preserved
    db.query(AuditLog).filter(AuditLog.project_id == pid).update(
        {"project_id": None}, synchronize_session=False
    )

    # 2. Delete deepest leaf tables
    if action_ids:
        cnt = (
            db.query(ContinuationTaskComment)
            .filter(
                or_(
                    ContinuationTaskComment.project_id == pid,
                    ContinuationTaskComment.action_id.in_(action_ids),
                )
            )
            .delete(synchronize_session=False)
        )
    else:
        cnt = (
            db.query(ContinuationTaskComment)
            .filter(ContinuationTaskComment.project_id == pid)
            .delete(synchronize_session=False)
        )
    _rec("continuation_task_comments", cnt)

    if report_ids:
        _rec(
            "handover_review_comments",
            db.query(HandoverReviewComment)
            .filter(HandoverReviewComment.report_id.in_(report_ids))
            .delete(synchronize_session=False),
        )
        _rec(
            "reviews",
            db.query(Review)
            .filter(Review.report_id.in_(report_ids))
            .delete(synchronize_session=False),
        )
    else:
        _rec("handover_review_comments", 0)
        _rec("reviews", 0)

    _rec(
        "handover_snapshots",
        db.query(HandoverSnapshot)
        .filter(HandoverSnapshot.project_id == pid)
        .delete(synchronize_session=False),
    )

    if conv_ids:
        _rec(
            "ask_ai_messages",
            db.query(AskAIMessage)
            .filter(AskAIMessage.conversation_id.in_(conv_ids))
            .delete(synchronize_session=False),
        )
    else:
        _rec("ask_ai_messages", 0)

    _rec("tasks", db.query(Task).filter(Task.project_id == pid).delete(synchronize_session=False))

    # 3. Delete Evidence BEFORE DocumentChunks, Documents, and ExtractedKnowledge (prevents evidence_chunk_id_fkey!)
    if ev_ids:
        _rec(
            "evidence",
            db.query(Evidence).filter(Evidence.id.in_(ev_ids)).delete(synchronize_session=False),
        )
    else:
        _rec("evidence", 0)

    # 4. Delete DocumentChunks BEFORE Documents
    if doc_ids:
        _rec(
            "document_chunks",
            db.query(DocumentChunk)
            .filter(or_(DocumentChunk.project_id == pid, DocumentChunk.document_id.in_(doc_ids)))
            .delete(synchronize_session=False),
        )
    else:
        _rec(
            "document_chunks",
            db.query(DocumentChunk).filter(DocumentChunk.project_id == pid).delete(synchronize_session=False),
        )

    # 5. Delete Documents and ExtractedKnowledge
    _rec(
        "documents",
        db.query(Document).filter(Document.project_id == pid).delete(synchronize_session=False),
    )
    _rec(
        "extracted_knowledge",
        db.query(ExtractedKnowledge)
        .filter(ExtractedKnowledge.project_id == pid)
        .delete(synchronize_session=False),
    )

    # 6. Delete Handovers, Actions, and Ask AI conversations
    _rec(
        "handover_reports",
        db.query(HandoverReport).filter(HandoverReport.project_id == pid).delete(synchronize_session=False),
    )
    _rec(
        "employee_handovers",
        db.query(EmployeeHandover)
        .filter(EmployeeHandover.project_id == pid)
        .delete(synchronize_session=False),
    )
    _rec(
        "continuation_action_items",
        db.query(ContinuationActionItem)
        .filter(ContinuationActionItem.project_id == pid)
        .delete(synchronize_session=False),
    )
    _rec(
        "ask_ai_conversations",
        db.query(AskAIConversation)
        .filter(AskAIConversation.project_id == pid)
        .delete(synchronize_session=False),
    )

    # 7. Delete Employee code-intelligence & contribution records BEFORE EmployeeProfiles
    for table_key, model_cls in (
        ("commit_records", CommitRecord),
        ("pull_request_records", PullRequestRecord),
        ("api_endpoint_records", APIEndpointRecord),
        ("database_schema_records", DatabaseSchemaRecord),
        ("bug_debt_items", BugDebtItem),
        ("blocker_items", BlockerItem),
        ("knowledge_gap_items", KnowledgeGapItem),
        ("work_timeline_events", WorkTimelineEvent),
    ):
        _rec(
            table_key,
            db.query(model_cls).filter(model_cls.project_id == pid).delete(synchronize_session=False),
        )

    # 8. Delete EmployeeProfiles
    _rec(
        "employee_profiles",
        db.query(EmployeeProfile)
        .filter(EmployeeProfile.project_id == pid)
        .delete(synchronize_session=False),
    )

    # 9. Delete Graph, Analysis, Conflicts, Sources, Jobs, and Memberships
    for table_key, model_cls in (
        ("knowledge_graph_edges", KnowledgeGraphEdge),
        ("knowledge_graph_nodes", KnowledgeGraphNode),
        ("decisions", Decision),
        ("dependencies", Dependency),
        ("risks", Risk),
        ("conflict_items", ConflictItem),
        ("source_connections", SourceConnection),
        ("github_oauth_states", GitHubOAuthState),
        ("background_jobs", BackgroundJob),
        ("project_memberships", ProjectMembership),
    ):
        _rec(
            table_key,
            db.query(model_cls).filter(model_cls.project_id == pid).delete(synchronize_session=False),
        )

    # 10. Delete Project row directly (avoid ORM cascade reordering) and record audit trail
    proj_deleted = db.query(Project).filter(Project.id == pid).delete(synchronize_session=False)
    _rec("projects", proj_deleted)

    if record_audit:
        db.add(
            AuditLog(
                user_id=actor_user.id if actor_user else None,
                project_id=None,
                action="PROJECT_DELETED",
                details=f"Deleted project '{proj_name}' (id={pid}, is_demo={is_demo}).",
            )
        )
        if is_demo:
            db.add(
                AuditLog(
                    user_id=actor_user.id if actor_user else None,
                    project_id=None,
                    action="DEMO_PROJECT_DELETED",
                    details=f"Removed demo project '{proj_name}' (id={pid}); auto-reseed suppressed.",
                )
            )

    return {
        "project_id": pid,
        "project_name": proj_name,
        "is_demo": is_demo,
        "deleted_counts": deleted_counts,
    }


def delete_project_transactional(
    db: Session,
    project: Project,
    actor_user: Optional[User] = None,
) -> Dict[str, Any]:
    """
    Atomically deletes a single project and all exclusive dependencies in one
    database transaction, rolling back cleanly on any database failure and running
    vector/filesystem cleanup only after commit succeeds.
    """
    cleanup_target = _collect_cleanup_targets(db, int(project.id))
    try:
        summary = _delete_single_project_in_tx(db, project, actor_user=actor_user, record_audit=True)
        if project in db:
            db.expunge(project)
        db.commit()
        db.expire_all()
    except IntegrityError as exc:
        constraint = _extract_constraint_name(exc)
        logger.exception(
            "IntegrityError rolling back deletion of project_id=%s (constraint=%s): %s",
            cleanup_target["project_id"],
            constraint,
            type(exc).__name__,
        )
        db.rollback()
        raise ProjectDeletionError(
            f"Unable to delete project due to database constraint ({constraint or 'foreign_key'}). "
            "No project records were removed.",
            status_code=409,
            constraint=constraint,
        ) from exc
    except SQLAlchemyError as exc:
        logger.exception(
            "Database error rolling back deletion of project_id=%s: %s",
            cleanup_target["project_id"],
            type(exc).__name__,
        )
        db.rollback()
        raise ProjectDeletionError(
            "Database transaction failed while deleting project. No project records were removed.",
            status_code=500,
        ) from exc
    except Exception as exc:
        logger.exception(
            "Unexpected error rolling back deletion of project_id=%s: %s",
            cleanup_target["project_id"],
            type(exc).__name__,
        )
        db.rollback()
        raise ProjectDeletionError(
            "Failed to delete project safely. Transaction was rolled back.",
            status_code=500,
        ) from exc

    external_cleanup = cleanup_external_project_artifacts(cleanup_target)
    summary["external_cleanup"] = external_cleanup
    return summary


def delete_projects_transactional(
    db: Session,
    projects: List[Project],
    actor_user: Optional[User] = None,
    extra_audit_action: Optional[str] = None,
    extra_audit_details: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Atomically deletes a list of projects (e.g., all demo projects owned by a user)
    within a single DB transaction, never touching unrelated real projects.
    """
    targets = [_collect_cleanup_targets(db, int(p.id)) for p in projects]
    summaries: List[Dict[str, Any]] = []
    try:
        for proj in projects:
            summaries.append(
                _delete_single_project_in_tx(db, proj, actor_user=actor_user, record_audit=True)
            )
            if proj in db:
                db.expunge(proj)
        if extra_audit_action:
            db.add(
                AuditLog(
                    user_id=actor_user.id if actor_user else None,
                    project_id=None,
                    action=extra_audit_action,
                    details=extra_audit_details or f"Removed {len(projects)} project(s).",
                )
            )
        db.commit()
        db.expire_all()
    except IntegrityError as exc:
        constraint = _extract_constraint_name(exc)
        logger.exception(
            "Batch project deletion IntegrityError (constraint=%s): %s",
            constraint,
            type(exc).__name__,
        )
        db.rollback()
        raise ProjectDeletionError(
            f"Unable to remove demo projects due to database constraint ({constraint or 'foreign_key'}). "
            "No records were deleted.",
            status_code=409,
            constraint=constraint,
        ) from exc
    except SQLAlchemyError as exc:
        logger.exception("Batch project deletion SQLAlchemyError: %s", type(exc).__name__)
        db.rollback()
        raise ProjectDeletionError(
            "Database error occurred while removing demo projects. Transaction was rolled back.",
            status_code=500,
        ) from exc

    for target, summary in zip(targets, summaries):
        summary["external_cleanup"] = cleanup_external_project_artifacts(target)
    return summaries
