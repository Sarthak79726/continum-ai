from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from app.models.all_models import Evidence, Document, DocumentChunk, VerificationStatus

class EvidenceVerifier:
    def __init__(self, db: Session, project_id: int):
        self.db = db
        self.project_id = project_id
        self._doc_map: Optional[Dict[str, int]] = None
        self._chunks_by_doc: Optional[Dict[int, List[DocumentChunk]]] = None

    def _ensure_cache(self) -> None:
        if self._doc_map is None:
            docs = self.db.query(Document).filter(Document.project_id == self.project_id).all()
            self._doc_map = {d.filename: d.id for d in docs}
            self._first_doc_id = docs[0].id if docs else None
        if self._chunks_by_doc is None:
            chunks = self.db.query(DocumentChunk).filter(DocumentChunk.project_id == self.project_id).all()
            grouped: Dict[int, List[DocumentChunk]] = {}
            for c in chunks:
                grouped.setdefault(c.document_id, []).append(c)
            self._chunks_by_doc = grouped

    def create_evidence_record(
        self,
        claim_text: str,
        source_snippet: str,
        document_name: Optional[str] = None,
        page_number: Optional[int] = None,
        chunk_id: Optional[int] = None,
        verification_status: str = "NEEDS_REVIEW",
        quality_label: str = "Direct Citation",
        knowledge_id: Optional[int] = None
    ) -> Evidence:
        """
        Records an inspected evidence passport item with grounded snippet link.
        Strictly guarantees that unsupported or unmapped claims are never marked VERIFIED.
        """
        self._ensure_cache()
        doc_id = None
        document_matched = True
        if document_name:
            doc_id = self._doc_map.get(document_name)
            if not doc_id:
                document_matched = False

        if not doc_id:
            doc_id = self._first_doc_id

        if not doc_id:
            raise ValueError(f"Cannot link evidence for project {self.project_id}: No source documents exist.")

        snippet_clean = source_snippet.strip() if source_snippet else ""
        is_grounded = False

        if snippet_clean and len(snippet_clean) >= 10:
            search_prefix = snippet_clean[:35].lower()
            candidate_chunks = self._chunks_by_doc.get(doc_id, []) if document_matched else []
            for c in candidate_chunks:
                if search_prefix in (c.extracted_text or "").lower():
                    is_grounded = True
                    if not chunk_id:
                        chunk_id = c.id
                    if not page_number and c.page_number:
                        page_number = c.page_number
                    break

        status_val = verification_status
        label_val = quality_label

        if not document_matched:
            status_val = VerificationStatus.UNVERIFIED.value
            label_val = "Unmapped Source Reference"
        elif not snippet_clean or snippet_clean.lower() in ["unknown", "none", "not specified", "unverified"]:
            status_val = VerificationStatus.UNVERIFIED.value
            label_val = "Insufficient Context"
        elif "conflicting" in snippet_clean.lower() or "disagree" in snippet_clean.lower() or "discrepancy" in snippet_clean.lower():
            status_val = VerificationStatus.CONFLICTING.value
            label_val = "Conflicting Evidence"
        elif not is_grounded:
            if status_val == VerificationStatus.VERIFIED.value:
                status_val = VerificationStatus.NEEDS_REVIEW.value
                label_val = "Inferred (Pending Human Verification)"
            elif status_val != VerificationStatus.CONFLICTING.value:
                status_val = VerificationStatus.UNVERIFIED.value
                label_val = "Ungrounded Citation"
        else:
            if status_val == "NEEDS_REVIEW" and "verified" in snippet_clean.lower():
                status_val = VerificationStatus.VERIFIED.value
                label_val = "Direct Grounded Citation"

        evidence = Evidence(
            project_id=self.project_id,
            knowledge_id=knowledge_id,
            document_id=doc_id,
            chunk_id=chunk_id,
            claim_text=claim_text.strip(),
            source_snippet=snippet_clean,
            page_number=page_number or 1,
            verification_status=status_val,
            quality_label=label_val
        )
        self.db.add(evidence)
        self.db.commit()
        self.db.refresh(evidence)
        return evidence

    def detect_conflicts(self, task_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Scans extracted tasks and items for contradictory claims across sources.
        Returns a list of conflict notices to store in Unresolved Questions.
        """
        conflicts = []
        status_map: Dict[str, List[Dict[str, Any]]] = {}

        for item in task_items:
            title_key = item.get("title", "").lower().strip()
            if not title_key:
                continue
            if title_key not in status_map:
                status_map[title_key] = []
            status_map[title_key].append(item)

        for title, occurrences in status_map.items():
            if len(occurrences) > 1:
                statuses = set(o.get("status") for o in occurrences if o.get("status"))
                if len(statuses) > 1:
                    conflicts.append({
                        "question": f"Contradiction detected: Task '{occurrences[0]['title']}' reported with conflicting statuses {list(statuses)} across documents.",
                        "category": "contradictory_information",
                        "details": f"Discrepancy identified between {occurrences[0].get('source_document', 'Doc A')} and {occurrences[-1].get('source_document', 'Doc B')}.",
                        "source_document": occurrences[0].get("source_document", "Multiple Documents")
                    })

        return conflicts
