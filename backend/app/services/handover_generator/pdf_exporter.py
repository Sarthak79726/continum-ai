import io
import os
from html import escape as _xml_escape
from typing import Dict, Any

BRAND_LOGO_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "assets", "continuum-logo-light.png")
)

def generate_handover_pdf(report_data: Dict[str, Any]) -> io.BytesIO:
    """
    Generates a professional enterprise PDF handover document using ReportLab.
    """
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable, Image as RLImage
    )
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_LEFT

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=45,
        leftMargin=45,
        topMargin=45,
        bottomMargin=52
    )

    styles = getSampleStyleSheet()

    # Official Brand Colors
    NAVY = colors.HexColor("#102A3A")
    TEAL = colors.HexColor("#009E98")
    GREY_TEXT = colors.HexColor("#64748B")
    LIGHT_BG = colors.HexColor("#f8fafc")
    BORDER_COLOR = colors.HexColor("#e2e8f0")

    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=22,
        leading=26,
        textColor=NAVY,
        alignment=TA_LEFT
    )

    subtitle_style = ParagraphStyle(
        'DocSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=11,
        leading=15,
        textColor=TEAL,
        alignment=TA_LEFT
    )

    h1_style = ParagraphStyle(
        'Heading1Custom',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=14,
        leading=18,
        textColor=NAVY,
        spaceBefore=14,
        spaceAfter=6
    )

    body_style = ParagraphStyle(
        'BodyCustom',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9.5,
        leading=13,
        textColor=NAVY
    )

    meta_style = ParagraphStyle(
        'MetaCustom',
        parent=styles['Normal'],
        fontName='Helvetica-Oblique',
        fontSize=8.5,
        leading=11,
        textColor=GREY_TEXT
    )

    story = []

    meta = report_data.get("metadata", {})
    proj_name = _xml_escape(str(meta.get("project_name", "Continuum Project")))
    report_title = _xml_escape(str(meta.get("report_title", f"Knowledge Handover — {proj_name}")))
    created_at = _xml_escape(str(meta.get("generated_at", "Date not specified")))
    view_mode = _xml_escape(str(meta.get("view_mode", "Incoming Member View")).replace("_", " ").title())

    # --- HEADER ---
    if os.path.exists(BRAND_LOGO_PATH):
        try:
            logo_img = RLImage(BRAND_LOGO_PATH, width=178, height=42, mask="auto")
            logo_img.hAlign = "LEFT"
            story.append(logo_img)
            story.append(Spacer(1, 8))
        except Exception:
            story.append(Paragraph("CONTINUUM AI  |  People Change. Knowledge Continues.", subtitle_style))
            story.append(Spacer(1, 4))
    else:
        story.append(Paragraph("CONTINUUM AI  |  People Change. Knowledge Continues.", subtitle_style))
        story.append(Spacer(1, 4))

    story.append(Paragraph(report_title, title_style))
    story.append(Spacer(1, 5))
    status_label = _xml_escape(str(meta.get("status", "pending_review")).upper())
    dep_name = _xml_escape(str(meta.get("departing_employee_name") or "Project-Wide"))
    succ_name = _xml_escape(str(meta.get("successor_employee_name") or "Unassigned"))
    ev_items = report_data.get("13_supporting_evidence", {}).get("items", []) or []
    ev_verified = sum(1 for item in ev_items if str(item.get("status", "")).upper() == "VERIFIED")
    ev_summary = f"{ev_verified}/{len(ev_items)} Verified" if ev_items else "No Claims Extracted"
    story.append(
        Paragraph(
            f"Project: {proj_name} | Report Type: {view_mode} | Generated: {created_at}",
            meta_style,
        )
    )
    story.append(
        Paragraph(
            f"Departing: {dep_name} -> Successor: {succ_name} | Report Status: {status_label} | Evidence Grounding: {ev_summary}",
            meta_style,
        )
    )
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=1.5, color=TEAL, spaceBefore=4, spaceAfter=14))

    # --- 1. OVERVIEW & OBJECTIVES ---
    overview = report_data.get("1_project_overview", {})
    story.append(Paragraph(_xml_escape(str(overview.get("title", "1. Project Overview"))), h1_style))
    story.append(Paragraph(f"<b>Core Purpose:</b> {_xml_escape(str(overview.get('purpose', 'N/A')))}", body_style))
    story.append(Spacer(1, 4))
    story.append(Paragraph(f"<b>Current Stage:</b> {_xml_escape(str(overview.get('stage', 'N/A')))}", body_style))
    story.append(Spacer(1, 8))

    objectives = report_data.get("2_project_objectives", {}).get("objectives", [])
    if objectives:
        story.append(Paragraph("<b>Primary Objectives:</b>", body_style))
        for obj in objectives:
            story.append(Paragraph(f"• {_xml_escape(str(obj))}", body_style))
        story.append(Spacer(1, 8))

    # --- 3. TEAM & OWNERSHIP ---
    roles = report_data.get("3_team_responsibilities", {}).get("roles", [])
    if roles:
        story.append(Paragraph("3. Team & Ownership Map", h1_style))
        role_rows = [["Role", "Contributor / Member", "Observed Responsibilities"]]
        for role in roles:
            role_rows.append([
                _xml_escape(str(role.get("role", ""))[:40]),
                _xml_escape(str(role.get("name", ""))[:35]),
                _xml_escape(str(role.get("responsibility", ""))[:120]),
            ])
        t_roles = Table(role_rows, colWidths=[130, 120, 270])
        t_roles.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_roles)
        story.append(Spacer(1, 10))

    # --- 2. RECOMMENDED NEXT ACTIONS (BLUEPRINT) ---
    actions = report_data.get("12_recommended_next_actions", {}).get("items", [])
    if actions:
        story.append(Paragraph("Continuity Blueprint — Priority Continuation Steps", h1_style))
        action_data = [["#", "Actionable Continuation Task"]]
        for i, a in enumerate(actions, 1):
            action_data.append([str(i), _xml_escape(str(a)[:160])])
        t_actions = Table(action_data, colWidths=[25, 495])
        t_actions.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8.5),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_actions)
        story.append(Spacer(1, 12))

    # --- 3. COMPLETED, ONGOING & PENDING TASKS ---
    completed = report_data.get("4_completed_work", {}).get("items", [])
    ongoing = report_data.get("5_ongoing_work", {}).get("items", [])
    pending = report_data.get("6_pending_tasks", {}).get("items", [])

    if completed or ongoing or pending:
        story.append(Paragraph("Task Status, Ongoing Work & Continuity Backlog", h1_style))
        task_rows = [["Task / Commit", "Status", "Owner", "Evidence / Priority"]]
        for item in completed[:20]:
            task_rows.append([
                _xml_escape(str(item.get("title", ""))[:65]),
                "Completed",
                _xml_escape(str(item.get("owner", "Unknown"))[:25]),
                _xml_escape(str(item.get("source", "Verified") or "Verified")[:45]),
            ])
        for item in ongoing[:15]:
            task_rows.append([
                _xml_escape(str(item.get("title", ""))[:65]),
                "In Progress",
                _xml_escape(str(item.get("owner", "Unknown"))[:25]),
                _xml_escape(str(item.get("priority", "Medium")).title()),
            ])
        for item in pending[:20]:
            task_rows.append([
                _xml_escape(str(item.get("title", ""))[:65]),
                "Pending",
                _xml_escape(str(item.get("owner", "Unknown"))[:25]),
                _xml_escape(str(item.get("priority", "High")).title()),
            ])

        t_tasks = Table(task_rows, colWidths=[190, 70, 95, 165])
        t_tasks.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), NAVY),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_tasks)
        story.append(Spacer(1, 12))

    # --- 7. ARCHITECTURAL & DESIGN DECISIONS ---
    decisions = report_data.get("7_important_decisions", {}).get("items", [])
    if decisions:
        story.append(Paragraph("7. Architectural & Design Decisions", h1_style))
        dec_rows = [["Decision", "Reasoning & Source"]]
        for d in decisions:
            dec_rows.append([
                _xml_escape(str(d.get("title", ""))[:55]),
                _xml_escape(f"{d.get('description', '')} ({d.get('source', 'Documented')})")[:140],
            ])
        t_dec = Table(dec_rows, colWidths=[170, 350])
        t_dec.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_dec)
        story.append(Spacer(1, 12))

    # --- 4. RISKS, BUGS & BLOCKERS ---
    risks = report_data.get("9_risks_and_blockers", {}).get("items", [])
    bugs = report_data.get("9_risks_and_blockers", {}).get("unresolved_bugs", [])
    blockers = report_data.get("9_risks_and_blockers", {}).get("active_blockers", [])
    if bugs:
        story.append(Paragraph("Unresolved Bugs & Technical Debt", h1_style))
        bug_rows = [["Code", "Title", "Classification", "Severity", "Recommended Next Action"]]
        for b in bugs:
            bug_rows.append([
                _xml_escape(str(b.get("code", ""))[:20]),
                _xml_escape(str(b.get("title", ""))[:35]),
                _xml_escape(str(b.get("classification", ""))[:24]),
                _xml_escape(str(b.get("severity", "")).upper()[:12]),
                _xml_escape(str(b.get("action", ""))[:55]),
            ])
        t_bugs = Table(bug_rows, colWidths=[55, 140, 105, 55, 165])
        t_bugs.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#fee2e2")),
            ('TEXTCOLOR', (0,0), (-1,0), colors.HexColor("#991b1b")),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 7.5),
            ('BOTTOMPADDING', (0,0), (-1,-1), 3),
            ('TOPPADDING', (0,0), (-1,-1), 3),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_bugs)
        story.append(Spacer(1, 10))

    if blockers:
        story.append(Paragraph("Active Operational Blockers", h1_style))
        blk_rows = [["Blocker", "External Dependency", "Required Assistance"]]
        for blk in blockers:
            blk_rows.append([
                _xml_escape(str(blk.get("title", ""))[:50]),
                _xml_escape(str(blk.get("dependency", "N/A"))[:45]),
                _xml_escape(str(blk.get("assistance", "N/A"))[:65]),
            ])
        t_blk = Table(blk_rows, colWidths=[170, 150, 200])
        t_blk.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#fef3c7")),
            ('TEXTCOLOR', (0,0), (-1,0), colors.HexColor("#92400e")),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_blk)
        story.append(Spacer(1, 10))

    if risks:
        story.append(Paragraph("Identified Technical & Operational Risks", h1_style))
        risk_rows = [["Risk", "Severity", "Impact & Suggested Resolution"]]
        for r in risks:
            desc = f"{r.get('description', '')} | Resolution: {r.get('resolution', 'N/A')}"
            risk_rows.append([_xml_escape(str(r.get("title", ""))[:55]), _xml_escape(str(r.get("severity", "Medium")).upper()), _xml_escape(desc[:180])])
        t_risks = Table(risk_rows, colWidths=[150, 70, 300])
        t_risks.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('BOTTOMPADDING', (0,0), (-1,-1), 4),
            ('TOPPADDING', (0,0), (-1,-1), 4),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_risks)
        story.append(Spacer(1, 12))

    # --- 4B. ARCHITECTURE, APIS, DB & DEPENDENCIES ---
    arch_sec = report_data.get("8_technical_architecture", {})
    if arch_sec.get("stack_summary"):
        story.append(Paragraph("8. Technical Architecture & Stack Summary", h1_style))
        story.append(Paragraph(_xml_escape(str(arch_sec.get("stack_summary"))), body_style))
        if arch_sec.get("components"):
            story.append(Paragraph("<b>Components:</b> " + _xml_escape(", ".join(str(c) for c in arch_sec.get("components") or [])), body_style))
        story.append(Spacer(1, 6))

    api_inv = arch_sec.get("api_inventory", [])
    if api_inv:
        story.append(Paragraph("API Handover Inventory (Backend Endpoints)", h1_style))
        api_rows = [["Method & Path", "Status", "Module", "Coverage"]]
        for a in api_inv[:40]:
            api_rows.append([_xml_escape(str(a.get("endpoint", ""))[:55]), _xml_escape(str(a.get("status", ""))[:22]), _xml_escape(str(a.get("module", ""))[:28]), _xml_escape(str(a.get("coverage", ""))[:22])])
        t_api = Table(api_rows, colWidths=[210, 100, 110, 100])
        t_api.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('BOTTOMPADDING', (0,0), (-1,-1), 3),
            ('TOPPADDING', (0,0), (-1,-1), 3),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_api)
        story.append(Spacer(1, 10))

    db_models = arch_sec.get("database_models", [])
    if db_models:
        story.append(Paragraph("Database Models & Schema Registry", h1_style))
        db_rows = [["Model", "Table Name", "Pending Migration"]]
        for m in db_models:
            db_rows.append([_xml_escape(str(m.get("model", ""))), _xml_escape(str(m.get("table", ""))), "Yes" if m.get("is_pending") else "No"])
        t_db = Table(db_rows, colWidths=[180, 220, 120])
        t_db.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_db)
        story.append(Spacer(1, 10))

    deps = report_data.get("10_dependencies", {}).get("items", [])
    if deps:
        story.append(Paragraph("10. Task & System Dependencies", h1_style))
        dep_rows = [["Source", "Depends On", "Explanation"]]
        for d in deps:
            dep_rows.append([_xml_escape(str(d.get("source", ""))[:40]), _xml_escape(str(d.get("target", ""))[:40]), _xml_escape(str(d.get("explanation", ""))[:100])])
        t_dep = Table(dep_rows, colWidths=[135, 135, 250])
        t_dep.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_dep)
        story.append(Spacer(1, 10))

    # --- 11. KNOWLEDGE GAPS & UNRESOLVED QUESTIONS ---
    gaps = report_data.get("11_unresolved_questions", {}).get("knowledge_gaps", [])
    if gaps:
        story.append(Paragraph("11. Knowledge Gaps & Tacit Risks", h1_style))
        gap_rows = [["Gap Title", "Category", "Severity"]]
        for g in gaps:
            gap_rows.append([_xml_escape(str(g.get("title", ""))[:85]), _xml_escape(str(g.get("category", ""))[:30]), _xml_escape(str(g.get("severity", "")).upper())])
        t_gaps = Table(gap_rows, colWidths=[300, 140, 80])
        t_gaps.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_gaps)
        story.append(Spacer(1, 10))

    # --- 5. EVIDENCE PASSPORT & DOCUMENTS ---
    evidence_list = report_data.get("13_supporting_evidence", {}).get("items", [])
    if evidence_list:
        story.append(Paragraph("13. Evidence Passport (Claim Traceability)", h1_style))
        ev_rows = [["Claim", "Source Document", "Verification Status", "Direct Citation Snippet"]]
        for ev in evidence_list:
            snippet = str(ev.get("snippet", ""))
            if len(snippet) > 95:
                snippet = snippet[:92] + "..."
            ev_rows.append([
                _xml_escape(str(ev.get("claim", ""))[:65]),
                _xml_escape(f"{ev.get('document', '')} (P.{ev.get('page', 1)})"),
                _xml_escape(str(ev.get("status", ""))),
                _xml_escape(snippet),
            ])
        t_ev = Table(ev_rows, colWidths=[130, 110, 80, 200])
        t_ev.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 7.5),
            ('BOTTOMPADDING', (0,0), (-1,-1), 3),
            ('TOPPADDING', (0,0), (-1,-1), 3),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_ev)
        story.append(Spacer(1, 12))

    # --- 14. DOCUMENTS & 15. ENVIRONMENT ---
    docs_sec = report_data.get("14_source_documents", {}).get("documents", [])
    if docs_sec:
        story.append(Paragraph("14. Source Document Registry", h1_style))
        doc_rows = [["Filename", "Type", "Status", "Chunks"]]
        for ds in docs_sec:
            doc_rows.append([_xml_escape(str(ds.get("filename", ""))[:65]), _xml_escape(str(ds.get("type", ""))), _xml_escape(str(ds.get("status", ""))), str(ds.get("chunks", 0))])
        t_docs = Table(doc_rows, colWidths=[250, 70, 120, 80])
        t_docs.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), LIGHT_BG),
            ('TEXTCOLOR', (0,0), (-1,0), NAVY),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 8),
            ('GRID', (0,0), (-1,-1), 0.5, BORDER_COLOR),
        ]))
        story.append(t_docs)
        story.append(Spacer(1, 10))

    env_sec = report_data.get("15_environment_and_deployment", {})
    if env_sec.get("env_var_names") or env_sec.get("deployments"):
        story.append(Paragraph("15. Environment Variables & Deployment Topology", h1_style))
        if env_sec.get("env_var_names"):
            story.append(Paragraph("<b>Required Env Var Names (Values Redacted):</b> " + _xml_escape(", ".join(str(v) for v in env_sec.get("env_var_names") or [])), body_style))
        for dep in env_sec.get("deployments") or []:
            story.append(Paragraph(f"• {_xml_escape(str(dep.get('platform', 'Deploy')))} — {_xml_escape(str(dep.get('file', '')))}", body_style))
        story.append(Spacer(1, 8))

    lim_sec = report_data.get("16_analysis_limitations", {})
    if lim_sec.get("notices"):
        story.append(Paragraph("16. Analysis Coverage & Limitations", h1_style))
        for n in lim_sec.get("notices") or []:
            story.append(Paragraph(f"• {_xml_escape(str(n))}", body_style))
        story.append(Spacer(1, 8))

    # --- FOOTER ---
    story.append(HRFlowable(width="100%", thickness=0.8, color=BORDER_COLOR, spaceBefore=10, spaceAfter=8))
    story.append(Paragraph("Continuum AI • People Change. Knowledge Continues. • Evidence-Grounded Institutional Handover Report", meta_style))

    def _draw_page_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setStrokeColor(BORDER_COLOR)
        canvas.setLineWidth(0.5)
        canvas.line(45, 36, letter[0] - 45, 36)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(GREY_TEXT)
        canvas.drawString(45, 24, "Continuum AI  |  People Change. Knowledge Continues.")
        canvas.drawRightString(letter[0] - 45, 24, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_draw_page_footer, onLaterPages=_draw_page_footer)
    buffer.seek(0)
    return buffer

