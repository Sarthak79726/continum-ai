import logging
import time
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

logger = logging.getLogger("continuum.ask_ai.router")

from app.database.session import get_db
from app.core.dependencies import get_current_user, check_project_access, get_effective_project_role
from app.models.all_models import User, UserRole, AskAIConversation, AskAIMessage
from app.schemas.all_schemas import AskProjectAIRequest, AskProjectAIResponse
from app.services.ai_engine.ask_project_ai import ask_ai_service

router = APIRouter(prefix="/ai", tags=["Ask Your Project AI"])


@router.get("/conversations/{project_id}")
def list_ai_conversations(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> List[Dict[str, Any]]:
    check_project_access(project_id, current_user, db)
    threads = (
        db.query(AskAIConversation)
        .filter(
            AskAIConversation.project_id == project_id,
            AskAIConversation.user_id == current_user.id,
        )
        .order_by(AskAIConversation.updated_at.desc(), AskAIConversation.id.desc())
        .limit(15)
        .all()
    )
    out = []
    for t in threads:
        msgs = (
            db.query(AskAIMessage)
            .filter(AskAIMessage.conversation_id == t.id)
            .order_by(AskAIMessage.id.asc())
            .all()
        )
        out.append({
            "id": t.id,
            "project_id": t.project_id,
            "employee_id": t.employee_id,
            "title": t.title,
            "updated_at": t.updated_at,
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "confidence": m.confidence,
                    "citations": m.evidence_citations or [],
                    "follow_ups": m.follow_ups or [],
                    "created_at": m.created_at,
                }
                for m in msgs
            ],
        })
    return out


@router.delete("/conversations/{conversation_id}")
def delete_ai_conversation(
    conversation_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conv = db.query(AskAIConversation).filter(AskAIConversation.id == conversation_id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    check_project_access(conv.project_id, current_user, db)
    if conv.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Cannot delete another user's conversation.")
    db.delete(conv)
    db.commit()
    return {"status": "deleted", "id": conversation_id}


@router.post("/ask", response_model=AskProjectAIResponse)
def ask_project_ai(
    req: AskProjectAIRequest,
    conversation_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Project-aware conversational assistant answering incoming developer continuity
    questions grounded in project documents, commits, PRs, APIs, and decisions.
    """
    t_req = time.perf_counter()
    if not req.question or not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")

    check_project_access(req.project_id, current_user, db)
    eff_role = get_effective_project_role(req.project_id, current_user, db)
    auth_access_ms = round((time.perf_counter() - t_req) * 1000.0, 1)

    conv_id_val = conversation_id if isinstance(conversation_id, int) else None

    res = ask_ai_service.answer_question(
        project_id=req.project_id,
        question=req.question,
        role_scope=req.role_scope or "ALL",
        employee_id=req.employee_id,
        db=db,
        caller_role=eff_role,
        conversation_id=conv_id_val,
        user_id=current_user.id,
        auth_and_access_ms=auth_access_ms,
    )

    # Persist conversation thread cleanly
    t_persist = time.perf_counter()
    try:
        conv = None
        if conv_id_val is not None:
            conv = db.query(AskAIConversation).filter(
                AskAIConversation.id == conv_id_val,
                AskAIConversation.project_id == req.project_id,
                AskAIConversation.user_id == current_user.id,
            ).first()
        if not conv:
            conv = AskAIConversation(
                project_id=req.project_id,
                user_id=current_user.id,
                employee_id=req.employee_id,
                title=req.question.strip()[:120],
            )
            db.add(conv)
            db.flush()
        db.add(AskAIMessage(conversation_id=conv.id, role="user", content=req.question.strip()))
        db.add(
            AskAIMessage(
                conversation_id=conv.id,
                role="assistant",
                content=res["answer"],
                confidence=res.get("confidence"),
                evidence_citations=res.get("citations") or [],
                follow_ups=res.get("recommended_follow_ups") or [],
            )
        )
        db.commit()
    except Exception:
        db.rollback()
    persist_ms = round((time.perf_counter() - t_persist) * 1000.0, 1)
    total_ms = round((time.perf_counter() - t_req) * 1000.0, 1)
    if isinstance(res.get("evidence_coverage"), dict) and isinstance(res["evidence_coverage"].get("stage_timings_ms"), dict):
        res["evidence_coverage"]["stage_timings_ms"]["db_persist_ms"] = persist_ms
        res["evidence_coverage"]["stage_timings_ms"]["total_endpoint_ms"] = total_ms
    logger.info(
        "POST /api/ai/ask completed project=%s auth_ms=%.1f persist_ms=%.1f total_ms=%.1f",
        req.project_id,
        auth_access_ms,
        persist_ms,
        total_ms,
    )

    return res

