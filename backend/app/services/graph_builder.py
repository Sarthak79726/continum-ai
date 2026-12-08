from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.models.all_models import (
    APIEndpointRecord,
    BlockerItem,
    BugClassification,
    BugDebtItem,
    CommitRecord,
    ContinuationActionItem,
    DatabaseSchemaRecord,
    Decision,
    Dependency,
    Document,
    EmployeeHandover,
    EmployeeProfile,
    ExtractedKnowledge,
    KnowledgeGapItem,
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    Project,
    PullRequestRecord,
    Risk,
    SourceConnection,
    Task,
)

logger = logging.getLogger("continuum.graph")

GRAPH_VIEWS = [
    "overview",
    "architecture",
    "contributors",
    "apis",
    "database",
    "risks",
    "handover",
    "timeline",
    "all",
]


def _slug(val: str) -> str:
    return re.sub(r"[^a-z0-9._:/-]+", "_", (val or "").strip().lower()).strip("_") or "item"


def _normalize_route_path(path: str) -> str:
    p = (path or "/").strip()
    if len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    return p


class KnowledgeGraphBuilder:
    """
    Reconstructs and persists Knowledge Graph 2.0 for any Continuum AI project.
    Produces architecture-first, evidence-grounded nodes and semantic directed edges
    without duplicating entities across repeated syncs or AI reconstructions.
    """

    def rebuild_project_graph(self, project_id: int, db: Session) -> Dict[str, Any]:
        """Idempotently builds and persists nodes and edges for the project."""
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise ValueError(f"Project {project_id} not found")

        nodes_map: Dict[str, Dict[str, Any]] = {}
        edges_map: Dict[str, Dict[str, Any]] = {}

        def add_node(
            node_key: str,
            node_type: str,
            display_name: str,
            description: str = "",
            confidence: str = "VERIFIED",
            status: Optional[str] = None,
            severity: Optional[str] = None,
            parent_key: Optional[str] = None,
            source_url: Optional[str] = None,
            evidence_refs: Optional[List[str]] = None,
            metadata: Optional[Dict[str, Any]] = None,
        ) -> str:
            existing = nodes_map.get(node_key)
            if existing:
                if evidence_refs:
                    merged_ev = list(dict.fromkeys([*existing["evidence_refs"], *evidence_refs]))[:12]
                    existing["evidence_refs"] = merged_ev
                if metadata:
                    existing["metadata"].update({k: v for k, v in metadata.items() if v is not None})
                if source_url and not existing.get("source_url"):
                    existing["source_url"] = source_url
                return node_key

            nodes_map[node_key] = {
                "node_key": node_key[:180],
                "node_type": node_type[:60],
                "display_name": (display_name or node_key)[:255],
                "description": (description or "")[:2000],
                "confidence": confidence[:40],
                "status": status[:60] if status else None,
                "severity": severity[:40] if severity else None,
                "parent_key": parent_key[:180] if parent_key else None,
                "source_url": source_url[:500] if source_url else None,
                "evidence_refs": list(dict.fromkeys([e for e in (evidence_refs or []) if e]))[:12],
                "metadata": metadata or {},
            }
            return node_key

        def add_edge(
            source_key: str,
            target_key: str,
            relationship_type: str,
            label: Optional[str] = None,
            confidence: str = "VERIFIED",
            evidence: Optional[str] = None,
            metadata: Optional[Dict[str, Any]] = None,
        ) -> None:
            if source_key == target_key:
                return
            edge_key = f"{source_key}__{relationship_type}__{target_key}"[:255]
            if edge_key in edges_map:
                return
            edges_map[edge_key] = {
                "edge_key": edge_key,
                "source_key": source_key[:180],
                "target_key": target_key[:180],
                "relationship_type": relationship_type[:80],
                "label": (label or relationship_type.replace("_", " "))[:160],
                "confidence": confidence[:40],
                "evidence": (evidence or "")[:1000] if evidence else None,
                "metadata": metadata or {},
            }

        # 1. Root Project Node
        root_key = f"proj_{project.id}"
        add_node(
            node_key=root_key,
            node_type="project",
            display_name=project.name,
            description=project.description or "Root institutional project",
            confidence="VERIFIED",
            status=project.status,
            metadata={"project_id": project.id, "is_demo": bool(project.is_demo)},
        )

        # Fetch all project entities
        sources = db.query(SourceConnection).filter(SourceConnection.project_id == project.id).all()
        employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project.id).all()
        handovers = db.query(EmployeeHandover).filter(EmployeeHandover.project_id == project.id).all()
        commits = db.query(CommitRecord).filter(CommitRecord.project_id == project.id).order_by(CommitRecord.timestamp.desc()).all()
        prs = db.query(PullRequestRecord).filter(PullRequestRecord.project_id == project.id).all()
        db_apis = db.query(APIEndpointRecord).filter(APIEndpointRecord.project_id == project.id).all()
        db_schemas = db.query(DatabaseSchemaRecord).filter(DatabaseSchemaRecord.project_id == project.id).all()
        bugs_debt = db.query(BugDebtItem).filter(BugDebtItem.project_id == project.id).all()
        blockers = db.query(BlockerItem).filter(BlockerItem.project_id == project.id).all()
        gaps = db.query(KnowledgeGapItem).filter(KnowledgeGapItem.project_id == project.id).all()
        decisions = db.query(Decision).filter(Decision.project_id == project.id).all()
        risks = db.query(Risk).filter(Risk.project_id == project.id).all()
        dependencies = db.query(Dependency).filter(Dependency.project_id == project.id).all()
        tasks = db.query(Task).filter(Task.project_id == project.id).all()
        documents = db.query(Document).filter(Document.project_id == project.id).all()
        actions = db.query(ContinuationActionItem).filter(ContinuationActionItem.project_id == project.id).all()
        overview_entry = db.query(ExtractedKnowledge).filter(
            ExtractedKnowledge.project_id == project.id,
            ExtractedKnowledge.category == "overview",
        ).first()

        # Primary GitHub URL helper
        primary_repo_url: Optional[str] = None
        primary_branch = "main"
        for sc in sources:
            if sc.repository_url:
                primary_repo_url = sc.repository_url.rstrip("/")
                primary_branch = sc.branch or "main"
                break

        def gh_file_url(path: str) -> Optional[str]:
            if not primary_repo_url or not path:
                return None
            clean = path.replace("\\", "/").lstrip("/")
            if "continuum-campus/smart-campus-core" in primary_repo_url:
                return None
            return f"{primary_repo_url}/blob/{primary_branch}/{clean}"

        # 2. Contributor & Successor Profiles
        emp_commits_map: Dict[int, List[CommitRecord]] = {}
        emp_files_map: Dict[int, Dict[str, int]] = {}
        file_emp_counts: Dict[str, Dict[int, int]] = {}

        for c in commits:
            emp_commits_map.setdefault(c.employee_id, []).append(c)
            for f in (c.changed_files or []):
                nf = f.replace("\\", "/")
                emp_files_map.setdefault(c.employee_id, {})
                emp_files_map[c.employee_id][nf] = emp_files_map[c.employee_id].get(nf, 0) + 1
                file_emp_counts.setdefault(nf, {})
                file_emp_counts[nf][c.employee_id] = file_emp_counts[nf].get(c.employee_id, 0) + 1

        successor_emp_ids = {h.successor_employee_id for h in handovers if h.successor_employee_id}
        departing_emp_ids = {h.departing_employee_id for h in handovers}

        emp_key_by_id: Dict[int, str] = {}
        emp_name_by_id: Dict[int, str] = {}
        for emp in employees:
            e_commits = emp_commits_map.get(emp.id, [])
            e_prs = [p for p in prs if p.employee_id == emp.id]
            e_files = sorted(emp_files_map.get(emp.id, {}).items(), key=lambda kv: kv[1], reverse=True)
            is_pure_successor = emp.id in successor_emp_ids and emp.id not in departing_emp_ids and len(e_commits) == 0 and len(e_prs) == 0
            node_type = "successor" if is_pure_successor else "contributor"
            ekey = f"emp_{emp.id}"
            emp_key_by_id[emp.id] = ekey
            emp_name_by_id[emp.id] = emp.name

            github_handle = None
            if emp.employee_id_code and emp.employee_id_code.startswith("gh:"):
                github_handle = emp.employee_id_code[3:]

            add_node(
                node_key=ekey,
                node_type=node_type,
                display_name=emp.name,
                description=emp.contribution_summary or f"{emp.role_title} ({emp.department})",
                confidence="VERIFIED" if (e_commits or e_prs or is_pure_successor) else "AI-INFERRED",
                status=emp.handover_status,
                parent_key=root_key,
                source_url=f"https://github.com/{github_handle}" if github_handle else None,
                evidence_refs=[
                    f"{len(e_commits)} commits",
                    f"{len(e_prs)} PRs",
                    f"{len(e_files)} touched files",
                ],
                metadata={
                    "employee_id": emp.id,
                    "role_title": emp.role_title,
                    "department": emp.department,
                    "github_handle": github_handle,
                    "responsibilities": emp.responsibilities or [],
                    "commit_count": len(e_commits),
                    "pr_count": len(e_prs),
                    "modified_files": [{"path": fp, "commits": cnt} for fp, cnt in e_files[:25]],
                    "assigned_successor_id": emp.assigned_successor_id,
                    "user_id": emp.user_id,
                    "handover_status": emp.handover_status,
                },
            )
            if node_type == "contributor":
                add_edge(ekey, root_key, "CONTRIBUTED_TO", f"Contributes ({len(e_commits)} commits)", confidence="VERIFIED")

        # 3. Repository, Branches, Static Code Inventory (Files, Components, Modules, ML, Deployments, Dependencies)
        combined_inventory: Dict[str, Any] = {
            "components": [],
            "module_dependencies": [],
            "endpoints": [],
            "schemas": [],
            "db_engines": [],
            "functions": [],
            "classes": [],
            "ml_models": [],
            "datasets": [],
            "deployments": [],
            "dependencies": [],
            "todos": [],
            "incomplete_stubs": [],
            "env_vars": [],
            "env_example_keys": [],
            "file_summaries": [],
            "file_test_coverage": {},
            "test_files": [],
            "analyzed_languages": [],
        }

        file_key_by_path: Dict[str, str] = {}
        comp_key_by_file: Dict[str, str] = {}
        comp_key_map: Dict[str, str] = {}  # raw key -> graph node_key

        for sc in sources:
            meta = sc.metadata_json or {}
            repo_key = f"repo_{sc.id}"
            add_node(
                node_key=repo_key,
                node_type="repository",
                display_name=sc.connection_name,
                description=f"{sc.source_type.upper()} repository on branch '{sc.branch}' ({meta.get('mode', 'sync')})",
                confidence="VERIFIED",
                status=sc.sync_status,
                parent_key=root_key,
                source_url=sc.repository_url,
                evidence_refs=[
                    f"{meta.get('commits_synced', len(commits))} commits",
                    f"{meta.get('files_discovered', 0)} files",
                    f"{meta.get('code_files_analyzed', 0)} code files analyzed",
                ],
                metadata={
                    "source_id": sc.id,
                    "branch": sc.branch,
                    "branches": meta.get("branches") or [sc.branch],
                    "sync_status": sc.sync_status,
                    "files_discovered": meta.get("files_discovered", 0),
                    "files_analyzed": meta.get("code_files_analyzed", 0),
                    "commits_discovered": meta.get("commits_discovered", 0),
                    "commits_synced": meta.get("commits_synced", 0),
                    "sync_warning": meta.get("sync_warning"),
                    "last_error": meta.get("last_error"),
                },
            )
            add_edge(repo_key, root_key, "BELONGS_TO", "BELONGS_TO", confidence="VERIFIED")

            for br_name in (meta.get("branches") or [sc.branch])[:5]:
                if not br_name:
                    continue
                br_key = f"branch_{sc.id}_{_slug(br_name)}"
                add_node(
                    node_key=br_key,
                    node_type="branch",
                    display_name=br_name,
                    description=f"Repository branch in {sc.connection_name}",
                    confidence="VERIFIED",
                    status="DEFAULT" if br_name == sc.branch else "ACTIVE",
                    parent_key=repo_key,
                    source_url=f"{sc.repository_url.rstrip('/')}/tree/{br_name}" if sc.repository_url and "continuum-campus" not in sc.repository_url else None,
                    metadata={"branch": br_name, "repository": sc.connection_name},
                )
                add_edge(repo_key, br_key, "CONTAINS", "Branch", confidence="VERIFIED")

            inv = meta.get("code_inventory") or {}
            for list_key in (
                "components", "module_dependencies", "endpoints", "schemas",
                "db_engines", "functions", "classes", "ml_models", "datasets",
                "deployments", "dependencies", "todos", "incomplete_stubs",
                "env_vars", "env_example_keys", "file_summaries", "test_files",
                "analyzed_languages",
            ):
                if inv.get(list_key):
                    combined_inventory[list_key].extend(inv[list_key])
            if inv.get("file_test_coverage"):
                combined_inventory["file_test_coverage"].update(inv["file_test_coverage"])

        # 4. Architectural Components (Strictly dynamically detected; fallback to ExtractedKnowledge only if no code components)
        detected_components = combined_inventory["components"]
        if not detected_components and overview_entry and isinstance(overview_entry.structured_content, dict):
            for idx, comp_name in enumerate(overview_entry.structured_content.get("important_technical_components") or []):
                detected_components.append({
                    "key": f"overview_{_slug(comp_name)}_{idx}",
                    "name": comp_name,
                    "description": f"Technical subsystem extracted from project documents for {project.name}",
                    "files": [],
                    "inferred": True,
                })

        for comp in detected_components:
            raw_ckey = comp.get("key") or _slug(comp.get("name", "component"))
            ckey = f"comp_{raw_ckey}"
            comp_key_map[raw_ckey] = ckey
            comp_files = comp.get("files") or []
            is_inferred = bool(comp.get("inferred"))
            add_node(
                node_key=ckey,
                node_type="component",
                display_name=comp.get("name") or raw_ckey,
                description=comp.get("description") or f"Architectural component ({len(comp_files)} files)",
                confidence="AI-INFERRED" if is_inferred else "VERIFIED",
                status="ACTIVE",
                parent_key=root_key,
                evidence_refs=[f"Files: {', '.join(comp_files[:4])}"] if comp_files else ["Project Overview"],
                metadata={
                    "component_key": raw_ckey,
                    "files": comp_files,
                    "route_count": comp.get("route_count", 0),
                    "function_count": comp.get("function_count", 0),
                    "ml_models": comp.get("ml_models") or [],
                    "datasets": comp.get("datasets") or [],
                },
            )
            add_edge(root_key, ckey, "CONTAINS", "CONTAINS", confidence="AI-INFERRED" if is_inferred else "VERIFIED")
            for fp in comp_files:
                comp_key_by_file[fp] = ckey

        # 5. Source Files & Key Classes/Functions
        file_summary_map = {fs["file_path"]: fs for fs in combined_inventory["file_summaries"] if fs.get("file_path")}
        funcs_by_file: Dict[str, List[Dict[str, Any]]] = {}
        for fn in combined_inventory["functions"]:
            funcs_by_file.setdefault(fn["file_path"], []).append(fn)
        classes_by_file: Dict[str, List[Dict[str, Any]]] = {}
        for cl in combined_inventory["classes"]:
            classes_by_file.setdefault(cl["file_path"], []).append(cl)

        for fp, fs in file_summary_map.items():
            fkey = f"file_{_slug(fp)}"
            file_key_by_path[fp] = fkey
            parent_ckey = comp_key_by_file.get(fp) or root_key
            contributors_touching = file_emp_counts.get(fp, {})
            contrib_details = [
                {"employee_id": eid, "name": emp_name_by_id.get(eid, f"Employee #{eid}"), "commits": cnt}
                for eid, cnt in sorted(contributors_touching.items(), key=lambda kv: kv[1], reverse=True)
            ]
            f_funcs = funcs_by_file.get(fp, [])
            f_classes = classes_by_file.get(fp, [])

            add_node(
                node_key=fkey,
                node_type="source_file",
                display_name=fp,
                description=f"{fs.get('lines', 0)} lines • {len(f_funcs)} functions • {fs.get('routes_count', 0)} routes • Tests: {fs.get('test_coverage', 'UNVERIFIED')}",
                confidence="VERIFIED",
                status=fs.get("test_coverage", "UNVERIFIED"),
                parent_key=parent_ckey,
                source_url=gh_file_url(fp),
                evidence_refs=[f"AST analyzed ({fp})", f"Coverage: {fs.get('test_coverage', 'UNVERIFIED')}"],
                metadata={
                    "file_path": fp,
                    "component_key": fs.get("component_key"),
                    "component_name": fs.get("component_name"),
                    "lines": fs.get("lines", 0),
                    "functions": [fn["name"] for fn in f_funcs[:20]],
                    "classes": [cl["name"] for cl in f_classes[:15]],
                    "routes_count": fs.get("routes_count", 0),
                    "contributors": contrib_details,
                    "test_coverage": fs.get("test_coverage"),
                },
            )
            add_edge(parent_ckey, fkey, "CONTAINS", "CONTAINS", confidence="VERIFIED")

            # Contributor -> File edges (MODIFIED)
            for eid, cnt in contributors_touching.items():
                ekey = emp_key_by_id.get(eid)
                if ekey:
                    add_edge(ekey, fkey, "MODIFIED", f"MODIFIED ({cnt} commits)", confidence="VERIFIED", evidence=f"{cnt} synced commits touched {fp}")

        # Contributor -> Component edges (CONTRIBUTED_TO, or OWNS only when strong evidence >=60% & >=2 commits)
        comp_emp_commits: Dict[str, Dict[int, int]] = {}
        comp_total_commits: Dict[str, int] = {}
        for fp, ckey in comp_key_by_file.items():
            for eid, cnt in file_emp_counts.get(fp, {}).items():
                comp_emp_commits.setdefault(ckey, {})
                comp_emp_commits[ckey][eid] = comp_emp_commits[ckey].get(eid, 0) + cnt
                comp_total_commits[ckey] = comp_total_commits.get(ckey, 0) + cnt

        for ckey, counts_by_emp in comp_emp_commits.items():
            total_c = comp_total_commits.get(ckey, 0)
            for eid, cnt in counts_by_emp.items():
                ekey = emp_key_by_id.get(eid)
                if not ekey:
                    continue
                share = (cnt / total_c) if total_c > 0 else 0
                if share >= 0.6 and cnt >= 2:
                    add_edge(
                        ekey, ckey, "OWNS",
                        f"Primary Contributor ({int(share * 100)}%)",
                        confidence="VERIFIED",
                        evidence=f"Authored {cnt}/{total_c} tracked file modifications in component",
                    )
                else:
                    add_edge(
                        ekey, ckey, "CONTRIBUTED_TO",
                        f"CONTRIBUTED_TO ({cnt} edits)",
                        confidence="VERIFIED",
                        evidence=f"Modified {cnt} files in component",
                    )

        # Internal Module Import Edges + Cross-Component Dependencies
        seen_comp_deps: Set[Tuple[str, str]] = set()
        for mdep in combined_inventory["module_dependencies"]:
            sf = (mdep.get("source_file") or "").replace("\\", "/")
            tf = (mdep.get("target_file") or "").replace("\\", "/")
            skey = file_key_by_path.get(sf)
            tkey = file_key_by_path.get(tf)
            if skey and tkey:
                syms = mdep.get("symbols") or []
                lbl = f"IMPORTS ({', '.join(syms[:2])})" if syms else "IMPORTS"
                add_edge(skey, tkey, "IMPORTS", lbl, confidence="VERIFIED", evidence=mdep.get("evidence"))
                sc_comp = comp_key_by_file.get(sf)
                tc_comp = comp_key_by_file.get(tf)
                if sc_comp and tc_comp and sc_comp != tc_comp and (sc_comp, tc_comp) not in seen_comp_deps:
                    seen_comp_deps.add((sc_comp, tc_comp))
                    add_edge(sc_comp, tc_comp, "DEPENDS_ON", f"DEPENDS_ON ({sf} -> {tf})", confidence="VERIFIED", evidence=mdep.get("evidence"))

        # 6. Database & Database Tables (ONLY if real schemas/tables exist — NEVER fabricate!)
        db_table_key_by_name: Dict[str, str] = {}
        has_real_db = bool(db_schemas or combined_inventory["schemas"])
        if has_real_db:
            db_engines = sorted(set(combined_inventory["db_engines"])) or ["Relational Database"]
            db_node_key = f"db_{_slug(db_engines[0])}"
            db_parent = comp_key_map.get("database") or root_key
            add_node(
                node_key=db_node_key,
                node_type="database",
                display_name=" & ".join(db_engines),
                description=f"Detected persistent datastore ({', '.join(db_engines)})",
                confidence="VERIFIED",
                status="ACTIVE",
                parent_key=db_parent,
                metadata={"engines": db_engines},
            )
            add_edge(db_parent, db_node_key, "CONTAINS", "MANAGES", confidence="VERIFIED")

            # Merge DB schemas from DB rows and AST inventory without duplicating table names
            schema_entries: Dict[str, Dict[str, Any]] = {}
            for sc_row in db_schemas:
                tname = sc_row.table_name
                schema_entries[tname.lower()] = {
                    "table_name": tname,
                    "model_name": sc_row.model_name,
                    "description": sc_row.description or f"Table {tname}",
                    "columns": sc_row.columns or [],
                    "foreign_keys": sc_row.foreign_keys or [],
                    "relationships": sc_row.relationships or [],
                    "migration_script": sc_row.migration_script,
                    "is_pending": bool(sc_row.is_pending),
                    "employee_id": sc_row.employee_id,
                    "file_path": None,
                }
            for sc_ast in combined_inventory["schemas"]:
                tname = sc_ast.get("table_name") or "table"
                key_low = tname.lower()
                if key_low not in schema_entries:
                    schema_entries[key_low] = {
                        "table_name": tname,
                        "model_name": sc_ast.get("model_name") or tname,
                        "description": sc_ast.get("description") or f"Table {tname}",
                        "columns": sc_ast.get("columns") or [],
                        "foreign_keys": sc_ast.get("foreign_keys") or [],
                        "relationships": sc_ast.get("relationships") or [],
                        "migration_script": sc_ast.get("migration_script"),
                        "is_pending": False,
                        "employee_id": None,
                        "file_path": sc_ast.get("file_path"),
                        "line_number": sc_ast.get("line_number"),
                    }
                elif sc_ast.get("file_path") and not schema_entries[key_low].get("file_path"):
                    schema_entries[key_low]["file_path"] = sc_ast.get("file_path")

            for key_low, sc_info in schema_entries.items():
                tbl_key = f"tbl_{_slug(sc_info['table_name'])}"
                db_table_key_by_name[key_low] = tbl_key
                db_table_key_by_name[sc_info["model_name"].lower()] = tbl_key
                fpath = sc_info.get("file_path")
                add_node(
                    node_key=tbl_key,
                    node_type="database_table",
                    display_name=f"Table: {sc_info['table_name']}",
                    description=sc_info["description"],
                    confidence="VERIFIED",
                    status="PENDING_MIGRATION" if sc_info.get("is_pending") else "ACTIVE",
                    parent_key=db_node_key,
                    source_url=gh_file_url(fpath) if fpath else None,
                    evidence_refs=[
                        f"Model: {sc_info['model_name']}",
                        f"{len(sc_info['columns'])} columns",
                        *(["Migration: " + str(sc_info["migration_script"])] if sc_info.get("migration_script") else []),
                    ],
                    metadata={
                        "table_name": sc_info["table_name"],
                        "model_name": sc_info["model_name"],
                        "columns": sc_info["columns"],
                        "foreign_keys": sc_info["foreign_keys"],
                        "migration_script": sc_info.get("migration_script"),
                        "file_path": fpath,
                    },
                )
                add_edge(db_node_key, tbl_key, "CONTAINS", "STORES", confidence="VERIFIED")
                if fpath and fpath in file_key_by_path:
                    add_edge(file_key_by_path[fpath], tbl_key, "CONTAINS", "DEFINES_SCHEMA", confidence="VERIFIED")
                if sc_info.get("employee_id") and sc_info["employee_id"] in emp_key_by_id:
                    add_edge(emp_key_by_id[sc_info["employee_id"]], tbl_key, "CONTRIBUTED_TO", "Maintains Schema", confidence="VERIFIED")

            # Foreign key edges between tables
            for sc_info in schema_entries.values():
                src_tbl = db_table_key_by_name.get(sc_info["table_name"].lower())
                for fk in sc_info.get("foreign_keys") or []:
                    if isinstance(fk, dict) and fk.get("target_table"):
                        tgt_tbl = db_table_key_by_name.get(str(fk["target_table"]).lower())
                        if src_tbl and tgt_tbl and src_tbl != tgt_tbl:
                            add_edge(src_tbl, tgt_tbl, "DEPENDS_ON", f"FK -> {fk['target_table']}", confidence="VERIFIED")

        # 7. API Endpoints (Merged from APIEndpointRecord + AST endpoints, grouping trailing-slash aliases cleanly)
        canonical_apis: Dict[Tuple[str, str], Dict[str, Any]] = {}

        for ep_ast in combined_inventory["endpoints"]:
            method = (ep_ast.get("method") or "GET").upper()
            norm_p = _normalize_route_path(ep_ast.get("endpoint_path") or "/")
            handler = ep_ast.get("handler") or norm_p
            mod = (ep_ast.get("backend_module") or "").replace("\\", "/")
            group_id = (method, f"{mod}:{handler}")
            entry = canonical_apis.setdefault(group_id, {
                "method": method,
                "primary_path": norm_p,
                "aliases": [],
                "handler": handler,
                "file_path": mod,
                "line_number": ep_ast.get("line_number"),
                "description": ep_ast.get("description") or f"Route {method} {norm_p}",
                "auth_required": bool(ep_ast.get("auth_required", False)),
                "request_params": ep_ast.get("request_params") or {},
                "request_body": ep_ast.get("request_body") or {},
                "response_structure": ep_ast.get("response_structure") or {},
                "called_functions": list(ep_ast.get("called_functions") or []),
                "reads_tables": list(ep_ast.get("reads_tables") or []),
                "writes_tables": list(ep_ast.get("writes_tables") or []),
                "database_tables": list(ep_ast.get("database_tables") or []),
                "test_coverage_status": ep_ast.get("test_coverage_status", "MISSING_TESTS"),
                "implementation_status": ep_ast.get("implementation_status", "COMPLETED"),
                "source_reference": ep_ast.get("source_reference"),
                "employee_ids": set(),
            })
            if len(norm_p) > len(entry["primary_path"]) and "/api/" in norm_p:
                entry["primary_path"] = norm_p
            raw_ep = ep_ast.get("endpoint_path") or norm_p
            if raw_ep not in entry["aliases"]:
                entry["aliases"].append(raw_ep)

        for api_rec in db_apis:
            method = (api_rec.method or "GET").upper()
            norm_p = _normalize_route_path(api_rec.endpoint_path or "/")
            mod = (api_rec.backend_module or "").replace("\\", "/")
            # Match existing AST entry by path if possible
            matched_entry = None
            for cand in canonical_apis.values():
                if cand["method"] == method and (norm_p == _normalize_route_path(cand["primary_path"]) or norm_p in [_normalize_route_path(a) for a in cand["aliases"]]):
                    matched_entry = cand
                    break
            if not matched_entry:
                matched_entry = canonical_apis.setdefault((method, f"db:{norm_p}"), {
                    "method": method,
                    "primary_path": norm_p,
                    "aliases": [api_rec.endpoint_path],
                    "handler": api_rec.source_reference or norm_p,
                    "file_path": mod,
                    "line_number": None,
                    "description": api_rec.description or f"{method} {norm_p}",
                    "auth_required": bool(api_rec.auth_required),
                    "request_params": api_rec.request_params or {},
                    "request_body": api_rec.request_body or {},
                    "response_structure": api_rec.response_structure or {},
                    "called_functions": [],
                    "reads_tables": [],
                    "writes_tables": [],
                    "database_tables": api_rec.database_tables or [],
                    "test_coverage_status": api_rec.test_coverage_status or "MISSING_TESTS",
                    "implementation_status": api_rec.implementation_status or "COMPLETED",
                    "source_reference": api_rec.source_reference,
                    "employee_ids": set(),
                })
            if api_rec.employee_id:
                matched_entry["employee_ids"].add(api_rec.employee_id)

        api_node_by_path: Dict[str, str] = {}
        func_node_by_name: Dict[str, str] = {}
        # Register top service functions called by APIs or imported modules
        called_service_funcs: Set[str] = set()
        for ep_info in canonical_apis.values():
            for cf in ep_info.get("called_functions") or []:
                called_service_funcs.add(cf)

        for fn in combined_inventory["functions"]:
            fn_short = fn["name"].split(".")[-1]
            if fn_short in called_service_funcs:
                fn_key = f"fn_{_slug(fn['file_path'])}_{_slug(fn['name'])}"
                func_node_by_name[fn_short] = fn_key
                fk_parent = file_key_by_path.get(fn["file_path"]) or comp_key_by_file.get(fn["file_path"]) or root_key
                add_node(
                    node_key=fn_key,
                    node_type="function",
                    display_name=f"{fn['name']}()",
                    description=f"Function defined in {fn['file_path']}:{fn['line_number']}",
                    confidence="VERIFIED",
                    status="STUB" if fn.get("is_stub") else "IMPLEMENTED",
                    parent_key=fk_parent,
                    source_url=f"{gh_file_url(fn['file_path'])}#L{fn['line_number']}" if gh_file_url(fn["file_path"]) else None,
                    metadata=fn,
                )
                add_edge(fk_parent, fn_key, "CONTAINS", "DEFINES", confidence="VERIFIED")

        for ep_info in list(canonical_apis.values())[:30]:
            method = ep_info["method"]
            primary_path = ep_info["primary_path"]
            ep_key = f"api_{_slug(method)}_{_slug(primary_path)}"
            aliases = ep_info.get("aliases") or [primary_path]
            fpath = ep_info.get("file_path") or ""
            parent_file_key = file_key_by_path.get(fpath)
            parent_comp_key = comp_key_by_file.get(fpath) or comp_key_map.get("backend_api") or root_key
            src_ref = ep_info.get("source_reference") or (f"{fpath}:{ep_info['line_number']}" if ep_info.get("line_number") else fpath)
            line_no = ep_info.get("line_number")
            gh_link = f"{gh_file_url(fpath)}#L{line_no}" if (gh_file_url(fpath) and line_no) else gh_file_url(fpath)

            label_suffix = f" (+{len(aliases) - 1})" if len(aliases) > 1 else ""
            add_node(
                node_key=ep_key,
                node_type="api_endpoint",
                display_name=f"{method} {primary_path}{label_suffix}",
                description=ep_info["description"],
                confidence="VERIFIED",
                status=ep_info["implementation_status"],
                parent_key=parent_file_key or parent_comp_key,
                source_url=gh_link,
                evidence_refs=[src_ref] if src_ref else [],
                metadata={
                    "method": method,
                    "endpoint_path": primary_path,
                    "aliases": aliases,
                    "handler": ep_info.get("handler"),
                    "file_path": fpath,
                    "line_number": line_no,
                    "auth_required": ep_info.get("auth_required", False),
                    "request_params": ep_info.get("request_params") or {},
                    "request_body": ep_info.get("request_body") or {},
                    "response_structure": ep_info.get("response_structure") or {},
                    "test_coverage_status": ep_info.get("test_coverage_status"),
                    "called_functions": ep_info.get("called_functions") or [],
                    "database_tables": ep_info.get("database_tables") or [],
                },
            )
            for al in aliases:
                api_node_by_path[al] = ep_key
            api_node_by_path[primary_path] = ep_key

            add_edge(parent_comp_key, ep_key, "EXPOSES", "EXPOSES", confidence="VERIFIED")
            if parent_file_key:
                add_edge(ep_key, parent_file_key, "IMPLEMENTED_IN", "IMPLEMENTED_IN", confidence="VERIFIED")

            # Called functions
            for cf in ep_info.get("called_functions") or []:
                fn_k = func_node_by_name.get(cf)
                if fn_k:
                    add_edge(ep_key, fn_k, "CALLS", f"CALLS {cf}()", confidence="VERIFIED")

            # Database table READS / WRITES
            for rtbl in ep_info.get("reads_tables") or []:
                tk = db_table_key_by_name.get(rtbl.lower())
                if tk:
                    add_edge(ep_key, tk, "READS", "READS", confidence="VERIFIED")
            for wtbl in ep_info.get("writes_tables") or []:
                tk = db_table_key_by_name.get(wtbl.lower())
                if tk:
                    add_edge(ep_key, tk, "WRITES", "WRITES", confidence="VERIFIED")

            # Attribution ONLY where supported (either recorded on APIEndpointRecord or commit history touched the file)
            file_touchers = file_emp_counts.get(fpath, {}) if fpath else {}
            attributed_emps = set(ep_info.get("employee_ids") or set())
            if file_touchers:
                for eid, cnt in file_touchers.items():
                    ekey = emp_key_by_id.get(eid)
                    if ekey:
                        add_edge(ekey, ep_key, "MODIFIED", f"MODIFIED ({cnt} commits in {fpath})", confidence="VERIFIED")
            elif attributed_emps:
                for eid in attributed_emps:
                    ekey = emp_key_by_id.get(eid)
                    if ekey:
                        add_edge(ekey, ep_key, "CONTRIBUTED_TO", "Attributed API", confidence="AI-INFERRED")

        # 8. ML Models, Datasets & External Dependencies
        ml_comp_key = comp_key_map.get("ml_pipeline") or comp_key_map.get("nlp_engine") or root_key
        model_keys: List[str] = []
        for m in combined_inventory["ml_models"]:
            mkey = f"ml_{_slug(m['name'])}"
            model_keys.append(mkey)
            add_node(
                node_key=mkey,
                node_type="ml_model",
                display_name=m["name"],
                description=m.get("evidence") or f"Serialized ML model artifact ({m.get('format', 'model')})",
                confidence="VERIFIED",
                status="ARTIFACT",
                parent_key=ml_comp_key,
                source_url=gh_file_url(m.get("file_path") or ""),
                evidence_refs=[m.get("file_path") or m["name"]],
                metadata=m,
            )
            add_edge(ml_comp_key, mkey, "CONTAINS", "ARTIFACT", confidence="VERIFIED")
            for rf in m.get("referenced_by") or []:
                fkey = file_key_by_path.get(rf)
                if fkey:
                    rel = "TRAINS" if "train" in rf.lower() else "USES"
                    add_edge(fkey, mkey, rel, rel, confidence="VERIFIED")

        for ds in combined_inventory["datasets"]:
            dkey = f"ds_{_slug(ds['name'])}"
            add_node(
                node_key=dkey,
                node_type="dataset",
                display_name=ds["name"],
                description=ds.get("evidence") or f"Dataset file {ds.get('file_path', '')}",
                confidence="VERIFIED",
                status="DATASET",
                parent_key=ml_comp_key,
                source_url=gh_file_url(ds.get("file_path") or ""),
                evidence_refs=[ds.get("file_path") or ds["name"]],
                metadata=ds,
            )
            used = False
            for rf in ds.get("referenced_by") or []:
                fkey = file_key_by_path.get(rf)
                if fkey:
                    add_edge(fkey, dkey, "USES", "USES", confidence="VERIFIED")
                    used = True
            if not used:
                add_edge(ml_comp_key, dkey, "USES", "DATASET", confidence="VERIFIED")
            for mk in model_keys:
                add_edge(mk, dkey, "USES", "TRAINED_WITH", confidence="AI-INFERRED")

        # Deployment nodes
        deploy_comp_key = comp_key_map.get("deployment") or root_key
        for dep in combined_inventory["deployments"]:
            dp_key = f"deploy_{_slug(dep.get('file_path') or dep['name'])}"
            add_node(
                node_key=dp_key,
                node_type="deployment",
                display_name=dep["name"],
                description=dep.get("details") or f"Deployed on {dep.get('platform')}",
                confidence="VERIFIED",
                status="CONFIGURED",
                parent_key=deploy_comp_key,
                source_url=gh_file_url(dep.get("file_path") or ""),
                evidence_refs=[dep.get("file_path") or dep["name"]],
                metadata=dep,
            )
            add_edge(root_key, dp_key, "DEPENDS_ON", f"DEPLOYED_VIA ({dep.get('platform')})", confidence="VERIFIED")
            for tgt in dep.get("entry_targets") or []:
                fkey = file_key_by_path.get(tgt)
                if fkey:
                    add_edge(dp_key, fkey, "DEPENDS_ON", "ROUTES_TO", confidence="VERIFIED")

        # External Package Dependencies (condensed cleanly if > 10)
        ext_deps = list(dict.fromkeys(combined_inventory["dependencies"]))
        if ext_deps:
            dep_key = "dep_external_packages"
            add_node(
                node_key=dep_key,
                node_type="dependency",
                display_name=f"Runtime Packages ({len(ext_deps)})",
                description=f"Declared dependencies: {', '.join(ext_deps[:12])}",
                confidence="VERIFIED",
                status="MANIFEST",
                parent_key=root_key,
                metadata={"packages": ext_deps[:60]},
            )
            target_comp = comp_key_map.get("backend_api") or root_key
            add_edge(target_comp, dep_key, "DEPENDS_ON", f"DEPENDS_ON ({len(ext_deps)} pkgs)", confidence="VERIFIED")
        for idx, dep_row in enumerate(dependencies[:10]):
            dkey = f"dep_row_{dep_row.id}"
            add_node(
                node_key=dkey,
                node_type="dependency",
                display_name=dep_row.target_title,
                description=dep_row.description or f"{dep_row.source_title} -> {dep_row.target_title}",
                confidence="VERIFIED" if dep_row.evidence else "AI-INFERRED",
                parent_key=root_key,
                evidence_refs=[dep_row.evidence] if dep_row.evidence else [],
                metadata={"source_title": dep_row.source_title, "target_title": dep_row.target_title},
            )
            add_edge(root_key, dkey, "DEPENDS_ON", "DEPENDS_ON", confidence="VERIFIED")

        # 9. Risks, Confirmed/Potential Bugs, Technical Debt, Blockers, Knowledge Gaps
        def _link_affected_targets(item_key: str, mod_hint: Optional[str], file_hint: Optional[str]) -> None:
            linked = False
            if file_hint:
                nf = file_hint.replace("\\", "/")
                if nf in file_key_by_path:
                    add_edge(item_key, file_key_by_path[nf], "AFFECTS", "AFFECTS", confidence="VERIFIED")
                    linked = True
                if nf in comp_key_by_file:
                    add_edge(item_key, comp_key_by_file[nf], "AFFECTS", "AFFECTS_COMPONENT", confidence="VERIFIED")
                    linked = True
            if not linked and mod_hint:
                mh = mod_hint.lower()
                for ck_raw, ck_node in comp_key_map.items():
                    if ck_raw in mh or mh in (nodes_map[ck_node]["display_name"]).lower():
                        add_edge(item_key, ck_node, "AFFECTS", "AFFECTS", confidence="AI-INFERRED")
                        linked = True
                        break
            if not linked:
                add_edge(item_key, root_key, "AFFECTS", "AFFECTS_PROJECT", confidence="AI-INFERRED")

        for b in bugs_debt:
            cls_val = (b.classification or "").upper()
            if cls_val == BugClassification.RESOLVED.value:
                continue
            if cls_val == BugClassification.CONFIRMED_UNRESOLVED.value:
                b_type = "confirmed_bug"
            elif "DEBT" in cls_val or (b.issue_code or "").startswith("DEBT-"):
                b_type = "technical_debt" if ("todo" in (b.title or "").lower() or "stub" in (b.title or "").lower() or "fixme" in (b.title or "").lower()) else "potential_bug"
            else:
                b_type = "potential_bug"

            conf = "VERIFIED" if (b.confidence_level or "").upper() == "HIGH" else ("NEEDS INVESTIGATION" if cls_val == BugClassification.NEEDS_INVESTIGATION.value else "AI-INFERRED")
            bkey = f"bug_{b.id}"
            add_node(
                node_key=bkey,
                node_type=b_type,
                display_name=f"[{b.issue_code}] {b.title[:70]}",
                description=b.description,
                confidence=conf,
                status=b.classification,
                severity=b.severity,
                source_url=gh_file_url(b.file_path) if b.file_path else None,
                evidence_refs=[b.evidence_snippet] if b.evidence_snippet else [],
                metadata={
                    "issue_code": b.issue_code,
                    "classification": b.classification,
                    "affected_module": b.affected_module,
                    "file_path": b.file_path,
                    "line_number": b.line_number,
                    "why_unresolved": b.why_unresolved,
                    "recommended_next_action": b.recommended_next_action,
                    "employee_id": b.employee_id,
                },
            )
            _link_affected_targets(bkey, b.affected_module, b.file_path)
            if b.employee_id and b.employee_id in emp_key_by_id:
                add_edge(emp_key_by_id[b.employee_id], bkey, "CONTRIBUTED_TO", "Associated Finding", confidence=conf)

        # Inline TODOs / FIXMEs not already captured in BugDebtItem
        existing_bug_titles = {(b.title or "").lower() for b in bugs_debt}
        for idx, td in enumerate(combined_inventory["todos"][:12]):
            td_title = f"{td.get('tag', 'TODO')} in {td.get('file_path')}: {(td.get('text') or '')[:80]}"
            if any(td.get("text", "").lower()[:30] in bt for bt in existing_bug_titles if td.get("text")):
                continue
            tkey = f"todo_{_slug(td.get('file_path', 'f'))}_{td.get('line_number', idx)}"
            fpath = td.get("file_path") or ""
            add_node(
                node_key=tkey,
                node_type="technical_debt",
                display_name=td_title[:100],
                description=f"Code comment marker at {fpath}:{td.get('line_number')}",
                confidence="VERIFIED",
                status="OPEN",
                severity="high" if td.get("tag") == "FIXME" else "medium",
                source_url=f"{gh_file_url(fpath)}#L{td.get('line_number')}" if gh_file_url(fpath) else None,
                evidence_refs=[f"{fpath}:{td.get('line_number')}"],
                metadata=td,
            )
            _link_affected_targets(tkey, None, fpath)

        for r in risks:
            rkey = f"risk_{r.id}"
            add_node(
                node_key=rkey,
                node_type="risk",
                display_name=r.title,
                description=r.description,
                confidence="VERIFIED" if r.source_reference else "AI-INFERRED",
                status=r.status,
                severity=r.severity,
                evidence_refs=[r.source_reference] if r.source_reference else [],
                metadata={
                    "impact": r.impact,
                    "suggested_resolution": r.suggested_resolution,
                    "source_reference": r.source_reference,
                },
            )
            add_edge(rkey, root_key, "AFFECTS", f"RISK ({(r.severity or 'medium').upper()})", confidence="AI-INFERRED")

        for blk in blockers:
            blkey = f"blocker_{blk.id}"
            add_node(
                node_key=blkey,
                node_type="blocker",
                display_name=blk.title,
                description=blk.description,
                confidence="VERIFIED",
                status=blk.status,
                severity="critical" if blk.status == "active" else "low",
                evidence_refs=[blk.external_dependency] if blk.external_dependency else [],
                metadata={
                    "external_dependency": blk.external_dependency,
                    "required_assistance": blk.required_assistance,
                    "employee_id": blk.employee_id,
                },
            )
            add_edge(blkey, root_key, "AFFECTS", "BLOCKS", confidence="VERIFIED")
            if blk.employee_id and blk.employee_id in emp_key_by_id:
                add_edge(emp_key_by_id[blk.employee_id], blkey, "AFFECTS", "Blocked By", confidence="VERIFIED")

        for gap in gaps:
            gkey = f"gap_{gap.id}"
            add_node(
                node_key=gkey,
                node_type="knowledge_gap",
                display_name=gap.title,
                description=gap.description,
                confidence="VERIFIED" if "[VERIFIED" in (gap.description or "") else "AI-INFERRED",
                status="OPEN",
                severity=gap.severity,
                evidence_refs=[gap.affected_component] if gap.affected_component else [],
                metadata={"category": gap.category, "affected_component": gap.affected_component, "employee_id": gap.employee_id},
            )
            _link_affected_targets(gkey, gap.affected_component, None)
            if gap.employee_id and gap.employee_id in emp_key_by_id:
                add_edge(emp_key_by_id[gap.employee_id], gkey, "AFFECTS", "Knowledge Gap", confidence="VERIFIED")

        # 10. Decisions, Documents, Tasks, Commits, PRs, Handovers & Continuation Tasks
        for d in decisions:
            dkey = f"dec_{d.id}"
            is_inferred_dec = "[AI-INFERRED" in (d.description or "") or (d.source_reference or "").startswith("Commit ")
            add_node(
                node_key=dkey,
                node_type="decision",
                display_name=d.title,
                description=d.description,
                confidence="AI-INFERRED" if is_inferred_dec else "VERIFIED",
                status="DOCUMENTED" if not is_inferred_dec else "INFERRED_FROM_HISTORY",
                evidence_refs=[d.source_reference] if d.source_reference else [],
                metadata={"reasoning": d.reasoning, "date_decided": d.date_decided, "source_reference": d.source_reference},
            )
            add_edge(dkey, root_key, "CONTAINS", "DECISION", confidence="AI-INFERRED" if is_inferred_dec else "VERIFIED")

        for doc in documents[:10]:
            dockey = f"doc_{doc.id}"
            add_node(
                node_key=dockey,
                node_type="document",
                display_name=doc.filename,
                description=f"{doc.file_type.upper()} document ({doc.file_size} bytes)",
                confidence="VERIFIED",
                status=doc.processing_status,
                parent_key=root_key,
                metadata={"file_type": doc.file_type, "storage_path": doc.storage_path},
            )
            add_edge(dockey, root_key, "BELONGS_TO", "Documents", confidence="VERIFIED")

        for t in tasks[:15]:
            is_gh_issue = (t.source_reference or "").startswith("GitHub Issue #")
            tkey = f"task_{t.id}"
            add_node(
                node_key=tkey,
                node_type="issue" if is_gh_issue else "task",
                display_name=t.title,
                description=t.description or "",
                confidence="VERIFIED" if t.source_reference else "AI-INFERRED",
                status=t.status,
                severity=t.priority,
                parent_key=root_key,
                evidence_refs=[t.source_reference] if t.source_reference else [],
                metadata={"owner": t.owner, "priority": t.priority, "is_recommendation": bool(t.is_recommendation)},
            )
            matched_ekey = None
            for eid, ename in emp_name_by_id.items():
                if t.owner and ename.lower().split()[0] in t.owner.lower():
                    matched_ekey = emp_key_by_id.get(eid)
                    break
            if matched_ekey:
                add_edge(matched_ekey, tkey, "CONTRIBUTED_TO", "Assigned", confidence="VERIFIED")
            else:
                add_edge(root_key, tkey, "CONTAINS", "Task", confidence="VERIFIED")

        for c in commits[:15]:
            ckey = f"commit_{c.commit_hash[:12]}"
            add_node(
                node_key=ckey,
                node_type="commit",
                display_name=f"{c.commit_hash[:7]}: {(c.message or '').splitlines()[0][:55]}",
                description=c.message,
                confidence="VERIFIED",
                status="MERGED" if c.is_merged else "OPEN",
                source_url=c.source_url,
                evidence_refs=[f"Commit {c.commit_hash[:12]}", *(c.changed_files or [])[:4]],
                metadata={
                    "commit_hash": c.commit_hash,
                    "timestamp": c.timestamp,
                    "branch": c.branch,
                    "changed_files": c.changed_files or [],
                    "employee_id": c.employee_id,
                },
            )
            if c.employee_id in emp_key_by_id:
                add_edge(emp_key_by_id[c.employee_id], ckey, "AUTHORED", "AUTHORED", confidence="VERIFIED")
            for cf in (c.changed_files or [])[:5]:
                fkey = file_key_by_path.get(cf.replace("\\", "/"))
                if fkey:
                    add_edge(ckey, fkey, "MODIFIES", "MODIFIES", confidence="VERIFIED")

        for pr in prs[:12]:
            pkey = f"pr_{pr.pr_number}"
            add_node(
                node_key=pkey,
                node_type="pull_request",
                display_name=f"PR #{pr.pr_number}: {pr.title[:50]}",
                description=pr.description or pr.review_notes or "",
                confidence="VERIFIED",
                status="MERGED" if pr.is_merged else "OPEN",
                source_url=pr.source_url,
                evidence_refs=[f"PR #{pr.pr_number}"],
                metadata={"pr_number": pr.pr_number, "timestamp": pr.timestamp, "source_branch": pr.source_branch, "target_branch": pr.target_branch},
            )
            if pr.employee_id in emp_key_by_id:
                add_edge(emp_key_by_id[pr.employee_id], pkey, "AUTHORED", "OPENED_PR", confidence="VERIFIED")

        # Directional Handover Graph (Departing -> Handover -> Successor -> Continuation Tasks)
        for ho in handovers:
            hkey = f"handover_{ho.id}"
            dep_name = emp_name_by_id.get(ho.departing_employee_id, f"Employee #{ho.departing_employee_id}")
            succ_name = emp_name_by_id.get(ho.successor_employee_id, "Pending Successor") if ho.successor_employee_id else "Unassigned"
            add_node(
                node_key=hkey,
                node_type="handover",
                display_name=f"Handover: {dep_name} -> {succ_name}",
                description=ho.initiation_notes or f"Directional continuity transfer ({ho.status})",
                confidence="VERIFIED",
                status=ho.status,
                parent_key=root_key,
                metadata={
                    "handover_id": ho.id,
                    "departing_employee_id": ho.departing_employee_id,
                    "successor_employee_id": ho.successor_employee_id,
                    "departing_employee_name": dep_name,
                    "successor_employee_name": succ_name,
                },
            )
            dep_key = emp_key_by_id.get(ho.departing_employee_id)
            succ_key = emp_key_by_id.get(ho.successor_employee_id) if ho.successor_employee_id else None
            if dep_key:
                add_edge(dep_key, hkey, "TRANSFERS", f"TRANSFERS ({ho.status})", confidence="VERIFIED")
            if succ_key:
                add_edge(hkey, succ_key, "RECEIVES", "RECEIVES_KNOWLEDGE", confidence="VERIFIED")

        for act in actions[:15]:
            akey = f"ctask_{act.id}"
            add_node(
                node_key=akey,
                node_type="continuation_task",
                display_name=f"[{act.phase}] {act.title[:65]}",
                description=act.description or "",
                confidence="VERIFIED" if act.evidence_snippet else "AI-INFERRED",
                status="completed" if act.is_completed else "pending",
                severity=act.priority,
                evidence_refs=[act.evidence_snippet] if act.evidence_snippet else [],
                metadata={
                    "phase": act.phase,
                    "departing_employee_id": act.departing_employee_id,
                    "successor_id": act.successor_id,
                    "relevant_files": act.relevant_files or [],
                },
            )
            if act.successor_id and act.successor_id in emp_key_by_id:
                add_edge(emp_key_by_id[act.successor_id], akey, "RECEIVES", f"{act.phase} Task", confidence="VERIFIED")
            elif act.departing_employee_id and act.departing_employee_id in emp_key_by_id:
                add_edge(emp_key_by_id[act.departing_employee_id], akey, "TRANSFERS", f"Handover ({act.phase})", confidence="VERIFIED")

        # 11. Persist idempotently into PostgreSQL / SQLite
        existing_nodes = {
            n.node_key: n
            for n in db.query(KnowledgeGraphNode).filter(KnowledgeGraphNode.project_id == project.id).all()
        }
        for nkey, payload in nodes_map.items():
            row = existing_nodes.get(nkey)
            if row:
                row.node_type = payload["node_type"]
                row.display_name = payload["display_name"]
                row.description = payload["description"]
                row.confidence = payload["confidence"]
                row.status = payload["status"]
                row.severity = payload["severity"]
                row.parent_key = payload["parent_key"]
                row.source_url = payload["source_url"]
                row.evidence_refs = payload["evidence_refs"]
                row.metadata_json = payload["metadata"]
            else:
                db.add(KnowledgeGraphNode(
                    project_id=project.id,
                    node_key=nkey,
                    node_type=payload["node_type"],
                    display_name=payload["display_name"],
                    description=payload["description"],
                    confidence=payload["confidence"],
                    status=payload["status"],
                    severity=payload["severity"],
                    parent_key=payload["parent_key"],
                    source_url=payload["source_url"],
                    evidence_refs=payload["evidence_refs"],
                    metadata_json=payload["metadata"],
                ))
        for stale_key, stale_row in existing_nodes.items():
            if stale_key not in nodes_map:
                db.delete(stale_row)

        existing_edges = {
            e.edge_key: e
            for e in db.query(KnowledgeGraphEdge).filter(KnowledgeGraphEdge.project_id == project.id).all()
        }
        valid_node_keys = set(nodes_map.keys())
        valid_edges_map = {
            k: v for k, v in edges_map.items()
            if v["source_key"] in valid_node_keys and v["target_key"] in valid_node_keys
        }
        for ekey, payload in valid_edges_map.items():
            erow = existing_edges.get(ekey)
            if erow:
                erow.source_key = payload["source_key"]
                erow.target_key = payload["target_key"]
                erow.relationship_type = payload["relationship_type"]
                erow.label = payload["label"]
                erow.confidence = payload["confidence"]
                erow.evidence = payload["evidence"]
                erow.metadata_json = payload["metadata"]
            else:
                db.add(KnowledgeGraphEdge(
                    project_id=project.id,
                    edge_key=ekey,
                    source_key=payload["source_key"],
                    target_key=payload["target_key"],
                    relationship_type=payload["relationship_type"],
                    label=payload["label"],
                    confidence=payload["confidence"],
                    evidence=payload["evidence"],
                    metadata_json=payload["metadata"],
                ))
        for stale_ekey, stale_erow in existing_edges.items():
            if stale_ekey not in valid_edges_map:
                db.delete(stale_erow)

        db.flush()
        return {
            "nodes_count": len(nodes_map),
            "edges_count": len(valid_edges_map),
            "has_database": has_real_db,
        }

    def get_graph_view(
        self,
        project_id: int,
        db: Session,
        view: str = "overview",
        contributor_id: Optional[int] = None,
        node_type: Optional[str] = None,
        severity: Optional[str] = None,
        confidence: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Returns a structured, view-filtered graph projection with grounded coverage metrics."""
        view_norm = (view or "overview").strip().lower()
        if view_norm not in GRAPH_VIEWS:
            view_norm = "overview"

        # Rebuild idempotently if graph tables have no rows yet for this project
        existing_count = db.query(KnowledgeGraphNode).filter(KnowledgeGraphNode.project_id == project_id).count()
        if existing_count == 0:
            self.rebuild_project_graph(project_id, db)
            db.commit()

        all_nodes = db.query(KnowledgeGraphNode).filter(KnowledgeGraphNode.project_id == project_id).all()
        all_edges = db.query(KnowledgeGraphEdge).filter(KnowledgeGraphEdge.project_id == project_id).all()
        employees = db.query(EmployeeProfile).filter(EmployeeProfile.project_id == project_id).all()

        nodes_by_key = {n.node_key: n for n in all_nodes}

        # Filter nodes per requested view
        selected_keys: Set[str] = set()
        if view_norm == "overview":
            overview_types = {
                "project", "repository", "component", "contributor", "successor",
                "database", "ml_model", "deployment", "decision", "risk",
                "confirmed_bug", "blocker", "task", "issue", "handover",
            }
            api_cap = 0
            for n in all_nodes:
                if n.node_type in overview_types:
                    selected_keys.add(n.node_key)
                elif n.node_type == "api_endpoint" and api_cap < 6:
                    selected_keys.add(n.node_key)
                    api_cap += 1
        elif view_norm == "architecture":
            arch_types = {
                "project", "repository", "component", "source_file",
                "database", "database_table", "ml_model", "dataset",
                "deployment", "dependency",
            }
            for n in all_nodes:
                if n.node_type in arch_types:
                    selected_keys.add(n.node_key)
        elif view_norm == "contributors":
            contrib_types = {
                "contributor", "successor", "component", "source_file",
                "api_endpoint", "pull_request", "technical_debt", "knowledge_gap",
            }
            for n in all_nodes:
                if n.node_type in contrib_types:
                    selected_keys.add(n.node_key)
        elif view_norm == "apis":
            for n in all_nodes:
                if n.node_type in ("api_endpoint", "function", "database_table"):
                    selected_keys.add(n.node_key)
                elif n.node_type in ("component", "source_file", "contributor"):
                    # Include only connected context around APIs
                    for e in all_edges:
                        if (e.source_key == n.node_key or e.target_key == n.node_key):
                            other = nodes_by_key.get(e.target_key if e.source_key == n.node_key else e.source_key)
                            if other and other.node_type in ("api_endpoint", "function"):
                                selected_keys.add(n.node_key)
                                break
        elif view_norm == "database":
            for n in all_nodes:
                if n.node_type in ("database", "database_table"):
                    selected_keys.add(n.node_key)
                elif n.node_type in ("api_endpoint", "source_file", "component"):
                    for e in all_edges:
                        if e.relationship_type in ("READS", "WRITES", "CONTAINS", "MANAGES") and (
                            e.source_key == n.node_key or e.target_key == n.node_key
                        ):
                            other = nodes_by_key.get(e.target_key if e.source_key == n.node_key else e.source_key)
                            if other and other.node_type in ("database", "database_table"):
                                selected_keys.add(n.node_key)
                                break
        elif view_norm == "risks":
            risk_types = {"confirmed_bug", "potential_bug", "technical_debt", "blocker", "knowledge_gap", "risk", "issue"}
            for n in all_nodes:
                if n.node_type in risk_types:
                    selected_keys.add(n.node_key)
            for e in all_edges:
                if e.source_key in selected_keys or e.target_key in selected_keys:
                    selected_keys.add(e.source_key)
                    selected_keys.add(e.target_key)
        elif view_norm == "handover":
            ho_types = {"handover", "successor", "continuation_task", "knowledge_gap", "blocker", "confirmed_bug"}
            for n in all_nodes:
                if n.node_type in ho_types:
                    selected_keys.add(n.node_key)
            # Expand to departing contributors + their components/APIs
            departing_keys = {
                e.source_key for e in all_edges
                if e.relationship_type == "TRANSFERS" and e.target_key in selected_keys
            }
            selected_keys.update(departing_keys)
            for e in all_edges:
                if e.source_key in departing_keys:
                    other = nodes_by_key.get(e.target_key)
                    if other and other.node_type in ("component", "api_endpoint", "source_file"):
                        selected_keys.add(other.node_key)
        elif view_norm == "timeline":
            tl_types = {"project", "decision", "commit", "pull_request", "issue", "handover"}
            for n in all_nodes:
                if n.node_type in tl_types:
                    selected_keys.add(n.node_key)
        else:  # all
            selected_keys = set(nodes_by_key.keys())

        # Focus contributor filter if supplied
        if contributor_id is not None:
            target_ckey = f"emp_{contributor_id}"
            if target_ckey in nodes_by_key:
                focused: Set[str] = {target_ckey}
                for e in all_edges:
                    if e.source_key == target_ckey:
                        focused.add(e.target_key)
                    elif e.target_key == target_ckey:
                        focused.add(e.source_key)
                selected_keys = selected_keys & focused if view_norm != "all" else focused

        # Apply optional property filters
        if node_type or severity or confidence or search:
            q = (search or "").strip().lower()
            matched: Set[str] = set()
            for nk in selected_keys:
                n = nodes_by_key[nk]
                if node_type and n.node_type != node_type:
                    continue
                if severity and (n.severity or "").lower() != severity.lower():
                    continue
                if confidence and (n.confidence or "").lower() != confidence.lower():
                    continue
                if q:
                    hay = f"{n.display_name} {n.description or ''} {n.node_type} {' '.join(n.evidence_refs or [])}".lower()
                    if q not in hay:
                        continue
                matched.add(nk)
            selected_keys = matched

        # Project fallback coordinates (clean tiered layout; frontend applies Dagre as well)
        tier_order = {
            "project": 0, "repository": 0, "branch": 1, "deployment": 1,
            "component": 1, "handover": 1,
            "contributor": 2, "successor": 2, "decision": 2,
            "source_file": 3, "database": 3, "ml_model": 3, "dependency": 3,
            "api_endpoint": 4, "database_table": 4, "function": 4, "dataset": 4,
            "confirmed_bug": 5, "potential_bug": 5, "technical_debt": 5,
            "blocker": 5, "knowledge_gap": 5, "risk": 5,
            "task": 5, "issue": 5, "continuation_task": 5,
            "commit": 6, "pull_request": 6, "document": 6,
        }
        tier_buckets: Dict[int, List[KnowledgeGraphNode]] = {}
        for nk in sorted(selected_keys):
            n = nodes_by_key[nk]
            tier_buckets.setdefault(tier_order.get(n.node_type, 3), []).append(n)

        positions: Dict[str, Dict[str, float]] = {}
        for tier, items in tier_buckets.items():
            for idx, item in enumerate(items):
                positions[item.node_key] = {
                    "x": float(120 + (idx % 5) * 260),
                    "y": float(80 + tier * 170 + (idx // 5) * 95),
                }

        serialized_nodes: List[Dict[str, Any]] = []
        for nk in sorted(selected_keys):
            n = nodes_by_key[nk]
            serialized_nodes.append({
                "id": n.node_key,
                "type": n.node_type,
                "parent_id": n.parent_key if (n.parent_key and n.parent_key in selected_keys) else None,
                "position": positions.get(n.node_key, {"x": 200.0, "y": 200.0}),
                "data": {
                    "label": n.display_name,
                    "type": n.node_type,
                    "status": n.status,
                    "severity": n.severity,
                    "details": n.description,
                    "evidence": (n.evidence_refs or [None])[0],
                    "confidence": n.confidence,
                    "evidence_refs": n.evidence_refs or [],
                    "source_url": n.source_url,
                    "parent_key": n.parent_key,
                    "group_key": (n.metadata_json or {}).get("component_key"),
                    "collapsible": n.node_type == "component",
                    "metadata": n.metadata_json or {},
                },
            })

        # Filter edges cleanly and deduplicate between same pair + type
        serialized_edges: List[Dict[str, Any]] = []
        for e in all_edges:
            if e.source_key in selected_keys and e.target_key in selected_keys:
                is_risk = e.relationship_type in ("AFFECTS",)
                is_dep = e.relationship_type in ("DEPENDS_ON", "IMPORTS", "CALLS", "READS", "WRITES", "TRANSFERS", "RECEIVES")
                stroke = "#f43f5e" if is_risk else ("#14b8a6" if e.relationship_type in ("TRANSFERS", "RECEIVES") else ("#06b6d4" if is_dep else "#64748b"))
                serialized_edges.append({
                    "id": e.edge_key,
                    "source": e.source_key,
                    "target": e.target_key,
                    "label": e.label or e.relationship_type,
                    "relationship_type": e.relationship_type,
                    "confidence": e.confidence,
                    "evidence": e.evidence,
                    "animated": e.relationship_type in ("TRANSFERS", "RECEIVES", "DEPENDS_ON"),
                    "style": {
                        "stroke": stroke,
                        "strokeWidth": 2 if is_dep or is_risk else 1.4,
                        **({"strokeDasharray": "5 4"} if e.confidence == "AI-INFERRED" or is_risk else {}),
                    },
                    "metadata": e.metadata_json or {},
                })

        # Compute truth-grounded summary & coverage
        sources = db.query(SourceConnection).filter(SourceConnection.project_id == project_id).all()
        commits_count = sum(1 for n in all_nodes if n.node_type == "commit")
        apis_count = sum(1 for n in all_nodes if n.node_type == "api_endpoint")
        tables_count = sum(1 for n in all_nodes if n.node_type == "database_table")
        components_count = sum(1 for n in all_nodes if n.node_type == "component")
        contributors_count = sum(1 for n in all_nodes if n.node_type == "contributor")
        risks_count = sum(1 for n in all_nodes if n.node_type in ("confirmed_bug", "potential_bug", "technical_debt", "blocker", "knowledge_gap", "risk"))

        coverage_notes: List[str] = []
        total_files_discovered = 0
        total_files_analyzed = 0
        total_commits_synced = 0
        for sc in sources:
            m = sc.metadata_json or {}
            total_files_discovered += int(m.get("files_discovered") or 0)
            total_files_analyzed += int(m.get("code_files_analyzed") or 0)
            total_commits_synced += int(m.get("commits_synced") or 0)
            if m.get("sync_warning"):
                coverage_notes.append(m["sync_warning"])
            if m.get("last_error") and sc.sync_status in ("failed", "rate_limited", "auth_failed"):
                coverage_notes.append(f"Sync notice ({sc.sync_status}): {m['last_error']}")

        return {
            "nodes": serialized_nodes,
            "edges": serialized_edges,
            "view": view_norm,
            "available_views": GRAPH_VIEWS,
            "summary": {
                "total_nodes": len(all_nodes),
                "visible_nodes": len(serialized_nodes),
                "visible_edges": len(serialized_edges),
                "components": components_count,
                "contributors": contributors_count,
                "api_endpoints": apis_count,
                "database_tables": tables_count,
                "has_database": tables_count > 0,
                "risks_and_debt": risks_count,
                "commits_represented": commits_count,
            },
            "coverage": {
                "sources_connected": len(sources),
                "files_discovered": total_files_discovered,
                "files_analyzed": total_files_analyzed,
                "commits_synced": total_commits_synced,
                "limitations": coverage_notes,
                "database_notice": None if tables_count > 0 else "No database schema or migration tables detected in inspected repository files.",
            },
            "filters": {
                "contributors": [
                    {"id": e.id, "name": e.name, "role_title": e.role_title}
                    for e in employees
                ],
                "node_types": sorted({n.node_type for n in all_nodes}),
            },
        }

    def get_node_inspection_details(self, project_id: int, node_key: str, db: Session) -> Dict[str, Any]:
        """Returns rich contextual inspection details and immediate neighborhood for a clicked node."""
        node = db.query(KnowledgeGraphNode).filter(
            KnowledgeGraphNode.project_id == project_id,
            KnowledgeGraphNode.node_key == node_key,
        ).first()
        if not node:
            raise ValueError(f"Graph node '{node_key}' not found in project {project_id}")

        incoming_edges = db.query(KnowledgeGraphEdge).filter(
            KnowledgeGraphEdge.project_id == project_id,
            KnowledgeGraphEdge.target_key == node_key,
        ).all()
        outgoing_edges = db.query(KnowledgeGraphEdge).filter(
            KnowledgeGraphEdge.project_id == project_id,
            KnowledgeGraphEdge.source_key == node_key,
        ).all()

        neighbor_keys = {e.source_key for e in incoming_edges} | {e.target_key for e in outgoing_edges}
        neighbors = {}
        if neighbor_keys:
            for nb in db.query(KnowledgeGraphNode).filter(
                KnowledgeGraphNode.project_id == project_id,
                KnowledgeGraphNode.node_key.in_(list(neighbor_keys)),
            ).all():
                neighbors[nb.node_key] = {
                    "id": nb.node_key,
                    "type": nb.node_type,
                    "label": nb.display_name,
                    "confidence": nb.confidence,
                    "status": nb.status,
                    "severity": nb.severity,
                    "source_url": nb.source_url,
                }

        return {
            "id": node.node_key,
            "type": node.node_type,
            "label": node.display_name,
            "description": node.description,
            "confidence": node.confidence,
            "status": node.status,
            "severity": node.severity,
            "source_url": node.source_url,
            "evidence_refs": node.evidence_refs or [],
            "metadata": node.metadata_json or {},
            "incoming": [
                {
                    "edge_id": e.edge_key,
                    "relationship": e.relationship_type,
                    "label": e.label,
                    "confidence": e.confidence,
                    "evidence": e.evidence,
                    "node": neighbors.get(e.source_key),
                }
                for e in incoming_edges
                if e.source_key in neighbors
            ],
            "outgoing": [
                {
                    "edge_id": e.edge_key,
                    "relationship": e.relationship_type,
                    "label": e.label,
                    "confidence": e.confidence,
                    "evidence": e.evidence,
                    "node": neighbors.get(e.target_key),
                }
                for e in outgoing_edges
                if e.target_key in neighbors
            ],
        }


graph_builder = KnowledgeGraphBuilder()
