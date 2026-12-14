import json
import os
import re
import time
from typing import Dict, Any, List, Optional
from abc import ABC, abstractmethod
import httpx

from app.core.config import settings
from app.services.ai_engine.prompts import (
    KNOWLEDGE_RECONSTRUCTION_SYSTEM_PROMPT,
    KNOWLEDGE_RECONSTRUCTION_USER_PROMPT
)

class BaseLLMProvider(ABC):
    provider_name: str = "deterministic_local"
    analysis_mode: str = "deterministic_local"
    fallback_reason: Optional[str] = None
    last_call_status: str = "not_called"
    last_error: Optional[str] = None
    last_latency_ms: Optional[float] = None

    @abstractmethod
    def generate_structured_reconstruction(
        self,
        context: str,
        project_name: str,
        chunks: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        pass

    def synthesize_text(self, system_prompt: str, user_prompt: str) -> Optional[str]:
        return self.synthesize_chat(system_prompt, [{"role": "user", "content": user_prompt}])

    def synthesize_chat(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.15,
        max_tokens: int = 1200,
    ) -> Optional[str]:
        self.last_call_status = "disabled_no_llm_configured"
        return None

class GeminiProvider(BaseLLMProvider):
    provider_name = "gemini"
    analysis_mode = "llm_verified"

    def __init__(self, api_key: str, model: str = "gemini-2.0-flash"):
        self.api_key = api_key
        self.model = model or "gemini-2.0-flash"

    def synthesize_chat(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.15,
        max_tokens: int = 1200,
    ) -> Optional[str]:
        contents = []
        for m in messages:
            role = "model" if m.get("role") == "assistant" else "user"
            txt = str(m.get("content") or "").strip()
            if txt:
                contents.append({"role": role, "parts": [{"text": txt}]})
        if not contents:
            return None

        candidate_models = [self.model]
        if self.model == "gemini-1.5-flash":
            candidate_models.append("gemini-2.0-flash")

        t0 = time.perf_counter()
        last_err: Optional[str] = None
        with httpx.Client(timeout=30.0) as client:
            for model_id in candidate_models:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
                payload = {
                    "system_instruction": {"parts": [{"text": system_prompt}]},
                    "contents": contents,
                    "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
                }
                try:
                    resp = client.post(
                        url,
                        headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                        json=payload,
                    )
                    if resp.status_code == 404 and model_id != candidate_models[-1]:
                        continue
                    resp.raise_for_status()
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                    self.last_call_status = "success"
                    self.last_error = None
                    self.model = model_id
                    return text
                except Exception as e:
                    raw_msg = str(e).replace(self.api_key, "[REDACTED]") if self.api_key else str(e)
                    last_err = f"{type(e).__name__}: {raw_msg[:160]}"

        self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.last_call_status = "error"
        self.last_error = last_err or "Gemini request failed"
        self.fallback_reason = f"GeminiProvider fallback ({self.last_error})"
        self.analysis_mode = "deterministic_fallback"
        return None

    def generate_structured_reconstruction(
        self,
        context: str,
        project_name: str,
        chunks: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"

        prompt_text = KNOWLEDGE_RECONSTRUCTION_USER_PROMPT.format(context=context)
        payload = {
            "system_instruction": {
                "parts": [{"text": KNOWLEDGE_RECONSTRUCTION_SYSTEM_PROMPT}]
            },
            "contents": [
                {
                    "parts": [
                        {"text": prompt_text}
                    ]
                }
            ],
            "generationConfig": {
                "response_mime_type": "application/json",
                "temperature": 0.1
            }
        }

        try:
            with httpx.Client(timeout=45.0) as client:
                response = client.post(
                    url,
                    headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(raw_text)
        except Exception as e:
            # Fall back to deterministic extractor without logging API keys
            err_msg = str(e).replace(self.api_key, "[REDACTED]") if self.api_key else str(e)
            self.analysis_mode = "deterministic_fallback"
            self.fallback_reason = f"GeminiProvider error ({type(e).__name__})"
            print(f"[GeminiProvider Error] {type(e).__name__}: {err_msg}. Falling back to Local NLP Extractor.")
            return DeterministicLocalExtractor().generate_structured_reconstruction(context, project_name, chunks)

class OpenAIProvider(BaseLLMProvider):
    provider_name = "openai"
    analysis_mode = "llm_verified"

    def __init__(self, api_key: str, model: str = "gpt-4o-mini", base_url: str = "https://api.openai.com/v1"):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url

    def synthesize_chat(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.15,
        max_tokens: int = 1200,
    ) -> Optional[str]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        chat_msgs = [{"role": "system", "content": system_prompt}]
        for m in messages:
            role = "assistant" if m.get("role") == "assistant" else "user"
            txt = str(m.get("content") or "").strip()
            if txt:
                chat_msgs.append({"role": role, "content": txt})
        payload = {
            "model": self.model,
            "messages": chat_msgs,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                resp.raise_for_status()
                self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                self.last_call_status = "success"
                self.last_error = None
                return resp.json()["choices"][0]["message"]["content"]
        except Exception as e:
            raw_msg = str(e).replace(self.api_key, "[REDACTED]") if self.api_key else str(e)
            self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            self.last_call_status = "error"
            self.last_error = f"{type(e).__name__}: {raw_msg[:160]}"
            self.fallback_reason = f"{self.provider_name} error ({type(e).__name__})"
            self.analysis_mode = "deterministic_fallback"
            return None

    def generate_structured_reconstruction(
        self,
        context: str,
        project_name: str,
        chunks: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        prompt_text = KNOWLEDGE_RECONSTRUCTION_USER_PROMPT.format(context=context)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": KNOWLEDGE_RECONSTRUCTION_SYSTEM_PROMPT},
                {"role": "user", "content": prompt_text}
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1
        }

        try:
            with httpx.Client(timeout=45.0) as client:
                response = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
                content = data["choices"][0]["message"]["content"]
                return json.loads(content)
        except Exception as e:
            self.analysis_mode = "deterministic_fallback"
            self.fallback_reason = f"OpenAIProvider error ({type(e).__name__})"
            print(f"[OpenAIProvider Error] {type(e).__name__}. Falling back to Local NLP Extractor.")
            return DeterministicLocalExtractor().generate_structured_reconstruction(context, project_name, chunks)

class AnthropicProvider(BaseLLMProvider):
    provider_name = "anthropic"
    analysis_mode = "llm_verified"

    def __init__(self, api_key: str, model: str = "claude-3-5-sonnet-latest"):
        self.api_key = api_key
        self.model = model

    def synthesize_chat(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.15,
        max_tokens: int = 1200,
    ) -> Optional[str]:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        chat_msgs = [
            {"role": ("assistant" if m.get("role") == "assistant" else "user"), "content": str(m.get("content") or "")}
            for m in messages if str(m.get("content") or "").strip()
        ]
        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system_prompt,
            "messages": chat_msgs,
            "temperature": temperature,
        }
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=45.0) as client:
                resp = client.post("https://api.anthropic.com/v1/messages", headers=headers, json=payload)
                resp.raise_for_status()
                self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                self.last_call_status = "success"
                self.last_error = None
                return resp.json()["content"][0]["text"]
        except Exception as e:
            raw_msg = str(e).replace(self.api_key, "[REDACTED]") if self.api_key else str(e)
            self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            self.last_call_status = "error"
            self.last_error = f"{type(e).__name__}: {raw_msg[:160]}"
            self.analysis_mode = "deterministic_fallback"
            self.fallback_reason = f"AnthropicProvider error ({type(e).__name__})"
            return None

    def generate_structured_reconstruction(
        self,
        context: str,
        project_name: str,
        chunks: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        prompt_text = KNOWLEDGE_RECONSTRUCTION_USER_PROMPT.format(context=context)
        raw = self.synthesize_text(KNOWLEDGE_RECONSTRUCTION_SYSTEM_PROMPT, prompt_text)
        if raw:
            try:
                cleaned = raw.strip()
                if cleaned.startswith("```"):
                    cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
                    cleaned = re.sub(r"\n?```$", "", cleaned)
                return json.loads(cleaned)
            except Exception as e:
                self.analysis_mode = "deterministic_fallback"
                self.fallback_reason = f"Anthropic JSON parse error ({type(e).__name__})"
        return DeterministicLocalExtractor().generate_structured_reconstruction(context, project_name, chunks)

class OllamaProvider(BaseLLMProvider):
    provider_name = "ollama"
    analysis_mode = "llm_verified"

    def __init__(self, model: str = "llama3.1", base_url: str = "http://localhost:11434"):
        self.model = model
        self.base_url = base_url.rstrip("/")

    def synthesize_chat(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.15,
        max_tokens: int = 1200,
    ) -> Optional[str]:
        chat_msgs = [{"role": "system", "content": system_prompt}]
        for m in messages:
            role = "assistant" if m.get("role") == "assistant" else "user"
            txt = str(m.get("content") or "").strip()
            if txt:
                chat_msgs.append({"role": role, "content": txt})
        payload = {"model": self.model, "stream": False, "messages": chat_msgs}
        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=45.0) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                self.last_call_status = "success"
                return resp.json()["message"]["content"]
        except Exception as e:
            self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            self.last_call_status = "error"
            self.last_error = type(e).__name__
            self.analysis_mode = "deterministic_fallback"
            self.fallback_reason = f"OllamaProvider unreachable ({type(e).__name__})"
            return None

    def generate_structured_reconstruction(
        self,
        context: str,
        project_name: str,
        chunks: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        prompt_text = KNOWLEDGE_RECONSTRUCTION_USER_PROMPT.format(context=context)
        raw = self.synthesize_text(KNOWLEDGE_RECONSTRUCTION_SYSTEM_PROMPT, prompt_text)
        if raw:
            try:
                return json.loads(raw)
            except Exception:
                self.analysis_mode = "deterministic_fallback"
                self.fallback_reason = "Ollama JSON parse error"
        return DeterministicLocalExtractor().generate_structured_reconstruction(context, project_name, chunks)

class DeterministicLocalExtractor(BaseLLMProvider):
    """
    Local NLP and semantic pattern-matching engine.
    Parses real document text chunks, identifies entities, status expressions,
    dependencies, decisions, risks, and contradictions, grounded in actual text citations.
    """
    def generate_structured_reconstruction(
        self,
        context: str,
        project_name: str,
        chunks: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        full_text = "\n".join([c.get("text", "") for c in chunks])
        
        # 1. Project Overview Extraction (strictly from observed chunks; no fabricated boilerplate)
        purpose = f"Institutional knowledge profile for {project_name}"
        purpose_snippet = ""
        source_doc = chunks[0].get("document_name", "No uploaded source documents") if chunks else "No uploaded source documents"
        
        for c in chunks:
            txt = c.get("text", "")
            if "purpose" in txt.lower() or "objective" in txt.lower() or "overview" in txt.lower():
                sentences = re.split(r'\. |\n', txt)
                for s in sentences:
                    if any(k in s.lower() for k in ["purpose", "aim", "goal", "platform", "system"]):
                        purpose = s.strip()
                        purpose_snippet = s.strip()
                        source_doc = c.get("document_name", source_doc)
                        break
                if purpose != f"Institutional knowledge profile for {project_name}":
                    break

        # 2. Extract Tasks by searching pattern indicators
        completed_tasks = []
        ongoing_tasks = []
        pending_tasks = []
        decisions = []
        risks = []
        dependencies = []
        questions = []

        seen_titles = set()

        # Keywords for task classification
        for c in chunks:
            txt = c.get("text", "")
            doc_name = c.get("document_name", "document")
            page_no = c.get("page_number", 1)
            lines = [l.strip() for l in txt.split("\n") if l.strip()]

            for line in lines:
                lower_line = line.lower()
                
                # Identify tasks
                if any(k in lower_line for k in ["task:", "feature:", "module:", "status:", "completed", "in progress", "pending", "blocked"]) or line.startswith("-") or line.startswith("•"):
                    clean_line = re.sub(r'^[-•*\d.]+\s*', '', line).strip()
                    if len(clean_line) < 6:
                        continue

                    # Extract owner dynamically if specified in source text
                    owner = "Unknown"
                    owner_match = re.search(r'\b(owner|assigned to|assigned|lead|developer|engineer|author):\s*([A-Za-z]+)', clean_line, re.I)
                    if owner_match:
                        owner = owner_match.group(2).capitalize()
                    else:
                        bracket_match = re.search(r'\[([A-Za-z]{2,15})\]', clean_line)
                        if bracket_match:
                            owner = bracket_match.group(1).capitalize()
                        else:
                            by_match = re.search(r'\bby\s+([A-Z][a-z]+)', clean_line)
                            if by_match and by_match.group(1).lower() not in ["the", "this", "our", "all"]:
                                owner = by_match.group(1)

                    title_candidate = clean_line.split(" - ")[0].split(":")[0].strip()
                    if len(title_candidate) > 70:
                        title_candidate = title_candidate[:67] + "..."

                    if title_candidate.lower() in seen_titles:
                        continue

                    # Determine status
                    if any(k in lower_line for k in ["completed", "done", "finished", "implemented", "merged", "verified"]):
                        seen_titles.add(title_candidate.lower())
                        completed_tasks.append({
                            "title": title_candidate,
                            "description": clean_line,
                            "status": "completed",
                            "owner": owner,
                            "completion_evidence": clean_line,
                            "source_document": doc_name,
                            "page_number": page_no,
                            "verification_status": "VERIFIED"
                        })
                    elif any(k in lower_line for k in ["in progress", "wip", "ongoing", "underway", "drafting"]):
                        seen_titles.add(title_candidate.lower())
                        ongoing_tasks.append({
                            "title": title_candidate,
                            "description": clean_line,
                            "status": "in_progress",
                            "owner": owner,
                            "completion_evidence": clean_line,
                            "source_document": doc_name,
                            "page_number": page_no,
                            "verification_status": "NEEDS_REVIEW"
                        })
                    elif any(k in lower_line for k in ["pending", "todo", "to-do", "blocked", "awaited", "scheduled", "planned"]):
                        seen_titles.add(title_candidate.lower())
                        pending_tasks.append({
                            "title": title_candidate,
                            "description": clean_line,
                            "status": "blocked" if "blocked" in lower_line else "pending",
                            "owner": owner,
                            "completion_evidence": clean_line,
                            "source_document": doc_name,
                            "page_number": page_no,
                            "verification_status": "NEEDS_REVIEW"
                        })

                # Identify Decisions (grounded in actual document line without fabricated boilerplate)
                if any(k in lower_line for k in ["decided", "decision:", "chose", "selected", "architecture decision", "agreed to use"]):
                    decisions.append({
                        "title": line.split(":")[0].strip() if ":" in line else "Architecture Decision",
                        "description": line,
                        "reasoning": f"Documented in {doc_name} (AI-extracted rationale pending reviewer verification).",
                        "date_decided": "Recorded in meeting notes" if "meeting" in doc_name.lower() else "Unknown",
                        "source_document": doc_name,
                        "evidence_snippet": line
                    })

                # Identify Risks & Blockers (grounded without Smart Campus payment boilerplate)
                if any(k in lower_line for k in ["risk", "blocker", "vulnerability", "bottleneck", "awaited credentials", "missing key", "failure point"]):
                    severity = "critical" if any(k in lower_line for k in ["critical", "blocking", "halt", "urgent"]) else ("high" if "high" in lower_line else "medium")
                    risks.append({
                        "title": line.split(":")[0].strip() if ":" in line else "Project Operational Risk",
                        "description": line,
                        "severity": severity,
                        "potential_impact": f"Flagged in {doc_name}: requires maintainer verification of runtime impact.",
                        "suggested_resolution": f"Inspect referenced evidence in {doc_name} and assign owner for remediation.",
                        "source_document": doc_name,
                        "evidence_snippet": line
                    })

                # Identify Dependencies
                if any(k in lower_line for k in ["depends on", "dependency", "prerequisite", "requires", "blocked by"]):
                    match = re.search(r'([A-Za-z0-9 ]+)\s+(?:depends on|requires|needs)\s+([A-Za-z0-9 ]+)', line, re.I)
                    if match:
                        dependencies.append({
                            "source_title": match.group(1).strip(),
                            "target_title": match.group(2).strip(),
                            "dependency_explanation": f"{match.group(1).strip()} cannot be completed without {match.group(2).strip()}",
                            "evidence_snippet": line,
                            "source_document": doc_name
                        })

        # 3. Evidence-only summary when documents lack explicit task/decision patterns
        if not chunks:
            questions.append({
                "question": f"No documents or repository evidence have been indexed for {project_name} yet.",
                "category": "missing_information",
                "details": "Connect a GitHub repository or upload institutional documents to reconstruct verified tasks and decisions.",
                "source_document": source_doc,
            })
        elif not completed_tasks and not ongoing_tasks and not pending_tasks:
            questions.append({
                "question": f"Uploaded sources for {project_name} did not contain explicit task status markers.",
                "category": "missing_information",
                "details": "Inspect source files or add task/decision notes before approving handover readiness.",
                "source_document": source_doc,
            })

        # Derive objectives and technical components strictly from observed chunks/headings
        observed_components: List[str] = []
        observed_objectives: List[str] = []
        for c in chunks:
            dname = c.get("document_name", "")
            if dname and dname not in observed_components:
                observed_components.append(dname)
            for line in c.get("text", "").splitlines():
                stripped = line.strip()
                if stripped.lower().startswith(("objective:", "goal:")) and stripped not in observed_objectives:
                    observed_objectives.append(stripped)

        recommended_actions: List[str] = []
        for idx, ptask in enumerate(pending_tasks[:4], start=1):
            recommended_actions.append(f"{idx}. Complete pending item: {ptask['title']} (Source: {ptask['source_document']}).")
        for ritem in risks[:2]:
            recommended_actions.append(f"Mitigate risk: {ritem['title']} (Severity: {ritem['severity']}).")
        if not recommended_actions:
            recommended_actions.append("Connect source repositories and review uploaded documentation to derive project-specific continuation steps.")

        stage_label = (
            f"Evidence Indexed ({len(chunks)} chunks across {len(observed_components)} source(s))"
            if chunks
            else "Awaiting Source Evidence"
        )

        return {
            "overview": {
                "project_purpose": purpose,
                "main_objectives": observed_objectives[:5],
                "current_development_stage": stage_label,
                "important_technical_components": observed_components[:8],
                "evidence_snippet": purpose_snippet or (chunks[0].get("text", "")[:220] if chunks else "No source chunks indexed."),
                "source_document": source_doc
            },
            "completed_tasks": completed_tasks,
            "ongoing_tasks": ongoing_tasks,
            "pending_tasks": pending_tasks,
            "important_decisions": decisions,
            "risks_and_blockers": risks,
            "dependencies": dependencies,
            "unresolved_questions": questions,
            "recommended_next_actions": recommended_actions
        }

def resolve_ai_configuration(db: Optional[Any] = None) -> Dict[str, Any]:
    """
    Resolves active LLM configuration securely:
    1. Runtime/env `AI_PROVIDER` + `AI_API_KEY` (or persisted DB `platform_settings`)
    2. Standard provider-specific env vars (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`)
    """
    provider = (settings.AI_PROVIDER or "demo").lower().strip()
    api_key = (settings.AI_API_KEY or "").strip()
    model = (settings.AI_MODEL or "").strip()

    if db is not None:
        try:
            from app.models.all_models import PlatformSetting
            from app.core.security import decrypt_secret
            rows = db.query(PlatformSetting).filter(
                PlatformSetting.setting_key.in_(["ai_provider", "ai_model", "ai_api_key"])
            ).all()
            kv = {r.setting_key: r for r in rows}
            if kv.get("ai_provider") and kv["ai_provider"].setting_value:
                db_prov = kv["ai_provider"].setting_value.lower().strip()
                if provider == "demo" or not api_key:
                    provider = db_prov
            if kv.get("ai_model") and kv["ai_model"].setting_value:
                model = kv["ai_model"].setting_value.strip()
            if not api_key and kv.get("ai_api_key") and kv["ai_api_key"].setting_value:
                api_key = (decrypt_secret(kv["ai_api_key"].setting_value) or "").strip()
        except Exception:
            pass

    if provider == "demo" and api_key and len(api_key) > 5:
        if api_key.startswith("AIza"):
            provider = "gemini"
        elif api_key.startswith("gsk_"):
            provider = "groq"
        elif api_key.startswith("sk-ant-"):
            provider = "anthropic"
        elif api_key.startswith("sk-"):
            provider = "openai"
        elif "gemini" in model.lower():
            provider = "gemini"
        elif "gpt" in model.lower():
            provider = "openai"
        elif "claude" in model.lower():
            provider = "anthropic"
        elif any(k in model.lower() for k in ("llama", "mixtral")):
            provider = "groq"

    if not api_key:
        env_fallbacks = [
            ("gemini", os.environ.get("GEMINI_API_KEY", "").strip(), "gemini-2.0-flash"),
            ("groq", os.environ.get("GROQ_API_KEY", "").strip(), "llama-3.3-70b-versatile"),
            ("openai", os.environ.get("OPENAI_API_KEY", "").strip(), "gpt-4o-mini"),
            ("anthropic", os.environ.get("ANTHROPIC_API_KEY", "").strip(), "claude-3-5-sonnet-latest"),
        ]
        for prov_name, prov_key, def_model in env_fallbacks:
            if prov_key and (provider in ("demo", prov_name)):
                provider = prov_name
                api_key = prov_key
                if not model or (prov_name != "gemini" and model.startswith("gemini")):
                    model = def_model
                break

    if not model:
        defaults = {
            "gemini": "gemini-2.0-flash",
            "groq": "llama-3.3-70b-versatile",
            "openai": "gpt-4o-mini",
            "anthropic": "claude-3-5-sonnet-latest",
            "ollama": "llama3.1",
        }
        model = defaults.get(provider, "gemini-2.0-flash")

    return {"provider": provider, "api_key": api_key, "model": model}


def get_ai_engine(db: Optional[Any] = None) -> BaseLLMProvider:
    cfg = resolve_ai_configuration(db)
    provider = cfg["provider"]
    api_key = cfg["api_key"]
    model = cfg["model"]

    if provider == "gemini" and api_key:
        return GeminiProvider(api_key=api_key, model=model)
    elif provider in ["openai", "groq"] and api_key:
        base_url = "https://api.groq.com/openai/v1" if provider == "groq" else "https://api.openai.com/v1"
        if provider == "groq" and model.startswith("gemini"):
            model = "llama-3.3-70b-versatile"
        elif provider == "openai" and model.startswith("gemini"):
            model = "gpt-4o-mini"
        p = OpenAIProvider(api_key=api_key, model=model, base_url=base_url)
        p.provider_name = provider
        return p
    elif provider == "anthropic" and api_key:
        return AnthropicProvider(api_key=api_key, model=model if "claude" in model else "claude-3-5-sonnet-latest")
    elif provider == "ollama":
        ollama_host = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
        return OllamaProvider(model=model or "llama3.1", base_url=ollama_host)

    # Default to DeterministicLocalExtractor (degraded mode without external LLM)
    return DeterministicLocalExtractor()

