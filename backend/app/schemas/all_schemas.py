from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator
import numpy as np


def _sanitize_numpy(value: Any) -> Any:
    """Converts NumPy scalars/arrays into native Python primitives without relaxing type validation."""
    if isinstance(value, np.ndarray):
        return [_sanitize_numpy(v) for v in value.tolist()]
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, dict):
        return {k: _sanitize_numpy(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_numpy(v) for v in value]
    return value

# --- AUTH & USER ---
class UserBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=120)

class UserRegister(UserBase):
    password: str = Field(min_length=6)
    role: Optional[str] = "TEAM_MEMBER"

class UserLogin(BaseModel):
    email: str
    password: str

class UserResponse(UserBase):
    id: int
    role: str
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
    refresh_token: Optional[str] = None

class TokenPayload(BaseModel):
    sub: Optional[str] = None
    role: Optional[str] = None
    exp: Optional[int] = None

class RefreshTokenRequest(BaseModel):
    refresh_token: str

class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str

class PasswordForgotRequest(BaseModel):
    email: str

class PasswordResetRequest(BaseModel):
    token: str
    new_password: str

class UserSessionResponse(BaseModel):
    id: int
    device_info: Optional[str] = None
    ip_address: Optional[str] = None
    is_revoked: bool
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime

    model_config = {"from_attributes": True}

# --- PROJECT & MEMBERSHIP ---
class ProjectBase(BaseModel):
    name: str
    description: Optional[str] = None
    status: Optional[str] = "active"

class ProjectCreate(ProjectBase):
    github_repo_url: Optional[str] = None
    github_branch: Optional[str] = None
    github_token: Optional[str] = None
    auto_sync: Optional[bool] = True

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None

class ProjectMemberAdd(BaseModel):
    email: str
    role: str = "TEAM_MEMBER"

class ProjectMemberRoleUpdate(BaseModel):
    role: str

class ProjectMemberResponse(BaseModel):
    id: int
    user_id: int
    project_id: int
    name: str
    email: str
    role: str
    created_at: datetime

class ProjectResponse(ProjectBase):
    id: int
    owner_id: int
    is_demo: bool
    archived_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    owner_name: Optional[str] = None
    document_count: Optional[int] = 0
    task_count: Optional[int] = 0
    risk_count: Optional[int] = 0
    source_count: Optional[int] = 0
    employee_count: Optional[int] = 0
    api_count: Optional[int] = 0
    sync_job_id: Optional[int] = None

    model_config = {"from_attributes": True}

# --- DOCUMENT & CHUNKS ---
class DocumentUpdateRequest(BaseModel):
    filename: Optional[str] = None
    category: Optional[str] = None
    contributor_id: Optional[int] = None

class DocumentResponse(BaseModel):
    id: int
    project_id: int
    uploaded_by: int
    filename: str
    file_type: str
    file_size: int
    processing_status: str
    category: str = "general"
    contributor_id: Optional[int] = None
    version: int = 1
    preview_text: Optional[str] = None
    error_message: Optional[str] = None
    chunk_count: Optional[int] = 0
    created_at: datetime

    model_config = {"from_attributes": True}

class DocumentChunkResponse(BaseModel):
    id: int
    document_id: int
    chunk_index: int
    page_number: Optional[int] = None
    section_title: Optional[str] = None
    extracted_text: str
    created_at: datetime

    model_config = {"from_attributes": True}

# --- EVIDENCE PASSPORT ---
class EvidenceResponse(BaseModel):
    id: int
    project_id: int
    document_id: int
    document_name: Optional[str] = None
    chunk_id: Optional[int] = None
    claim_text: str
    source_snippet: str
    page_number: Optional[int] = None
    verification_status: str  # VERIFIED, NEEDS_REVIEW, CONFLICTING, UNVERIFIED
    quality_label: str  # Direct Citation, Inferred, Conflicting, Insufficient Context
    flagged: bool = False
    flagged_reason: Optional[str] = None
    verified_by: Optional[int] = None
    verified_at: Optional[datetime] = None
    verification_notes: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}

