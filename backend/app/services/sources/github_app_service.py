import base64
from datetime import datetime, timedelta, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

from cryptography.hazmat.primitives import serialization
import httpx
import jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret, generate_secure_random_token
from app.models.all_models import (
    AuditLog,
    CommitRecord,
    Document,
    DocumentChunk,
    GitHubAppInstallation,
    GitHubOAuthState,
    PullRequestRecord,
    SourceConnection,
)
from app.services.vector_store.chroma_service import vector_store

logger = logging.getLogger("continuum.github_app")

GITHUB_API_BASE = "https://api.github.com"
_TOKEN_REFRESH_BUFFER_SECONDS = 120
_OAUTH_STATE_TTL_MINUTES = 15


class GitHubAppError(Exception):
    """Structured error raised during GitHub App configuration, OAuth/install, or token operations."""

    def __init__(self, detail: str, status_code: int = 400, error_code: str = "github_app_error"):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code
        self.error_code = error_code


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _load_private_key(raw_key: str) -> Tuple[Optional[Any], str]:
    """
    Normalizes and loads an RSA private key from common environment variable formats
    (multi-line PEM, escaped \\n/\\r\\n, space-flattened PEM, base64-encoded PEM, or raw DER base64)
    without ever exposing key material in diagnostics.
    """
    cleaned = (raw_key or "").strip()
    for _ in range(3):
        if len(cleaned) >= 2 and (
            (cleaned.startswith('"') and cleaned.endswith('"'))
            or (cleaned.startswith("'") and cleaned.endswith("'"))
        ):
            cleaned = cleaned[1:-1].strip()
        else:
            break

    if not cleaned:
        return None, "missing"

    cleaned = (
        cleaned.replace("\\\\r\\\\n", "\n")
        .replace("\\\\n", "\n")
        .replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\r", "\n")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .strip()
    )

    if "PUBLIC KEY" in cleaned and "PRIVATE KEY" not in cleaned:
        return None, "public_key_provided"

    if "BEGIN " not in cleaned:
        compact = re.sub(r"\s+", "", cleaned)
        try:
            raw_bytes = base64.b64decode(compact, validate=True)
            try:
                text = raw_bytes.decode("utf-8").strip()
                if "BEGIN " in text:
                    cleaned = (
                        text.replace("\\r\\n", "\n")
                        .replace("\\n", "\n")
                        .replace("\r\n", "\n")
                        .replace("\r", "\n")
                        .strip()
                    )
            except UnicodeDecodeError:
                pass
            if "BEGIN " not in cleaned:
                try:
                    key_obj = serialization.load_der_private_key(raw_bytes, password=None)
                    return key_obj, "ok"
                except Exception:
                    pass
        except Exception:
            pass

    m = re.search(
        r"-----BEGIN ([A-Z0-9 ]+)-----\s*([A-Za-z0-9+/=\s]+?)\s*-----END \1-----",
        cleaned,
    )
    if m:
        label = m.group(1).strip()
        if "PUBLIC KEY" in label and "PRIVATE KEY" not in label:
            return None, "public_key_provided"
        b64_body = re.sub(r"\s+", "", m.group(2))
        wrapped = "\n".join(b64_body[i : i + 64] for i in range(0, len(b64_body), 64))
        canonical_pem = f"-----BEGIN {label}-----\n{wrapped}\n-----END {label}-----\n"
        try:
            key_obj = serialization.load_pem_private_key(canonical_pem.encode("utf-8"), password=None)
            return key_obj, "ok"
        except Exception:
            return None, "non_pem_or_malformed"

    return None, "non_pem_or_malformed"


def _normalize_private_key(raw_key: str) -> str:
    key_obj, _ = _load_private_key(raw_key)
    if key_obj is not None:
        return key_obj.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")
    cleaned = (raw_key or "").strip()
    if (cleaned.startswith('"') and cleaned.endswith('"')) or (cleaned.startswith("'") and cleaned.endswith("'")):
        cleaned = cleaned[1:-1].strip()
    return cleaned.replace("\\r\\n", "\n").replace("\\n", "\n").strip()


def _parse_github_iso(ts_str: Optional[str]) -> Optional[datetime]:
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except Exception:
        return None


