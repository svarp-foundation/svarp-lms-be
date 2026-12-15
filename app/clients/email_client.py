"""
HTTP client for Portal Email microservice (Email & OTP verification) for svarp-lms.
Authenticates with X-API-KEY & X-API-SECRET headers.
"""
import os
import logging
from typing import Optional, Dict, Any
import httpx
from dotenv import load_dotenv
from app.clients.user_portal_client import ServiceError

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(BASE_DIR, ".env"))

logger = logging.getLogger("svarp-lms-email-portal")

EMAIL_TIMEOUT = httpx.Timeout(timeout=15.0, connect=5.0)


class EmailClient:
    def __init__(self):
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def base_url(self) -> str:
        return os.getenv("EMAIL_SERVICE_URL", "http://127.0.0.1:5005/api/v1").rstrip("/")

    @property
    def api_key(self) -> str:
        return os.getenv("EMAIL_SERVICE_API_KEY", "")

    @property
    def api_secret(self) -> str:
        return os.getenv("EMAIL_SERVICE_API_SECRET", "")

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=EMAIL_TIMEOUT,
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10,
                    keepalive_expiry=30,
                ),
            )
        return self._client

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-API-KEY"] = self.api_key
        if self.api_secret:
            headers["X-API-SECRET"] = self.api_secret
        return headers

    async def _post(self, endpoint: str, json: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        client = await self._get_client()
        try:
            response = await client.post(url, headers=self._headers(), json=json)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            logger.error(f"[email-service] Connection failed: {endpoint}")
            raise ServiceError(503, "Email service is unavailable")
        except (httpx.ReadTimeout, httpx.TimeoutException):
            logger.error(f"[email-service] Timeout: {endpoint}")
            raise ServiceError(504, "Email service timed out")
        except httpx.RequestError as exc:
            logger.error(f"[email-service] Request error: {endpoint} - {exc}")
            raise ServiceError(502, f"Email service error: {exc}")

        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except Exception:
                detail = response.text
            raise ServiceError(response.status_code, str(detail))

        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    async def generate_otp(
        self,
        identifier: str,
        purpose: str = "login",
        app_name: str = "SVARP Global Academy",
        template_slug: str = "otp-verification",
    ) -> Dict[str, Any]:
        """Request OTP code generation & email dispatch."""
        payload = {
            "identifier": identifier,
            "purpose": purpose,
            "app_name": app_name,
            "template_slug": template_slug,
        }
        return await self._post("otp/generate", json=payload)

    async def verify_otp(
        self,
        identifier: str,
        otp_code: str,
        purpose: str = "login",
    ) -> Dict[str, Any]:
        """Validate 6-digit numeric OTP code."""
        payload = {
            "identifier": identifier,
            "otp_code": otp_code,
            "purpose": purpose,
        }
        return await self._post("otp/verify", json=payload)

    async def send_templated_email(
        self,
        template_slug: str,
        to_email: str,
        variables: Dict[str, Any],
        to_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatch email using pre-built HTML template."""
        payload: Dict[str, Any] = {
            "template_slug": template_slug,
            "to_email": to_email,
            "variables": variables,
        }
        if to_name:
            payload["to_name"] = to_name
        return await self._post("send", json=payload)

    async def send_raw_email(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        to_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Dispatch freeform HTML email."""
        payload: Dict[str, Any] = {
            "to_email": to_email,
            "subject": subject,
            "html_body": html_body,
        }
        if to_name:
            payload["to_name"] = to_name
        return await self._post("send/raw", json=payload)


email_client = EmailClient()