class EvidenceVerifyRequest(BaseModel):
    verification_status: str
    quality_label: Optional[str] = None
    verification_notes: Optional[str] = None
    claim_text: Optional[str] = None
    source_snippet: Optional[str] = None

class EvidenceFlagRequest(BaseModel):
    reason: str

# --- TASKS ---
class TaskBase(BaseModel):
    title: str
    description: Optional[str] = None
    status: Optional[str] = "pending"
    priority: Optional[str] = "medium"
    owner: Optional[str] = "Unassigned"
    due_date: Optional[str] = None
    source_reference: Optional[str] = None
    is_recommendation: Optional[bool] = False

class TaskCreate(TaskBase):
    pass

class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    priority: Optional[str] = None
    owner: Optional[str] = None
    due_date: Optional[str] = None
    is_recommendation: Optional[bool] = None

class TaskResponse(TaskBase):
    id: int
    project_id: int
    evidence_id: Optional[int] = None
    created_at: datetime

    @field_validator("status", mode="before")
    @classmethod
    def _default_status(cls, v):
        return "pending" if v is None else v

    @field_validator("priority", mode="before")
    @classmethod
    def _default_priority(cls, v):
        return "medium" if v is None else v

    @field_validator("owner", mode="before")
    @classmethod
    def _default_owner(cls, v):
        return "Unassigned" if v is None else v

    @field_validator("is_recommendation", mode="before")
    @classmethod
    def _default_rec(cls, v):
        return False if v is None else _sanitize_numpy(v)

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

# --- DECISIONS ---
class DecisionCreate(BaseModel):
    title: str
    description: str
    reasoning: Optional[str] = None
    date_decided: Optional[str] = None
    source_reference: Optional[str] = None

class DecisionResponse(DecisionCreate):
    id: int
    project_id: int
    created_at: datetime

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

# --- RISKS ---
class RiskCreate(BaseModel):
    title: str
    description: str
    severity: Optional[str] = "medium"
    status: Optional[str] = "active"
    impact: Optional[str] = None
    suggested_resolution: Optional[str] = None
    source_reference: Optional[str] = None

class RiskResponse(RiskCreate):
    id: int
    project_id: int
    created_at: datetime

    model_config = {"from_attributes": True}

# --- DEPENDENCIES ---
class DependencyCreate(BaseModel):
    source_title: str
    target_title: str
    description: Optional[str] = None
    evidence: Optional[str] = None

class DependencyResponse(DependencyCreate):
    id: int
    project_id: int
    created_at: datetime

    model_config = {"from_attributes": True}

# --- STRUCTURED KNOWLEDGE EXTRACTION SCHEMAS ---
class ExtractedOverview(BaseModel):
    project_purpose: str
    main_objectives: List[str] = []
    current_development_stage: str
    important_technical_components: List[str] = []
    evidence_snippet: Optional[str] = None
    source_document: Optional[str] = None

class ExtractedTaskItem(BaseModel):
    title: str
    description: Optional[str] = None
    status: str = "pending"  # completed, in_progress, pending, blocked
    owner: Optional[str] = "Unknown"
    completion_evidence: Optional[str] = None
    source_document: Optional[str] = None
    page_number: Optional[int] = None
    verification_status: str = "NEEDS_REVIEW"

class ExtractedDecisionItem(BaseModel):
    title: str
    description: str
    reasoning: Optional[str] = None
    date_decided: Optional[str] = "Unknown"
    source_document: Optional[str] = None
    evidence_snippet: Optional[str] = None

class ExtractedRiskItem(BaseModel):
    title: str
    description: str
    severity: str = "medium"  # critical, high, medium, low
    potential_impact: Optional[str] = None
    suggested_resolution: Optional[str] = None
    source_document: Optional[str] = None
    evidence_snippet: Optional[str] = None

