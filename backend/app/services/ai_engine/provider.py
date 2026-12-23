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
    last_error_code: Optional[str] = None
    last_error: Optional[str] = None
    last_http_status: Optional[int] = None
    last_latency_ms: Optional[float] = None
    last_attempts: int = 0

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
        self.last_call_status = "error"
        self.last_error_code = "provider_not_configured"
        self.last_error = "No external Gemini API key configured."
        return None

    def test_connection(self) -> Dict[str, Any]:
        return {
            "connected": False,
            "provider": self.provider_name,
            "model": None,
            "api_key_configured": False,
            "status": "not_configured",
            "error_code": "provider_not_configured",
            "error_detail": "No Gemini API key configured in AI_API_KEY or GEMINI_API_KEY.",
            "http_status": None,
            "latency_ms": 0.0,
        }


def _redact_api_key(text: Any, api_key: Optional[str]) -> str:
    msg = str(text or "")
    if api_key:
        msg = msg.replace(api_key, "[REDACTED]")
    msg = re.sub(r"AIza[0-9A-Za-z\-_]{10,}", "[REDACTED]", msg)
    return msg


class GeminiProvider(BaseLLMProvider):
    provider_name = "gemini"
    analysis_mode = "llm_verified"
    _models_cache: Dict[str, tuple[float, List[str]]] = {}
    _reroute_cache: Dict[str, tuple[float, str]] = {}

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash", retry_backoff_base: float = 0.6):
        self.api_key = (api_key or "").strip()
        self.model = (model or "gemini-2.5-flash").strip()
        self.retry_backoff_base = float(retry_backoff_base)
        self.last_api_request_ms: float = 0.0
        self.last_parse_ms: float = 0.0
        self.last_discovery_ms: float = 0.0
        self.last_models_tried: List[Dict[str, Any]] = []
        self.last_rerouted_from: Optional[str] = None

    def _classify_http_failure(self, status_code: int, body_text: str) -> tuple[str, str, bool]:
        low = (body_text or "").lower()
        clean_snippet = _redact_api_key(body_text, self.api_key).replace("\n", " ").strip()[:180]
        if status_code in (401, 403) or (
            status_code == 400 and any(k in low for k in ("api_key_invalid", "api key not valid", "invalid api key", "api key expired"))
        ):
            return ("invalid_api_key", f"Gemini API key was rejected (HTTP {status_code}).", False)
        if status_code == 404 or (
            status_code == 400 and any(k in low for k in ("is not found", "not supported for generatecontent", "unknown model", "models/"))
        ):
            return ("model_unavailable", f"Gemini model '{self.model}' is unavailable (HTTP {status_code}).", False)
        if status_code == 429 or any(k in low for k in ("resource_exhausted", "quota", "rate limit")):
            return ("quota_exceeded", "Gemini API quota or rate limit exceeded (HTTP 429).", True)
        if status_code in (500, 502, 503, 504):
            return ("provider_temporarily_unavailable", f"Gemini service temporarily unavailable (HTTP {status_code}).", True)
        return ("response_parsing_failure", f"Gemini rejected request (HTTP {status_code}): {clean_snippet}", False)

    def _extract_gemini_text(self, data: Any) -> tuple[Optional[str], Optional[str], Optional[str]]:
        if not isinstance(data, dict):
            return (None, "response_parsing_failure", "Gemini returned non-object JSON payload.")
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            feedback = data.get("promptFeedback") or {}
            block_reason = feedback.get("blockReason") if isinstance(feedback, dict) else None
            detail = f"Gemini returned empty candidates (blockReason={block_reason})." if block_reason else "Gemini returned no response candidates."
            return (None, "empty_api_response", detail)
        cand0 = candidates[0] if isinstance(candidates[0], dict) else {}
        content = cand0.get("content") if isinstance(cand0.get("content"), dict) else {}
        parts = content.get("parts") if isinstance(content.get("parts"), list) else []
        texts = [str(p.get("text")) for p in parts if isinstance(p, dict) and p.get("text")]
        joined = "".join(texts).strip()
        if not joined:
            fin_reason = cand0.get("finishReason")
            return (None, "empty_api_response", f"Gemini returned empty text (finishReason={fin_reason}).")
        return (joined, None, None)

    def list_available_models(self) -> List[str]:
        """Dynamically queries Google Gemini v1beta/models for generateContent-capable models (5m cached)."""
        if not self.api_key:
            return []
        import hashlib
        cache_key = hashlib.sha256(self.api_key.encode("utf-8")).hexdigest()[:12]
        use_cache = not os.environ.get("PYTEST_CURRENT_TEST")
        cached = self._models_cache.get(cache_key) if use_cache else None
        now = time.monotonic()
        if cached and (now - cached[0]) < 300.0:
            return list(cached[1])
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        t_disc = time.perf_counter()
        try:
            with httpx.Client(timeout=httpx.Timeout(connect=3.5, read=5.0, write=3.5, pool=3.5)) as client:
                resp = client.get(url, headers={"x-goog-api-key": self.api_key})
            self.last_discovery_ms = round((time.perf_counter() - t_disc) * 1000, 1)
            if resp.status_code != 200:
                return []
            data = resp.json()
            models = data.get("models") if isinstance(data, dict) else []
            out: List[str] = []
            for m in models or []:
                if not isinstance(m, dict):
                    continue
                methods = m.get("supportedGenerationMethods") or []
                if "generateContent" not in methods:
                    continue
                name = str(m.get("name") or "")
                if name.startswith("models/"):
                    name = name[len("models/"):]
                if name and "embedding" not in name.lower() and "aqa" not in name.lower():
                    out.append(name)
            if out and use_cache:
                self._models_cache[cache_key] = (now, out)
            return out
        except Exception:
            self.last_discovery_ms = round((time.perf_counter() - t_disc) * 1000, 1)
            return []

    def _rank_fallback_models(self, excluded_model: str) -> List[str]:
        excluded_suffixes = ("-tts", "-image", "-omni", "-audio", "-robotics", "-customtools", "-computer-use")
        candidates = [
            m for m in self.list_available_models()
            if m != excluded_model
            and m.lower().startswith("gemini-")
            and not any(bad in m.lower() for bad in excluded_suffixes)
        ]

        def _score(name: str) -> tuple[int, int, str]:
            low = name.lower()
            is_preview = 1 if "preview" in low else 0
            if "2.5-flash" in low and "lite" not in low:
                return (0, is_preview, name)
            if "flash-latest" in low and "lite" not in low:
                return (1, is_preview, name)
            if ("2.5-flash-lite" in low or "flash-lite-latest" in low):
                return (2, is_preview, name)
            if "3-flash" in low or "3.1-flash-lite" in low or "2.0-flash" in low:
                return (3, is_preview, name)
            if "flash" in low and "lite" not in low and not is_preview:
                return (4, 0, name)
            if "flash" in low:
                return (5, is_preview, name)
            return (6, is_preview, name)

        candidates.sort(key=_score)
        return candidates[:6]

    def synthesize_chat(
        self,
        system_prompt: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.15,
        max_tokens: int = 1200,
        allow_dynamic_model_discovery: bool = False,
        _read_timeout: Optional[float] = None,
        _max_attempts: Optional[int] = None,
        _deadline_monotonic: Optional[float] = None,
    ) -> Optional[str]:
        self.last_api_request_ms = 0.0
        self.last_parse_ms = 0.0
        self.last_discovery_ms = 0.0
        self.last_models_tried = []
        self.last_rerouted_from = None
        if not self.api_key:
            self.last_call_status = "error"
            self.last_error_code = "provider_not_configured"
            self.last_error = "Gemini API key is missing."
            self.fallback_reason = self.last_error
            self.analysis_mode = "deterministic_fallback"
            return None

        # Reuse recently verified healthy fallback model in production when configured model timed out / 404'd
        if allow_dynamic_model_discovery and not os.environ.get("PYTEST_CURRENT_TEST"):
            import hashlib
            rk = f"{hashlib.sha256(self.api_key.encode('utf-8')).hexdigest()[:10]}:{self.model}"
            cached_reroute = self._reroute_cache.get(rk)
            if cached_reroute and (time.monotonic() - cached_reroute[0]) < 300.0 and cached_reroute[1] != self.model:
                self.last_rerouted_from = self.model
                self.model = cached_reroute[1]

        contents = []
        for m in messages:
            role = "model" if m.get("role") == "assistant" else "user"
            txt = str(m.get("content") or "").strip()
            if txt:
                contents.append({"role": role, "parts": [{"text": txt}]})
        if not contents:
            return None

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
        }
        eff_read_timeout = float(_read_timeout) if _read_timeout is not None else (7.5 if allow_dynamic_model_discovery else 25.0)
        eff_max_attempts = max(1, int(_max_attempts)) if _max_attempts is not None else (2 if allow_dynamic_model_discovery else 3)
        deadline = _deadline_monotonic if _deadline_monotonic is not None else (time.monotonic() + (30.0 if allow_dynamic_model_discovery else 60.0))
        t0 = time.perf_counter()

        last_code = "provider_temporarily_unavailable"
        last_detail = "Gemini request failed."
        last_http: Optional[int] = None

        for attempt in range(eff_max_attempts):
            rem_budget = deadline - time.monotonic()
            if attempt > 0 and rem_budget < 2.5:
                break
            req_read = min(eff_read_timeout, max(3.0, rem_budget)) if allow_dynamic_model_discovery else eff_read_timeout
            req_timeout = httpx.Timeout(connect=4.0, read=req_read, write=8.0, pool=4.0)
            self.last_attempts = attempt + 1
            t_call = time.perf_counter()
            try:
                with httpx.Client(timeout=req_timeout) as client:
                    resp = client.post(
                        url,
                        headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                        json=payload,
                    )
                call_ms = round((time.perf_counter() - t_call) * 1000, 1)
                self.last_api_request_ms = round(self.last_api_request_ms + call_ms, 1)
                last_http = resp.status_code
                if resp.status_code != 200:
                    code, detail, retryable = self._classify_http_failure(resp.status_code, resp.text)
                    last_code, last_detail = code, detail
                    self.last_models_tried.append({"model": self.model, "status": resp.status_code, "code": code, "ms": call_ms})
                    # Do not waste extra retry roundtrips on HTTP 429 during interactive Q&A fallback discovery
                    if allow_dynamic_model_discovery and code == "quota_exceeded":
                        break
                    if retryable and attempt < eff_max_attempts - 1:
                        if self.retry_backoff_base > 0:
                            time.sleep(min(self.retry_backoff_base * (2 ** attempt), max(0.0, deadline - time.monotonic() - 3.0)))
                        continue
                    break

                t_parse = time.perf_counter()
                try:
                    parsed = resp.json()
                except Exception as json_exc:
                    self.last_parse_ms = round((time.perf_counter() - t_parse) * 1000, 1)
                    last_code = "response_parsing_failure"
                    last_detail = f"Invalid JSON from Gemini API ({type(json_exc).__name__})."
                    self.last_models_tried.append({"model": self.model, "status": 200, "code": last_code, "ms": call_ms})
                    break

                text, err_code, err_detail = self._extract_gemini_text(parsed)
                self.last_parse_ms = round((time.perf_counter() - t_parse) * 1000, 1)
                if text is not None:
                    self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                    self.last_call_status = "success"
                    self.last_error_code = None
                    self.last_error = None
                    self.last_http_status = 200
                    self.fallback_reason = None
                    self.analysis_mode = "llm_verified"
                    self.last_models_tried.append({"model": self.model, "status": 200, "code": "ok", "ms": call_ms})
                    return text

                last_code = err_code or "empty_api_response"
                last_detail = err_detail or "Gemini returned an empty response."
                self.last_models_tried.append({"model": self.model, "status": 200, "code": last_code, "ms": call_ms})
                break

            except httpx.TimeoutException:
                call_ms = round((time.perf_counter() - t_call) * 1000, 1)
                self.last_api_request_ms = round(self.last_api_request_ms + call_ms, 1)
                last_code = "request_timeout"
                last_detail = f"Gemini request timed out using model '{self.model}'."
                self.last_models_tried.append({"model": self.model, "status": 0, "code": last_code, "ms": call_ms})
                if allow_dynamic_model_discovery:
                    # Do not burn a second full timeout waiting on an unresponsive model when discovery fallback is enabled
                    break
                if attempt < eff_max_attempts - 1:
                    if self.retry_backoff_base > 0:
                        time.sleep(self.retry_backoff_base * (2 ** attempt))
                    continue
            except httpx.TransportError as tex:
                call_ms = round((time.perf_counter() - t_call) * 1000, 1)
                self.last_api_request_ms = round(self.last_api_request_ms + call_ms, 1)
                last_code = "provider_temporarily_unavailable"
                last_detail = f"Network error reaching Gemini API ({type(tex).__name__})."
                self.last_models_tried.append({"model": self.model, "status": 0, "code": last_code, "ms": call_ms})
                if attempt < eff_max_attempts - 1 and (not allow_dynamic_model_discovery or (deadline - time.monotonic()) >= 4.0):
                    if self.retry_backoff_base > 0:
                        time.sleep(self.retry_backoff_base * (2 ** attempt))
                    continue
            except Exception as exc:
                call_ms = round((time.perf_counter() - t_call) * 1000, 1)
                self.last_api_request_ms = round(self.last_api_request_ms + call_ms, 1)
                last_code = "response_parsing_failure"
                last_detail = f"Unexpected Gemini client error ({type(exc).__name__}): {_redact_api_key(str(exc), self.api_key)[:140]}"
                self.last_models_tried.append({"model": self.model, "status": 0, "code": last_code, "ms": call_ms})
                break

        self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.last_call_status = "error"
        self.last_error_code = last_code
        self.last_error = last_detail
        self.last_http_status = last_http
        self.fallback_reason = f"{last_code}: {last_detail}"
        self.analysis_mode = "deterministic_fallback"

        if allow_dynamic_model_discovery and last_code in (
            "model_unavailable",
            "provider_temporarily_unavailable",
            "quota_exceeded",
            "request_timeout",
        ):
            primary_model = self.model
            primary_latency = self.last_latency_ms
            primary_api_ms = self.last_api_request_ms
            primary_tried = list(self.last_models_tried)
            disc_ms_total = 0.0
            if (deadline - time.monotonic()) >= 3.0:
                candidates = self._rank_fallback_models(primary_model)[:6]
                disc_ms_total = self.last_discovery_ms
                for cand_idx, alt_model in enumerate(candidates):
                    rem = deadline - time.monotonic()
                    if rem < 2.5:
                        break
                    has_more = cand_idx < len(candidates) - 1
                    per_cand_timeout = min(9.0, max(3.5, rem - 3.0)) if has_more else min(18.0, max(4.0, rem))
                    self.model = alt_model
                    alt_reply = self.synthesize_chat(
                        system_prompt=system_prompt,
                        messages=messages,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        allow_dynamic_model_discovery=False,
                        _read_timeout=per_cand_timeout,
                        _max_attempts=1,
                        _deadline_monotonic=deadline,
                    )
                    primary_api_ms = round(primary_api_ms + self.last_api_request_ms, 1)
                    primary_tried.extend(self.last_models_tried)
                    if alt_reply is not None:
                        self.last_rerouted_from = primary_model
                        if not os.environ.get("PYTEST_CURRENT_TEST"):
                            import hashlib
                            rk = f"{hashlib.sha256(self.api_key.encode('utf-8')).hexdigest()[:10]}:{primary_model}"
                            self._reroute_cache[rk] = (time.monotonic(), self.model)
                        self.last_api_request_ms = primary_api_ms
                        self.last_discovery_ms = disc_ms_total
                        self.last_models_tried = primary_tried
                        self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                        return alt_reply
                    # Stop immediately only on invalid credentials; per-model quota/404/timeout may still succeed on sibling Flash models
                    if self.last_error_code == "invalid_api_key":
                        break
            tried_desc = ", ".join(
                f"{t.get('model')}:{t.get('status')}/{t.get('code')}({t.get('ms')}ms)"
                for t in primary_tried
            )
            self.model = primary_model
            self.last_call_status = "error"
            self.last_error_code = last_code
            self.last_error = f"{last_detail} Models tried: [{tried_desc}]" if tried_desc else last_detail
            self.last_http_status = last_http
            self.last_latency_ms = round((time.perf_counter() - t0) * 1000, 1) if primary_tried else primary_latency
            self.last_api_request_ms = primary_api_ms
            self.last_discovery_ms = disc_ms_total
            self.last_models_tried = primary_tried
            self.fallback_reason = f"{last_code}: {last_detail}"
            self.analysis_mode = "deterministic_fallback"
        return None

    def test_connection(self) -> Dict[str, Any]:
        """Executes a live lightweight Gemini generateContent ping (never exposes API keys)."""
        if not self.api_key:
            return {
                "connected": False,
                "provider": "gemini",
                "model": self.model,
                "api_key_configured": False,
                "status": "not_configured",
                "error_code": "provider_not_configured",
                "error_detail": "Gemini API key is not configured.",
                "http_status": None,
                "latency_ms": 0.0,
            }
        reply = self.synthesize_chat(
            system_prompt="Connection health probe. Reply briefly.",
            messages=[{"role": "user", "content": "Reply with OK."}],
            temperature=0.0,
            max_tokens=256,
            allow_dynamic_model_discovery=False,
        )
        connected = bool(reply and self.last_call_status == "success")
        available_models: Optional[List[str]] = None
        if not connected:
            available_models = self.list_available_models()[:15]
        return {
            "connected": connected,
            "provider": "gemini",
            "model": self.model,
            "api_key_configured": True,
            "status": "connected" if connected else "error",
            "error_code": None if connected else self.last_error_code,
            "error_detail": None if connected else self.last_error,
            "http_status": self.last_http_status,
            "latency_ms": self.last_latency_ms,
            "available_models": available_models,
        }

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
    Resolves Google Gemini configuration with strict precedence:
    1. Backend environment variables (os.environ AI_API_KEY / GEMINI_API_KEY, AI_MODEL / GEMINI_MODEL, AI_PROVIDER)
    2. Runtime Settings mutations (via admin API / tests)
    3. Persisted DB PlatformSetting table (never overriding explicit env vars)
    Uses Google Gemini exclusively whenever an API key is configured.
    """
    env_provider = os.environ.get("AI_PROVIDER", "").strip().lower()
    env_api_key = (os.environ.get("AI_API_KEY") or os.environ.get("GEMINI_API_KEY") or "").strip()
    env_model = (os.environ.get("AI_MODEL") or os.environ.get("GEMINI_MODEL") or "").strip()

    db_prov = ""
    db_model = ""
    db_key = ""
    if db is not None and hasattr(db, "query"):
        try:
            from app.models.all_models import PlatformSetting
            from app.core.security import decrypt_secret
            rows = db.query(PlatformSetting).filter(
                PlatformSetting.setting_key.in_(["ai_provider", "ai_model", "ai_api_key"])
            ).all()
            kv = {r.setting_key: r for r in rows}
            if kv.get("ai_provider") and kv["ai_provider"].setting_value:
                db_prov = kv["ai_provider"].setting_value.lower().strip()
            if kv.get("ai_model") and kv["ai_model"].setting_value:
                db_model = kv["ai_model"].setting_value.strip()
            if kv.get("ai_api_key") and kv["ai_api_key"].setting_value:
                db_key = (decrypt_secret(kv["ai_api_key"].setting_value) or "").strip()
        except Exception:
            pass

    runtime_key = (settings.AI_API_KEY or "").strip()
    runtime_prov = (settings.AI_PROVIDER or "gemini").lower().strip()
    runtime_model = (settings.AI_MODEL or "").strip()

    # Resolve API key: environment takes highest priority over DB/defaults
    if env_api_key:
        api_key = env_api_key
        config_source = "environment"
    elif runtime_key:
        api_key = runtime_key
        config_source = "runtime_memory" if not db_key else "database"
    elif db_key:
        api_key = db_key
        config_source = "database"
    else:
        api_key = ""
        config_source = "unset"

    # Resolve Model: explicit env var ALWAYS wins over stale DB values
    if env_model:
        model = env_model
    elif runtime_model and runtime_model != "all-MiniLM-L6-v2":
        model = runtime_model
    elif db_model:
        model = db_model
    else:
        model = runtime_model or "gemini-2.5-flash"

    # Enforce Google Gemini exclusively (never allow demo default to suppress an active key)
    if api_key and len(api_key) > 5:
        provider = "gemini"
        if not model or model in ("local-minilm-v2", "all-MiniLM-L6-v2"):
            model = "gemini-2.5-flash"
    else:
        raw_prov = env_provider or db_prov or runtime_prov
        provider = "demo" if raw_prov in ("demo", "deterministic_local", "disabled", "") else "gemini"

    return {
        "provider": provider,
        "api_key": api_key,
        "model": model,
        "config_source": config_source,
    }


def get_ai_engine(db: Optional[Any] = None) -> BaseLLMProvider:
    cfg = resolve_ai_configuration(db)
    api_key = cfg["api_key"]
    model = cfg["model"]

    if api_key and len(api_key) > 5:
        return GeminiProvider(api_key=api_key, model=model)

    # Default to DeterministicLocalExtractor when no Gemini key is configured
    det = DeterministicLocalExtractor()
    det.last_error_code = "provider_not_configured"
    det.last_error = "No Gemini API key configured in AI_API_KEY or GEMINI_API_KEY."
    return det