class GitHubAppService:
    """
    Production GitHub App service:
    - Generates short-lived RS256 App JWTs signed by GITHUB_APP_PRIVATE_KEY
    - Manages CSRF-protected GitHub App installation state tokens
    - Exchanges & auto-renews short-lived installation access tokens (encrypted at rest)
    - Lists authorized repositories across personal & organization installations
    - Handles installation suspension, permission revocation, and data retention policies
    """

    def get_config_status(self) -> Dict[str, Any]:
        app_id = (settings.GITHUB_APP_ID or "").strip()
        app_slug = (settings.GITHUB_APP_SLUG or "").strip()
        raw_private_key = (settings.GITHUB_APP_PRIVATE_KEY or "").strip()
        key_obj, key_diagnostic = _load_private_key(raw_private_key)
        webhook_secret = (settings.GITHUB_WEBHOOK_SECRET or "").strip()
        client_id = (settings.GITHUB_APP_CLIENT_ID or "").strip()
        client_secret = (settings.GITHUB_APP_CLIENT_SECRET or "").strip()

        configured = bool(app_id and app_slug and raw_private_key)
        jwt_signing_ready = bool(app_id and key_obj is not None)
        return {
            "configured": configured,
            "jwt_signing_ready": jwt_signing_ready,
            "key_diagnostic": key_diagnostic,
            "app_id": app_id or None,
            "app_slug": app_slug or None,
            "webhook_secret_configured": bool(webhook_secret),
            "oauth_user_verification_configured": bool(client_id and client_secret),
            "install_url_base": f"https://github.com/apps/{app_slug}/installations/new" if app_slug else None,
            "manage_url_base": f"https://github.com/apps/{app_slug}" if app_slug else None,
            "missing_fields": [
                name
                for name, val in (
                    ("GITHUB_APP_ID", app_id),
                    ("GITHUB_APP_SLUG", app_slug),
                    ("GITHUB_APP_PRIVATE_KEY", raw_private_key),
                )
                if not val
            ],
        }

    def create_app_jwt(self) -> str:
        app_id = (settings.GITHUB_APP_ID or "").strip()
        raw_private_key = (settings.GITHUB_APP_PRIVATE_KEY or "").strip()
        if not app_id or not raw_private_key:
            raise GitHubAppError(
                "GitHub App credentials are not configured on the backend (GITHUB_APP_ID / GITHUB_APP_PRIVATE_KEY).",
                status_code=503,
                error_code="github_app_not_configured",
            )
        key_obj, key_diagnostic = _load_private_key(raw_private_key)
        if key_obj is None:
            hint = (
                "A public key was provided instead of the GitHub App private key."
                if key_diagnostic == "public_key_provided"
                else "GITHUB_APP_PRIVATE_KEY must be the full RSA .pem private key generated under GitHub App -> General -> Private keys (beginning with -----BEGIN RSA PRIVATE KEY-----)."
            )
            raise GitHubAppError(
                f"Failed to load GitHub App private key ({key_diagnostic}). {hint}",
                status_code=503,
                error_code="github_app_invalid_private_key",
            )
        now = int(_utc_now().timestamp())
        payload = {
            "iat": now - 60,
            "exp": now + 540,  # 9 minutes (GitHub maximum is 10 minutes)
            "iss": str(app_id),
        }
        try:
            token = jwt.encode(payload, key_obj, algorithm="RS256")
            if isinstance(token, bytes):
                token = token.decode("utf-8")
            return token
        except Exception as exc:
            raise GitHubAppError(
                f"Failed to sign GitHub App JWT ({type(exc).__name__}). Verify GITHUB_APP_PRIVATE_KEY is a valid RSA PEM key.",
                status_code=500,
                error_code="github_app_invalid_private_key",
            ) from exc

    def _app_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.create_app_jwt()}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "Continuum-AI-GitHub-App",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def build_install_redirect(
        self,
        db: Session,
        *,
        user_id: int,
        project_id: Optional[int] = None,
        redirect_path: str = "/sources",
        mode: str = "auto",
    ) -> Dict[str, Any]:
        cfg = self.get_config_status()
        if not cfg["configured"]:
            raise GitHubAppError(
                f"GitHub App onboarding is not configured yet (missing: {', '.join(cfg['missing_fields'])}).",
                status_code=503,
                error_code="github_app_not_configured",
            )
        if not cfg.get("jwt_signing_ready"):
            raise GitHubAppError(
                f"GitHub App private key is invalid ({cfg.get('key_diagnostic')}). Update GITHUB_APP_PRIVATE_KEY on the backend with the full .pem private key from GitHub App settings before installing.",
                status_code=503,
                error_code="github_app_invalid_private_key",
            )

        requested_mode = (mode or "auto").strip().lower()
        client_id = (settings.GITHUB_APP_CLIENT_ID or "").strip()
        client_secret = (settings.GITHUB_APP_CLIENT_SECRET or "").strip()
        oauth_ready = bool(client_id and client_secret)
        if requested_mode == "oauth" and not oauth_ready:
            raise GitHubAppError(
                "GitHub user authorization fallback requires GITHUB_APP_CLIENT_ID and GITHUB_APP_CLIENT_SECRET on the backend.",
                status_code=503,
                error_code="github_oauth_not_configured",
            )

        safe_path = redirect_path if (redirect_path or "").startswith("/") else "/sources"
        state_token = generate_secure_random_token(32)
        expires_at = _utc_now() + timedelta(minutes=_OAUTH_STATE_TTL_MINUTES)

        state_row = GitHubOAuthState(
            state_token=state_token,
            user_id=user_id,
            project_id=project_id,
            redirect_path=safe_path[:255],
            expires_at=expires_at,
        )
        db.add(state_row)
        db.commit()

        params = urlencode({"state": state_token})
        app_install_url = f"https://github.com/apps/{cfg['app_slug']}/installations/new?{params}"

        oauth_authorize_url: Optional[str] = None
        if oauth_ready:
            oauth_params: Dict[str, str] = {
                "client_id": client_id,
                "state": state_token,
            }
            cb_url = (settings.GITHUB_APP_CALLBACK_URL or "").strip()
            if cb_url:
                oauth_params["redirect_uri"] = cb_url
            oauth_authorize_url = f"https://github.com/login/oauth/authorize?{urlencode(oauth_params)}"

        chosen_url = oauth_authorize_url if (requested_mode == "oauth" and oauth_authorize_url) else app_install_url
        return {
            "install_url": chosen_url,
            "app_install_url": app_install_url,
            "oauth_authorize_url": oauth_authorize_url,
            "flow": "oauth" if (requested_mode == "oauth" and oauth_authorize_url) else "install",
            "state": state_token,
            "expires_at": expires_at.isoformat(),
            "app_slug": cfg["app_slug"],
        }

    def _exchange_user_oauth_installations(self, code: str) -> List[Dict[str, Any]]:
        client_id = (settings.GITHUB_APP_CLIENT_ID or "").strip()
        client_secret = (settings.GITHUB_APP_CLIENT_SECRET or "").strip()
        if not client_id or not client_secret:
            raise GitHubAppError(
                "GitHub user authorization requires GITHUB_APP_CLIENT_ID and GITHUB_APP_CLIENT_SECRET on the backend.",
                status_code=503,
                error_code="github_oauth_not_configured",
            )
        if not code or not code.strip():
            raise GitHubAppError("Missing GitHub authorization code.", status_code=400, error_code="missing_code")

        with httpx.Client(timeout=15.0) as client:
            tok_res = client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json", "User-Agent": "Continuum-AI-GitHub-App"},
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code.strip(),
                },
            )
            if tok_res.status_code != 200:
                raise GitHubAppError(
                    "GitHub user authorization verification failed.",
                    status_code=401,
                    error_code="github_oauth_exchange_failed",
                )
            user_tok = (tok_res.json() or {}).get("access_token")
            if not user_tok:
                raise GitHubAppError(
                    "GitHub user authorization did not return an access token.",
                    status_code=401,
                    error_code="github_oauth_missing_token",
                )

            all_installations: List[Dict[str, Any]] = []
            for page_num in range(1, 4):
                inst_res = client.get(
                    f"{GITHUB_API_BASE}/user/installations?per_page=100&page={page_num}",
                    headers={
                        "Authorization": f"Bearer {user_tok}",
                        "Accept": "application/vnd.github+json",
                        "User-Agent": "Continuum-AI-GitHub-App",
                    },
                )
                if inst_res.status_code != 200:
                    raise GitHubAppError(
                        "Unable to verify user access to GitHub App installations.",
                        status_code=403,
                        error_code="github_oauth_installation_check_failed",
                    )
                batch = (inst_res.json() or {}).get("installations") or []
                all_installations.extend(batch)
                if len(batch) < 100:
                    break
            return all_installations

    def _verify_user_oauth_installation_access(
        self,
        code: str,
        target_installation_id: int,
    ) -> None:
        client_id = (settings.GITHUB_APP_CLIENT_ID or "").strip()
        client_secret = (settings.GITHUB_APP_CLIENT_SECRET or "").strip()
        if not client_id or not client_secret or not code:
            return
        installations = self._exchange_user_oauth_installations(code)
        allowed_ids = {int(item.get("id")) for item in installations if item.get("id") is not None}
        if int(target_installation_id) not in allowed_ids:
            raise GitHubAppError(
                "Authenticated GitHub account does not have access to this installation.",
                status_code=403,
                error_code="github_installation_ownership_mismatch",
            )

    def _upsert_verified_installation(
        self,
        db: Session,
        *,
        user_id: int,
        installation_id: int,
        project_id: Optional[int],
        setup_action: Optional[str],
    ) -> GitHubAppInstallation:
        # Prevent cross-tenant hijacking if another active Continuum user already owns this installation ID
        existing = (
            db.query(GitHubAppInstallation)
            .filter(GitHubAppInstallation.installation_id == int(installation_id))
            .first()
        )
        if existing and int(existing.user_id) != int(user_id) and existing.status == "active":
            raise GitHubAppError(
                "This GitHub App installation is already connected to another user account.",
                status_code=403,
                error_code="installation_owned_by_another_user",
            )

        # Fetch authoritative installation metadata from GitHub using App JWT
        with httpx.Client(timeout=15.0) as client:
            inst_res = client.get(
                f"{GITHUB_API_BASE}/app/installations/{int(installation_id)}",
                headers=self._app_headers(),
            )
        if inst_res.status_code == 404:
            raise GitHubAppError(
                f"GitHub App installation {installation_id} was not found or was uninstalled.",
                status_code=404,
                error_code="installation_not_found",
            )
        if inst_res.status_code >= 400:
            raise GitHubAppError(
                f"GitHub API rejected installation verification (HTTP {inst_res.status_code}).",
                status_code=502,
                error_code="github_installation_lookup_failed",
            )
        inst_data = inst_res.json() or {}
        account = inst_data.get("account") or {}
        account_login = str(account.get("login") or f"installation-{installation_id}")[:150]
        account_type = str(account.get("type") or "User")[:40]
        avatar_url = (account.get("avatar_url") or "")[:500] or None
        repo_selection = str(inst_data.get("repository_selection") or "selected")[:40]
        permissions = inst_data.get("permissions") or {}
        suspended = inst_data.get("suspended_at") is not None

        if not existing:
            existing = GitHubAppInstallation(
                user_id=user_id,
                installation_id=int(installation_id),
                account_login=account_login,
                account_type=account_type,
                account_avatar_url=avatar_url,
                repository_selection=repo_selection,
                permissions_json=permissions,
                status="suspended" if suspended else "active",
            )
            db.add(existing)
            db.flush()
        else:
            existing.user_id = user_id
            existing.account_login = account_login
            existing.account_type = account_type
            existing.account_avatar_url = avatar_url
            existing.repository_selection = repo_selection
            existing.permissions_json = permissions
            existing.status = "suspended" if suspended else "active"
            db.flush()

        # Mint initial short-lived installation token and cache initial repo list (best-effort if not suspended)
        if not suspended:
            try:
                self.get_installation_access_token(db, existing, force_refresh=True)
                self.list_installation_repositories(db, existing, refresh=True, page=1, per_page=50)
            except Exception as exc:
                logger.warning("Initial repo list refresh notice for installation %s: %s", installation_id, type(exc).__name__)

        db.add(
            AuditLog(
                user_id=user_id,
                project_id=project_id,
                action="GITHUB_APP_CONNECTED",
                details=(
                    f"Connected GitHub App installation #{installation_id} "
                    f"({account_type}: {account_login}, selection={repo_selection}, setup_action={setup_action or 'install'})."
                ),
            )
        )
        db.commit()
        db.refresh(existing)
        return existing

    def complete_installation_callback(
        self,
        db: Session,
        *,
        user_id: int,
        installation_id: Optional[int] = None,
        state_token: str = "",
        setup_action: Optional[str] = None,
        code: Optional[str] = None,
    ) -> Tuple[GitHubAppInstallation, Optional[int], List[GitHubAppInstallation]]:
        if not state_token or not state_token.strip():
            raise GitHubAppError("Missing authorization state token.", status_code=400, error_code="missing_state")

        state_row = (
            db.query(GitHubOAuthState)
            .filter(GitHubOAuthState.state_token == state_token.strip())
            .first()
        )
        if not state_row:
            raise GitHubAppError("Invalid GitHub authorization state token.", status_code=403, error_code="invalid_state")
        if state_row.used_at is not None:
            raise GitHubAppError("GitHub authorization state token has already been used.", status_code=403, error_code="replayed_state")
        exp = _ensure_aware_utc(state_row.expires_at)
        if exp is None or exp < _utc_now():
            raise GitHubAppError("GitHub authorization state token has expired. Please start again.", status_code=403, error_code="expired_state")
        if int(state_row.user_id) != int(user_id):
            raise GitHubAppError(
                "Cross-user GitHub authorization callback rejected (CSRF/tenant check failed).",
                status_code=403,
                error_code="csrf_user_mismatch",
            )

        state_row.used_at = _utc_now()

        if installation_id is not None:
            if code:
                self._verify_user_oauth_installation_access(code, int(installation_id))
            inst = self._upsert_verified_installation(
                db,
                user_id=user_id,
                installation_id=int(installation_id),
                project_id=state_row.project_id,
                setup_action=setup_action,
            )
            return inst, state_row.project_id, [inst]

        # No installation_id provided (e.g. GitHub User OAuth / already-installed app linking flow)
        if not code:
            raise GitHubAppError(
                "Missing installation_id and GitHub authorization code.",
                status_code=400,
                error_code="missing_installation_and_code",
            )
        user_installations = self._exchange_user_oauth_installations(code)
        configured_app_id = (settings.GITHUB_APP_ID or "").strip()
        candidate_ids: List[int] = []
        for item in user_installations:
            item_id = item.get("id")
            if item_id is None:
                continue
            item_app_id = item.get("app_id")
            if configured_app_id and item_app_id is not None and str(item_app_id) != configured_app_id:
                continue
            candidate_ids.append(int(item_id))

        if not candidate_ids:
            raise GitHubAppError(
                "No existing installation of this GitHub App was found on your authorized GitHub account. Use Connect GitHub to install it and select repositories.",
                status_code=404,
                error_code="no_github_app_installations",
            )

        linked: List[GitHubAppInstallation] = []
        for cid in candidate_ids:
            inst = self._upsert_verified_installation(
                db,
                user_id=user_id,
                installation_id=cid,
                project_id=state_row.project_id,
                setup_action=setup_action or "oauth_link",
            )
            linked.append(inst)

        return linked[0], state_row.project_id, linked

    def get_installation_access_token(
        self,
        db: Session,
        installation: GitHubAppInstallation,
        *,
        force_refresh: bool = False,
    ) -> str:
        if installation.status in ("revoked", "disconnected"):
            raise GitHubAppError(
                f"GitHub App installation '{installation.account_login}' has been {installation.status}. Reconnect GitHub to resume syncing.",
                status_code=403,
                error_code=f"installation_{installation.status}",
            )
        if installation.status == "suspended":
            raise GitHubAppError(
                f"GitHub App installation '{installation.account_login}' is currently suspended on GitHub.",
                status_code=403,
                error_code="installation_suspended",
            )

        now = _utc_now()
        exp = _ensure_aware_utc(installation.token_expires_at)
        if not force_refresh and installation.encrypted_access_token and exp and exp > (now + timedelta(seconds=_TOKEN_REFRESH_BUFFER_SECONDS)):
            cached = decrypt_secret(installation.encrypted_access_token)
            if cached:
                return cached

        with httpx.Client(timeout=15.0) as client:
            res = client.post(
                f"{GITHUB_API_BASE}/app/installations/{installation.installation_id}/access_tokens",
                headers=self._app_headers(),
            )

        if res.status_code in (404, 410):
            self.handle_revocation(db, installation, reason="installation_deleted")
            raise GitHubAppError(
                f"GitHub App installation #{installation.installation_id} was removed or revoked on GitHub.",
                status_code=403,
                error_code="installation_revoked",
            )
        if res.status_code == 403:
            body_low = (res.text or "").lower()
            if "suspend" in body_low:
                installation.status = "suspended"
                installation.encrypted_access_token = None
                db.commit()
                raise GitHubAppError(
                    f"GitHub App installation '{installation.account_login}' is suspended on GitHub.",
                    status_code=403,
                    error_code="installation_suspended",
                )
            raise GitHubAppError(
                "GitHub rejected installation token issuance (HTTP 403).",
                status_code=403,
                error_code="installation_forbidden",
            )
        if res.status_code >= 400:
            raise GitHubAppError(
                f"Failed to generate installation access token (HTTP {res.status_code}).",
                status_code=502,
                error_code="installation_token_failed",
            )

        data = res.json() or {}
        token = str(data.get("token") or "").strip()
        if not token:
            raise GitHubAppError(
                "GitHub returned an empty installation access token.",
                status_code=502,
                error_code="empty_installation_token",
            )
        expires_at = _parse_github_iso(data.get("expires_at")) or (now + timedelta(minutes=55))
        installation.encrypted_access_token = encrypt_secret(token)
        installation.token_expires_at = expires_at
        installation.status = "active"
        if isinstance(data.get("permissions"), dict):
            installation.permissions_json = data["permissions"]
        if data.get("repository_selection"):
            installation.repository_selection = str(data["repository_selection"])[:40]
        db.commit()
        return token

    def list_installation_repositories(
        self,
        db: Session,
        installation: GitHubAppInstallation,
        *,
        refresh: bool = True,
        page: int = 1,
        per_page: int = 50,
    ) -> Dict[str, Any]:
        if not refresh and installation.selected_repos_json:
            cached = list(installation.selected_repos_json or [])
            return {
                "installation_id": installation.installation_id,
                "account_login": installation.account_login,
                "account_type": installation.account_type,
                "repository_selection": installation.repository_selection,
                "repositories": cached,
                "total_count": len(cached),
                "from_cache": True,
            }

        token = self.get_installation_access_token(db, installation)
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "Continuum-AI-GitHub-App",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        repos_out: List[Dict[str, Any]] = []
        total_count = 0
        rate_remaining: Optional[int] = None

        with httpx.Client(timeout=15.0) as client:
            curr_page = max(1, int(page))
            max_pages = 3 if page == 1 else 1
            for _ in range(max_pages):
                res = client.get(
                    f"{GITHUB_API_BASE}/installation/repositories?per_page={min(max(per_page, 1), 100)}&page={curr_page}",
                    headers=headers,
                )
                if res.status_code == 401:
                    token = self.get_installation_access_token(db, installation, force_refresh=True)
                    headers["Authorization"] = f"Bearer {token}"
                    res = client.get(
                        f"{GITHUB_API_BASE}/installation/repositories?per_page={min(max(per_page, 1), 100)}&page={curr_page}",
                        headers=headers,
                    )
                if res.status_code == 403 or res.status_code == 429:
                    rem = res.headers.get("X-RateLimit-Remaining")
                    if rem == "0" or res.status_code == 429:
                        raise GitHubAppError(
                            "GitHub API rate limit reached while listing installation repositories.",
                            status_code=429,
                            error_code="rate_limited",
                        )
                    raise GitHubAppError(
                        "GitHub installation does not have permission to list repositories.",
                        status_code=403,
                        error_code="repo_list_forbidden",
                    )
                if res.status_code >= 400:
                    raise GitHubAppError(
                        f"Failed to list repositories for installation (HTTP {res.status_code}).",
                        status_code=502,
                        error_code="repo_list_failed",
                    )
                rem_hdr = res.headers.get("X-RateLimit-Remaining")
                if rem_hdr and rem_hdr.isdigit():
                    rate_remaining = int(rem_hdr)
                payload = res.json() or {}
                total_count = int(payload.get("total_count") or len(payload.get("repositories") or []))
                batch = payload.get("repositories") or []
                for r in batch:
                    full_name = str(r.get("full_name") or "").strip()
                    if not full_name:
                        continue
                    repos_out.append({
                        "id": r.get("id"),
                        "name": r.get("name"),
                        "full_name": full_name,
                        "owner": (r.get("owner") or {}).get("login") or full_name.split("/", 1)[0],
                        "private": bool(r.get("private")),
                        "default_branch": r.get("default_branch") or "main",
                        "html_url": r.get("html_url") or f"https://github.com/{full_name}",
                        "description": (r.get("description") or "")[:240],
                        "language": r.get("language"),
                        "updated_at": r.get("updated_at"),
                        "permissions": r.get("permissions") or {},
                    })
                if len(repos_out) >= total_count or len(batch) < min(max(per_page, 1), 100):
                    break
                curr_page += 1

        installation.selected_repos_json = repos_out[:250]
        db.commit()
        return {
            "installation_id": installation.installation_id,
            "account_login": installation.account_login,
            "account_type": installation.account_type,
            "repository_selection": installation.repository_selection,
            "repositories": repos_out,
            "total_count": total_count or len(repos_out),
            "rate_limit_remaining": rate_remaining,
            "from_cache": False,
        }

    def verify_repo_in_installation(
        self,
        db: Session,
        installation: GitHubAppInstallation,
        owner: str,
        repo: str,
    ) -> Dict[str, Any]:
        """Confirms a repository is strictly accessible to this authorized installation."""
        target_full = f"{owner}/{repo}".lower()
        cached = installation.selected_repos_json or []
        for entry in cached:
            if str(entry.get("full_name") or "").lower() == target_full:
                return entry

        # Refresh accessible repo list from GitHub to prevent stale cache false negatives or spoofed access
        refreshed = self.list_installation_repositories(db, installation, refresh=True, page=1, per_page=100)
        for entry in refreshed.get("repositories") or []:
            if str(entry.get("full_name") or "").lower() == target_full:
                return entry

        # Direct check via installation token (for orgs with >100 repos)
        token = self.get_installation_access_token(db, installation)
        with httpx.Client(timeout=15.0) as client:
            res = client.get(
                f"{GITHUB_API_BASE}/repos/{owner}/{repo}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "Continuum-AI-GitHub-App",
                },
            )
        if res.status_code == 200:
            r = res.json() or {}
            return {
                "id": r.get("id"),
                "name": r.get("name") or repo,
                "full_name": r.get("full_name") or f"{owner}/{repo}",
                "owner": (r.get("owner") or {}).get("login") or owner,
                "private": bool(r.get("private")),
                "default_branch": r.get("default_branch") or "main",
                "html_url": r.get("html_url") or f"https://github.com/{owner}/{repo}",
            }
        raise GitHubAppError(
            f"Repository '{owner}/{repo}' is not accessible under GitHub App installation '{installation.account_login}'.",
            status_code=403,
            error_code="repo_not_in_installation",
        )

    def _apply_retention_policy_on_connection(
        self,
        db: Session,
        conn: SourceConnection,
        reason: str,
    ) -> None:
        conn.sync_status = "access_revoked"
        meta = dict(conn.metadata_json or {})
        meta["access_revoked_reason"] = reason
        meta["access_revoked_at"] = _utc_now().isoformat()
        meta["last_error"] = f"GitHub App repository access revoked ({reason})."
        conn.metadata_json = meta

        if getattr(conn, "retention_policy", "preserve_snapshots") == "purge_on_revoke":
            repo_name = (conn.connection_name or "").strip()
            other_gh_conns = (
                db.query(SourceConnection)
                .filter(
                    SourceConnection.project_id == conn.project_id,
                    SourceConnection.source_type == "github",
                    SourceConnection.id != conn.id,
                )
                .count()
            )
            if other_gh_conns == 0 or not repo_name:
                gh_docs = (
                    db.query(Document)
                    .filter(Document.project_id == conn.project_id, Document.storage_path.like("github://%"))
                    .all()
                )
            else:
                # Scope purged GitHub documents to paths known to belong to this connection
                repo_paths = {f"github://{p}"[:500] for p in ((conn.metadata_json or {}).get("tree_paths") or []) if p}
                gh_docs = (
                    db.query(Document)
                    .filter(
                        Document.project_id == conn.project_id,
                        Document.storage_path.in_(list(repo_paths)),
                    )
                    .all()
                    if repo_paths
                    else []
                )
            doc_ids = [d.id for d in gh_docs]
            for did in doc_ids:
                try:
                    vector_store.delete_document_chunks(conn.project_id, did)
                except Exception:
                    pass
            if doc_ids:
                db.query(DocumentChunk).filter(DocumentChunk.document_id.in_(doc_ids)).delete(synchronize_session=False)
                db.query(Document).filter(Document.id.in_(doc_ids)).delete(synchronize_session=False)

            if other_gh_conns == 0 or not repo_name:
                db.query(CommitRecord).filter(CommitRecord.project_id == conn.project_id).delete(synchronize_session=False)
                db.query(PullRequestRecord).filter(PullRequestRecord.project_id == conn.project_id).delete(synchronize_session=False)
            else:
                repo_url_prefix = f"https://github.com/{repo_name}/%"
                db.query(CommitRecord).filter(
                    CommitRecord.project_id == conn.project_id,
                    CommitRecord.source_url.like(repo_url_prefix),
                ).delete(synchronize_session=False)
                db.query(PullRequestRecord).filter(
                    PullRequestRecord.project_id == conn.project_id,
                    PullRequestRecord.source_url.like(repo_url_prefix),
                ).delete(synchronize_session=False)

            meta["retention_action"] = "purged_synced_repo_artifacts"
            conn.metadata_json = meta
            logger.info("Purged repo artifacts on revoke for project_id=%s repo=%s", conn.project_id, repo_name)

        db.add(
            AuditLog(
                project_id=conn.project_id,
                action="GITHUB_ACCESS_REVOKED",
                details=f"GitHub App access revoked for '{conn.connection_name}' ({reason}; retention={conn.retention_policy}).",
            )
        )

    def handle_revocation(
        self,
        db: Session,
        installation: GitHubAppInstallation,
        *,
        removed_repos: Optional[List[str]] = None,
        reason: str = "installation_revoked",
    ) -> int:
        affected = 0
        if removed_repos is None:
            installation.status = "suspended" if reason == "suspended" else "revoked"
            installation.encrypted_access_token = None
            installation.token_expires_at = None
            conns = (
                db.query(SourceConnection)
                .filter(SourceConnection.installation_id == installation.id)
                .all()
            )
            for conn in conns:
                self._apply_retention_policy_on_connection(db, conn, reason)
                affected += 1
        else:
            removed_low = {str(r).strip().lower() for r in removed_repos if r}
            existing_repos = list(installation.selected_repos_json or [])
            installation.selected_repos_json = [
                r for r in existing_repos if str(r.get("full_name") or "").lower() not in removed_low
            ]
            conns = (
                db.query(SourceConnection)
                .filter(SourceConnection.installation_id == installation.id)
                .all()
            )
            for conn in conns:
                if (conn.connection_name or "").lower() in removed_low:
                    self._apply_retention_policy_on_connection(db, conn, reason)
                    affected += 1

        installation.last_webhook_at = _utc_now()
        db.commit()
        return affected

    def disconnect_installation(
        self,
        db: Session,
        *,
        user_id: int,
        installation_db_id: int,
    ) -> Dict[str, Any]:
        inst = (
            db.query(GitHubAppInstallation)
            .filter(
                GitHubAppInstallation.id == installation_db_id,
                GitHubAppInstallation.user_id == user_id,
            )
            .first()
        )
        if not inst:
            raise GitHubAppError("GitHub App installation not found for your account.", status_code=404, error_code="not_found")

        conns = (
            db.query(SourceConnection)
            .filter(SourceConnection.installation_id == inst.id)
            .all()
        )
        for conn in conns:
            self._apply_retention_policy_on_connection(db, conn, "disconnected_by_user")
            conn.installation_id = None

        inst.status = "disconnected"
        inst.encrypted_access_token = None
        inst.token_expires_at = None
        db.add(
            AuditLog(
                user_id=user_id,
                action="GITHUB_APP_DISCONNECTED",
                details=f"Disconnected GitHub App installation #{inst.installation_id} ({inst.account_login}).",
            )
        )
        db.commit()
        return {"status": "disconnected", "installation_id": inst.installation_id, "account_login": inst.account_login}


github_app_service = GitHubAppService()