class ExtractedDependencyItem(BaseModel):
    source_title: str
    target_title: str
    dependency_explanation: Optional[str] = None
    evidence_snippet: Optional[str] = None
    source_document: Optional[str] = None

class ExtractedQuestionItem(BaseModel):
    question: str
    category: str  # missing_information, contradictory_information, unclear_ownership, unverified_claim
    details: str
    source_document: Optional[str] = None

class ProjectAnalysisPayload(BaseModel):
    overview: ExtractedOverview
    completed_tasks: List[ExtractedTaskItem] = []
    ongoing_tasks: List[ExtractedTaskItem] = []
    pending_tasks: List[ExtractedTaskItem] = []
    important_decisions: List[ExtractedDecisionItem] = []
    risks_and_blockers: List[ExtractedRiskItem] = []
    dependencies: List[ExtractedDependencyItem] = []
    unresolved_questions: List[ExtractedQuestionItem] = []
    recommended_next_actions: List[str] = []

# --- KNOWLEDGE GRAPH ---
class GraphNodeData(BaseModel):
    label: str
    type: str
    status: Optional[str] = None
    priority: Optional[str] = None
    severity: Optional[str] = None
    evidence: Optional[str] = None
    source_document: Optional[str] = None
    details: Optional[str] = None
    confidence: str = "VERIFIED"  # VERIFIED, AI-INFERRED, NEEDS INVESTIGATION, UNKNOWN
    evidence_refs: List[str] = []
    source_url: Optional[str] = None
    parent_key: Optional[str] = None
    group_key: Optional[str] = None
    collapsible: bool = False
    metadata: Dict[str, Any] = {}
    metrics: Dict[str, Any] = {}

class GraphNode(BaseModel):
    id: str
    type: str
    data: GraphNodeData
    position: Dict[str, float]
    parent_id: Optional[str] = None

class GraphEdge(BaseModel):
    id: str
    source: str
    target: str
    label: Optional[str] = None
    relationship_type: Optional[str] = None
    confidence: str = "VERIFIED"
    evidence: Optional[str] = None
    animated: Optional[bool] = False
    style: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None

class KnowledgeGraphResponse(BaseModel):
    nodes: List[GraphNode]
    edges: List[GraphEdge]
    view: str = "overview"
    available_views: List[str] = []
    summary: Dict[str, Any] = {}
    coverage: Dict[str, Any] = {}
    filters: Dict[str, Any] = {}

# --- HANDOVER REPORT & REVIEW ---
class HandoverCreate(BaseModel):
    title: Optional[str] = None
    view_mode: Optional[str] = "incoming_member_view"
    departing_employee_id: Optional[int] = None
    successor_employee_id: Optional[int] = None
    handover_id: Optional[int] = None

class HandoverUpdate(BaseModel):
    title: Optional[str] = None
    report_content: Optional[Dict[str, Any]] = None
    status: Optional[str] = None

class ReviewCreate(BaseModel):
    action: Optional[str] = None  # approved, rejected, changes_requested, reopened
    comments: Optional[str] = None
    comments: Optional[str] = None

class ReviewResponse(BaseModel):
    id: int
    report_id: int
    reviewer_id: int
    reviewer_name: Optional[str] = None
    action: str
    comments: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}

class HandoverResponse(BaseModel):
    id: int
    project_id: int
    project_name: Optional[str] = None
    created_by: int
    creator_name: Optional[str] = None
    title: str
    report_content: Dict[str, Any]
    status: str
    version: int
    view_mode: str
    created_at: datetime
    updated_at: datetime
    departing_employee_id: Optional[int] = None
    successor_id: Optional[int] = None
    reviews: List[ReviewResponse] = []

    model_config = {"from_attributes": True}

# --- ANALYTICS & DASHBOARD ---
class DashboardStats(BaseModel):
    total_projects: int
    active_projects: int = 0
    connected_repos: int = 0
    contributors: int = 0
    documents_processed: int
    synced_commits: int = 0
    extracted_apis: int = 0
    identified_components: int = 0
    confirmed_bugs: int = 0
    potential_risks: int = 0
    active_blockers: int = 0
    knowledge_gaps: int = 0
    pending_handovers: int = 0
    completed_handovers: int = 0
    handover_readiness_pct: float = 0.0
    evidence_coverage_pct: float = 0.0
    readiness_formula: str = ""
    coverage_formula: str = ""
    completed_tasks: int
    pending_tasks: int
    in_progress_tasks: int
    identified_risks: int
    handover_reports: int
    pending_reviews: int
    recent_projects: List[Dict[str, Any]] = []
    recent_documents: List[Dict[str, Any]] = []
    pending_review_reports: List[Dict[str, Any]] = []
    activity_timeline: List[Dict[str, Any]] = []
    task_completion_distribution: List[Dict[str, Any]] = []
    risk_severity_distribution: List[Dict[str, Any]] = []
    recent_synchronizations: List[Dict[str, Any]] = []
    upcoming_handovers: List[Dict[str, Any]] = []
    high_priority_risks: List[Dict[str, Any]] = []
    contributor_concentration: List[Dict[str, Any]] = []
    recent_architecture_changes: List[Dict[str, Any]] = []

# --- EMPLOYEE KNOWLEDGE PASSPORT & CODE INTELLIGENCE SCHEMAS ---

class EmployeeProfileBase(BaseModel):
    name: str
    employee_id_code: Optional[str] = None
    role_title: str
    department: Optional[str] = "Engineering"
    responsibilities: List[str] = []
    date_joined: Optional[str] = None
    handover_initiation_date: Optional[str] = None
    assigned_successor_id: Optional[int] = None
    handover_status: str = "ACTIVE"
    last_activity_date: Optional[str] = None
    contribution_summary: Optional[str] = None

class EmployeeProfileCreate(EmployeeProfileBase):
    project_id: Optional[int] = None
    user_id: Optional[int] = None
    email: Optional[str] = None
    project_role: Optional[str] = None

class EmployeeProfileUpdate(BaseModel):
    name: Optional[str] = None
    employee_id_code: Optional[str] = None
    role_title: Optional[str] = None
    department: Optional[str] = None
    responsibilities: Optional[List[str]] = None
    handover_initiation_date: Optional[str] = None
    assigned_successor_id: Optional[int] = None
    handover_status: Optional[str] = None
    last_activity_date: Optional[str] = None
    contribution_summary: Optional[str] = None

class EmployeeProfileResponse(EmployeeProfileBase):
    id: int
    project_id: int
    user_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    successor_name: Optional[str] = None

    @field_validator("department", mode="before")
    @classmethod
    def _default_department(cls, v):
        return "Engineering" if v is None else v

    @field_validator("responsibilities", mode="before")
    @classmethod
    def _default_responsibilities(cls, v):
        return [] if v is None else _sanitize_numpy(v)

    @field_validator("handover_status", mode="before")
    @classmethod
    def _default_handover_status(cls, v):
        return "ACTIVE" if v is None else v

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _default_timestamps(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

class CommitRecordResponse(BaseModel):
    id: int
    project_id: int
    employee_id: int
    commit_hash: str
    message: str
    branch: str = "main"
    changed_files: List[str] = []
    insertions: int = 0
    deletions: int = 0
    is_merged: bool = True
    has_tests: bool = False
    affected_modules: List[str] = []
    timestamp: Optional[str] = None
    source_url: Optional[str] = None

    @field_validator("branch", mode="before")
    @classmethod
    def _default_branch(cls, v):
        return "main" if v is None else v

    @field_validator("changed_files", "affected_modules", mode="before")
    @classmethod
    def _default_lists(cls, v):
        return [] if v is None else _sanitize_numpy(v)

    @field_validator("insertions", "deletions", mode="before")
    @classmethod
    def _default_ints(cls, v):
        return 0 if v is None else _sanitize_numpy(v)

    @field_validator("is_merged", mode="before")
    @classmethod
    def _default_merged(cls, v):
        return True if v is None else _sanitize_numpy(v)

    @field_validator("has_tests", mode="before")
    @classmethod
    def _default_tests(cls, v):
        return False if v is None else _sanitize_numpy(v)

    model_config = {"from_attributes": True}

class PullRequestRecordResponse(BaseModel):
    id: int
    project_id: int
    employee_id: int
    pr_number: int
    title: str
    description: Optional[str] = None
    source_branch: str
    target_branch: str = "main"
    is_merged: bool = False
    has_tests: bool = False
    open_review_comments: int = 0
    review_notes: Optional[str] = None
    timestamp: Optional[str] = None
    source_url: Optional[str] = None

    @field_validator("target_branch", mode="before")
    @classmethod
    def _default_target_branch(cls, v):
        return "main" if v is None else v

    @field_validator("is_merged", "has_tests", mode="before")
    @classmethod
    def _default_bools(cls, v):
        return False if v is None else _sanitize_numpy(v)

    @field_validator("open_review_comments", mode="before")
    @classmethod
    def _default_comments(cls, v):
        return 0 if v is None else _sanitize_numpy(v)

    model_config = {"from_attributes": True}

class APIEndpointRecordResponse(BaseModel):
    id: int
    project_id: int
    employee_id: Optional[int] = None
    method: str
    endpoint_path: str
    description: Optional[str] = None
    backend_module: str
    request_params: Dict[str, Any] = {}
    request_body: Dict[str, Any] = {}
    response_structure: Dict[str, Any] = {}
    auth_required: bool = True
    permissions_required: str = "Authenticated"
    database_tables: List[str] = []
    frontend_callers: List[str] = []
    test_coverage_status: str = "MISSING_TESTS"
    implementation_status: str = "COMPLETED"
    source_reference: Optional[str] = None
    last_modified: Optional[str] = None

    @field_validator("request_params", "request_body", "response_structure", mode="before")
    @classmethod
    def _default_dicts(cls, v):
        return {} if v is None else _sanitize_numpy(v)

    @field_validator("database_tables", "frontend_callers", mode="before")
    @classmethod
    def _default_api_lists(cls, v):
        return [] if v is None else _sanitize_numpy(v)

    @field_validator("auth_required", mode="before")
    @classmethod
    def _default_auth_req(cls, v):
        return True if v is None else _sanitize_numpy(v)

    @field_validator("permissions_required", mode="before")
    @classmethod
    def _default_perms(cls, v):
        return "Authenticated" if v is None else v

    @field_validator("test_coverage_status", mode="before")
    @classmethod
    def _default_cov(cls, v):
        return "MISSING_TESTS" if v is None else v

    @field_validator("implementation_status", mode="before")
    @classmethod
    def _default_impl(cls, v):
        return "COMPLETED" if v is None else v

    model_config = {"from_attributes": True}

class ForeignKeyReference(BaseModel):
    """Canonical representation of a database schema foreign-key reference."""

    column: Optional[str] = None
    target_table: Optional[str] = None
    target_column: Optional[str] = None
    references: str
    on_delete: Optional[str] = None
    on_update: Optional[str] = None
    constraint_name: Optional[str] = None

    model_config = {"extra": "allow"}


def _split_reference_parts(reference: str) -> tuple[Optional[str], Optional[str]]:
    """Splits a 'table.column' string into (target_table, target_column) without inventing missing parts."""
    if "." not in reference:
        return None, None
    table_part, col_part = [part.strip() for part in reference.split(".", 1)]
    if table_part and col_part:
        return table_part, col_part
    return None, None


def _normalize_foreign_key_entry(entry: Any) -> Optional[Dict[str, Any]]:
    """
    Normalizes a single foreign-key value (legacy string or canonical/partial dict)
    into the canonical dictionary structure while preserving existing metadata.
    Returns None for empty/null legacy placeholders; raises ValueError if malformed.
    """
    if entry is None:
        return None

    clean = _sanitize_numpy(entry)
    if isinstance(clean, BaseModel):
        clean = clean.model_dump()

    if isinstance(clean, str):
        ref = clean.strip()
        if not ref:
            return None
        target_table, target_column = _split_reference_parts(ref)
        return {
            "column": None,
            "target_table": target_table,
            "target_column": target_column,
            "references": ref,
        }

    if isinstance(clean, dict):
        if not clean or all(v is None or (isinstance(v, str) and not v.strip()) for v in clean.values()):
            return None

        normalized = dict(clean)
        raw_ref = normalized.get("references")
        if raw_ref is None and normalized.get("target") is not None:
            raw_ref = normalized.get("target")

        raw_table = normalized.get("target_table")
        raw_target_col = normalized.get("target_column")

        if raw_ref is None:
            if isinstance(raw_table, str) and raw_table.strip():
                t_clean = raw_table.strip()
                if isinstance(raw_target_col, str) and raw_target_col.strip():
                    raw_ref = f"{t_clean}.{raw_target_col.strip()}"
                else:
                    raw_ref = t_clean

        if not isinstance(raw_ref, str) or not raw_ref.strip():
            raise ValueError("Foreign key dict requires a non-empty string 'references' or target")

        ref_str = raw_ref.strip()
        inferred_table, inferred_col = _split_reference_parts(ref_str)

        normalized["references"] = ref_str
        if normalized.get("target_table") is None and inferred_table is not None:
            normalized["target_table"] = inferred_table
        if normalized.get("target_column") is None and inferred_col is not None:
            normalized["target_column"] = inferred_col
        normalized.setdefault("column", None)
        return normalized

    raise ValueError(f"Unsupported foreign key entry type: {type(clean).__name__}")


def normalize_foreign_keys(raw_value: Any, *, drop_malformed: bool = False) -> List[Any]:
    """
    Normalizes database schema foreign_keys across legacy strings, canonical dicts,
    empty/null values, and malformed legacy JSON records.
    """
    if raw_value is None:
        return []

    clean_value = _sanitize_numpy(raw_value)
    if isinstance(clean_value, str):
        items: List[Any] = [clean_value]
    elif isinstance(clean_value, dict):
        items = [clean_value]
    elif isinstance(clean_value, (list, tuple)):
        items = list(clean_value)
    else:
        if drop_malformed:
            return []
        return [clean_value]

    normalized_items: List[Any] = []
    for item in items:
        try:
            normalized = _normalize_foreign_key_entry(item)
        except ValueError:
            if drop_malformed:
                continue
            normalized_items.append(item)
            continue
        if normalized is not None:
            normalized_items.append(normalized)
    return normalized_items


class DatabaseSchemaRecordResponse(BaseModel):
    id: int
    project_id: int
    employee_id: Optional[int] = None
    model_name: str
    table_name: str
    description: Optional[str] = None
    columns: List[Dict[str, Any]] = []
    relationships: List[Dict[str, Any]] = []
    foreign_keys: List[ForeignKeyReference] = []
    indexes: List[str] = []
    migration_script: Optional[str] = None
    is_pending: bool = False
    dependent_modules: List[str] = []

    @field_validator("foreign_keys", mode="before")
    @classmethod
    def _normalize_foreign_keys(cls, v):
        return normalize_foreign_keys(v, drop_malformed=False)

    @field_validator("columns", "relationships", "indexes", "dependent_modules", mode="before")
    @classmethod
    def _default_schema_lists(cls, v):
        return [] if v is None else _sanitize_numpy(v)

    @field_validator("is_pending", mode="before")
    @classmethod
    def _default_pending(cls, v):
        return False if v is None else _sanitize_numpy(v)

    model_config = {"from_attributes": True}

class BugDebtItemResponse(BaseModel):
    id: int
    project_id: int
    employee_id: Optional[int] = None
    issue_code: str
    title: str
    description: str
    classification: str
    severity: str
    priority: str
    affected_module: str
    file_path: Optional[str] = None
    line_number: Optional[int] = None
    evidence_snippet: Optional[str] = None
    investigation_performed: Optional[str] = None
    fixes_attempted: Optional[str] = None
    why_unresolved: Optional[str] = None
    recommended_next_action: Optional[str] = None
    confidence_level: str = "HIGH"
    created_at: datetime

    @field_validator("confidence_level", mode="before")
    @classmethod
    def _default_conf(cls, v):
        return "HIGH" if v is None else v

    @field_validator("line_number", mode="before")
    @classmethod
    def _sanitize_line(cls, v):
        return _sanitize_numpy(v)

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

class BlockerItemResponse(BaseModel):
    id: int
    project_id: int
    employee_id: Optional[int] = None
    title: str
    description: str
    failed_attempts: Optional[str] = None
    external_dependency: Optional[str] = None
    required_assistance: Optional[str] = None
    status: str = "active"
    created_at: datetime

    @field_validator("status", mode="before")
    @classmethod
    def _default_status(cls, v):
        return "active" if v is None else v

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

class KnowledgeGapItemResponse(BaseModel):
    id: int
    project_id: int
    employee_id: Optional[int] = None
    title: str
    category: str
    description: str
    affected_component: Optional[str] = None
    severity: str = "medium"
    created_at: datetime

    @field_validator("severity", mode="before")
    @classmethod
    def _default_severity(cls, v):
        return "medium" if v is None else v

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

class WorkTimelineEventResponse(BaseModel):
    id: int
    project_id: int
    employee_id: int
    timestamp: str
    event_type: str
    title: str
    description: Optional[str] = None
    source_reference: Optional[str] = None
    verification_status: str = "VERIFIED"
    source_url: Optional[str] = None
    created_at: datetime

    @field_validator("verification_status", mode="before")
    @classmethod
    def _default_verif(cls, v):
        return "VERIFIED" if v is None else v

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

class ContinuationActionItemResponse(BaseModel):
    id: int
    project_id: int
    departing_employee_id: Optional[int] = None
    successor_id: Optional[int] = None
    phase: str
    title: str
    description: Optional[str] = None
    priority: str
    is_completed: bool = False
    completed_at: Optional[datetime] = None
    notes: Optional[str] = None
    relevant_files: List[str] = []
    evidence_snippet: Optional[str] = None
    created_at: datetime

    @field_validator("relevant_files", mode="before")
    @classmethod
    def _default_files(cls, v):
        return [] if v is None else _sanitize_numpy(v)

    @field_validator("is_completed", mode="before")
    @classmethod
    def _default_completed(cls, v):
        return False if v is None else _sanitize_numpy(v)

    @field_validator("created_at", mode="before")
    @classmethod
    def _default_created_at(cls, v):
        return datetime.now(timezone.utc) if v is None else v

    model_config = {"from_attributes": True}

class ConflictItemResponse(BaseModel):
    id: int
    project_id: int
    title: str
    statement_a: str
    source_a: str
    statement_b: str
    source_b: str
    conflict_type: str
    resolution_status: str
    assigned_to_user_id: Optional[int] = None
    assigned_to_name: Optional[str] = None
    resolved_by: Optional[str] = None
    resolution_notes: Optional[str] = None
    dismissal_reason: Optional[str] = None
    created_at: datetime

    model_config = {"from_attributes": True}


class SearchResultItem(BaseModel):
    entity_type: str  # project, contributor, file, api, function, component, document, decision, issue, debt, evidence, task
    entity_id: str
    project_id: int
    project_name: str
    title: str
    subtitle: Optional[str] = None
    snippet: Optional[str] = None
    route: str
    badge: Optional[str] = None


class GlobalSearchResponse(BaseModel):
    query: str
    total: int
    categories: Dict[str, List[SearchResultItem]] = {}
    results: List[SearchResultItem] = []

class SourceConnectionResponse(BaseModel):
    id: int
    project_id: int
    source_type: str
    connection_name: str
    repository_url: Optional[str] = None
    branch: str = "main"
    auth_token_preview: Optional[str] = None
    installation_id: Optional[int] = None
    auth_method: str = "public"
    retention_policy: str = "preserve_snapshots"
    sync_status: str = "connected"
    last_synced_at: Optional[datetime] = None
    metadata_json: Dict[str, Any] = {}
    created_at: datetime

    model_config = {"from_attributes": True}

class EmployeePassportResponse(BaseModel):
    employee: EmployeeProfileResponse
    successor: Optional[EmployeeProfileResponse] = None
    timeline: List[WorkTimelineEventResponse] = []
    commits: List[CommitRecordResponse] = []
    pull_requests: List[PullRequestRecordResponse] = []
    api_endpoints: List[APIEndpointRecordResponse] = []
    schema_records: List[DatabaseSchemaRecordResponse] = []
    bugs_and_debt: List[BugDebtItemResponse] = []
    blockers: List[BlockerItemResponse] = []
    knowledge_gaps: List[KnowledgeGapItemResponse] = []
    tasks: List[TaskResponse] = []
    decisions: List[DecisionResponse] = []
    continuation_plan: List[ContinuationActionItemResponse] = []

class HandoverInitiateRequest(BaseModel):
    departing_employee_id: Optional[int] = None
    successor_id: Optional[int] = None
    notes: Optional[str] = None

class HandoverAcknowledgeRequest(BaseModel):
    handover_id: Optional[int] = None
    comments: Optional[str] = None

class HandoverTransitionRequest(BaseModel):
    action: str  # submit_review, approve, request_changes, reopen, cancel
    comments: Optional[str] = None

class EmployeeHandoverResponse(BaseModel):
    id: int
    project_id: int
    departing_employee_id: int
    successor_employee_id: Optional[int] = None
    departing_employee_name: str
    departing_role_title: Optional[str] = None
    successor_employee_name: Optional[str] = None
    successor_role_title: Optional[str] = None
    status: str
    initiation_notes: Optional[str] = None
    evidence_reviewed_at: Optional[datetime] = None
    acknowledged_at: Optional[datetime] = None
    acknowledged_by_name: Optional[str] = None
    acknowledgement_comments: Optional[str] = None
    completed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    commits_count: int = 0
    bugs_count: int = 0
    knowledge_gaps_count: int = 0

    model_config = {"from_attributes": True}

class IncomingWorkspaceResponse(BaseModel):
    handover: Optional[EmployeeHandoverResponse] = None
    passport: Optional[EmployeePassportResponse] = None
    approved_reports: List[HandoverResponse] = []
    readiness: Optional[Dict[str, Any]] = None

class AskCitation(BaseModel):
    source_type: str  # document, commit, api, pull_request, task
    title: str
    reference: str  # URL, file path, commit hash, page number
    quote_snippet: Optional[str] = None

class AskProjectAIRequest(BaseModel):
    project_id: int
    question: str
    employee_id: Optional[int] = None
    role_scope: Optional[str] = "BACKEND"  # BACKEND, FRONTEND, ALL

class AskProjectAIResponse(BaseModel):
    answer: str
    confidence: str  # HIGH, MEDIUM, LOW, INSUFFICIENT_EVIDENCE
    citations: List[AskCitation] = []
    missing_evidence_notice: Optional[str] = None
    contradictions_noted: Optional[str] = None
    recommended_follow_ups: List[str] = []
    diagnostic_details: Optional[str] = None
    evidence_coverage: Optional[Dict[str, Any]] = None


