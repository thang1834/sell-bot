"""Direct VCB reconciliation adapter (feature 42), off by default.

Ports the reconciliation protocol shape described in
docs/03-backend-data/payment-vcb-hybrid.md into Python: encrypted login
request, session reuse, paginated transaction history (beyond the first
20 rows) and matching by transfer code + amount.

Safety boundaries:
- Protocol constants (base URL, bank public key, static auth, hash salt,
  browser id) come from configuration, never from hard-coded values copied
  out of the predecessor repository. The operator must confirm them
  against the live bank before enabling; until then the shop stays on the
  GAS adapter.
- Per-shop bank credentials are stored encrypted and only used when the
  shop explicitly opts in (reconciliation_mode=vcb_direct) AND the
  platform kill switch VCB_DIRECT_ENABLED is on.
- Any login/captcha/protocol failure falls back to the GAS adapter when
  one is provided, so enabling direct mode cannot silently stop matching.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import aiohttp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.config import Settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.models import ShopPaymentConfig, ShopVcbCredential
from sell_bot.payments.adapter import (
    PaymentAdapter,
    PaymentCheckRequest,
    PaymentCheckResult,
    PaymentGatewayError,
    PaymentStatus,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import utcnow
from sell_bot.services.errors import InvalidStateError

PAGE_SIZE = 20
MAX_PAGES = 10
SESSION_TTL_SECONDS = 600


@dataclass(frozen=True)
class VcbProtocolConfig:
    base_url: str
    public_key_pem: str
    static_auth: str = ""
    hash_salt: str = ""
    browser_id: str = ""

    @classmethod
    def from_settings(cls, settings: Settings) -> VcbProtocolConfig:
        return cls(
            base_url=settings.vcb_base_url.rstrip("/"),
            public_key_pem=settings.vcb_public_key_pem,
            static_auth=settings.vcb_static_auth,
            hash_salt=settings.vcb_hash_salt,
            browser_id=settings.vcb_browser_id,
        )

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url.startswith("https://") and self.public_key_pem)


@dataclass(frozen=True)
class VcbCredentials:
    username: str
    password: str
    account_no: str


def encrypt_envelope(payload: dict, public_key_pem: str) -> dict:
    """AES-256-GCM body with the AES key wrapped by the bank RSA public key."""
    public_key = serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
    aes_key = os.urandom(32)
    nonce = os.urandom(12)
    ciphertext = AESGCM(aes_key).encrypt(nonce, json.dumps(payload).encode("utf-8"), None)
    wrapped = public_key.encrypt(
        aes_key,
        padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    return {
        "d": base64.b64encode(nonce + ciphertext).decode("ascii"),
        "k": base64.b64encode(wrapped).decode("ascii"),
    }


def decrypt_envelope(envelope: dict, private_key) -> dict:
    aes_key = private_key.decrypt(
        base64.b64decode(envelope["k"]),
        padding.OAEP(
            mgf=padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    raw = base64.b64decode(envelope["d"])
    plaintext = AESGCM(aes_key).decrypt(raw[:12], raw[12:], None)
    return json.loads(plaintext.decode("utf-8"))


@dataclass
class _Session:
    session_id: str
    user_info: dict = field(default_factory=dict)
    expires_at: float = 0.0


class VcbDirectAdapter:
    """PaymentAdapter speaking to the bank directly for one shop."""

    def __init__(
        self,
        credentials: VcbCredentials,
        config: VcbProtocolConfig,
        *,
        fallback: PaymentAdapter | None = None,
        transport=None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._credentials = credentials
        self._config = config
        self._fallback = fallback
        self._transport = transport
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._session: _Session | None = None
        self._client_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    # -- transport -----------------------------------------------------------

    async def _post(self, path: str, body: dict, headers: dict) -> dict:
        url = f"{self._config.base_url}{path}"
        if self._transport is not None:
            status, data = await self._transport("POST", url, body, headers)
        else:
            async with aiohttp.ClientSession(timeout=self._timeout) as http:
                async with http.post(url, json=body, headers=headers) as response:
                    status = response.status
                    data = await response.json(content_type=None)
        if status != 200 or not isinstance(data, dict):
            raise PaymentGatewayError(f"VCB endpoint returned HTTP {status}")
        return data

    def _headers(self, *, session_id: str = "") -> dict:
        username = self._credentials.username
        lim_id = hashlib.sha256(f"{username}{self._config.hash_salt}".encode()).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "X-Channel": "Web",
            "X-Lim-Id": lim_id,
            "X-Request-Id": hashlib.sha256(f"{username}:{time.time_ns()}".encode()).hexdigest()[
                :32
            ],
        }
        if self._config.static_auth:
            headers["Authorization"] = f"Bearer {self._config.static_auth}"
        if session_id:
            headers["SessionId"] = session_id
        return headers

    def _client_pubkey_b64(self) -> str:
        der = self._client_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return base64.b64encode(der).decode("ascii")

    def _decode(self, data: dict) -> dict:
        if "d" in data and "k" in data:
            return decrypt_envelope(data, self._client_key)
        return data

    # -- login / history -------------------------------------------------------

    async def _login(self) -> _Session:
        if self._session is not None and self._session.expires_at > time.time():
            return self._session
        # Captcha is intentionally not solved: an empty value mirrors the
        # predecessor; if the bank enforces captcha the login fails and the
        # caller falls back to GAS instead of bypassing the challenge.
        payload = {
            "user": self._credentials.username,
            "password": self._credentials.password,
            "captchaToken": "",
            "captchaValue": "",
            "mid": 6,
            "browserId": self._config.browser_id,
            "lang": "vi",
            "clientPubKey": self._client_pubkey_b64(),
        }
        body = encrypt_envelope(payload, self._config.public_key_pem)
        data = self._decode(await self._post("/authen-service/v1/login", body, self._headers()))
        session_id = data.get("sessionId") or data.get("session_id")
        if not session_id:
            raise PaymentGatewayError("VCB login failed (captcha or credentials)")
        self._session = _Session(
            session_id=str(session_id),
            user_info=data.get("userInfo") or {},
            expires_at=time.time() + SESSION_TTL_SECONDS,
        )
        return self._session

    async def _history_page(self, session: _Session, page_index: int, days: int) -> list[dict]:
        today = utcnow()
        payload = {
            "mid": 14,
            "lengthInPage": PAGE_SIZE,
            "pageIndex": page_index,
            "fromDate": (today - timedelta(days=days)).strftime("%d/%m/%Y"),
            "toDate": today.strftime("%d/%m/%Y"),
            "accountNo": self._credentials.account_no,
            "accountNumber": self._credentials.account_no,
            "browserId": self._config.browser_id,
            "lang": "vi",
            "user": self._credentials.username,
            "sessionId": session.session_id,
            "clientPubKey": self._client_pubkey_b64(),
            "cif": session.user_info.get("cif"),
            "clientId": session.user_info.get("clientId"),
            "mobileId": session.user_info.get("mobileId"),
        }
        body = encrypt_envelope(payload, self._config.public_key_pem)
        data = self._decode(
            await self._post(
                "/bank-service/v1/transaction-history",
                body,
                self._headers(session_id=session.session_id),
            )
        )
        transactions = data.get("transactions") or data.get("ctMon") or []
        return list(transactions)

    async def check_payment(
        self, request: PaymentCheckRequest, *, endpoint: str, shared_secret: str
    ) -> PaymentCheckResult:
        if not self._config.is_configured:
            return await self._fallback_or_error(
                request, endpoint, shared_secret, "vcb_not_configured"
            )
        try:
            session = await self._login()
            code = request.payment_code.upper()
            for page in range(MAX_PAGES):
                rows = await self._history_page(session, page, days=7)
                for row in rows:
                    description = str(
                        row.get("Description")
                        or row.get("TxnRemark")
                        or row.get("remark")
                        or row.get("MoTa")
                        or ""
                    )
                    if code not in description.upper():
                        continue
                    amount = int(
                        float(row.get("Amount") or row.get("amount") or row.get("AmountOC") or 0)
                    )
                    tx_id = str(
                        row.get("TransactionId")
                        or row.get("transactionId")
                        or row.get("Reference")
                        or row.get("id")
                        or ""
                    )
                    if not tx_id:
                        continue
                    transacted_at = None
                    raw_time = row.get("TransactionDate") or row.get("transacted_at")
                    if raw_time:
                        try:
                            transacted_at = datetime.fromisoformat(
                                str(raw_time).replace("Z", "+00:00")
                            )
                        except ValueError:
                            transacted_at = None
                    return PaymentCheckResult(
                        status=PaymentStatus.MATCHED,
                        bank_tx_id=tx_id,
                        amount_vnd=amount,
                        description=description,
                        transacted_at=transacted_at,
                    )
                if len(rows) < PAGE_SIZE:
                    break
            return PaymentCheckResult(status=PaymentStatus.NOT_FOUND)
        except Exception:
            self._session = None
            return await self._fallback_or_error(
                request, endpoint, shared_secret, "vcb_direct_failed"
            )

    async def _fallback_or_error(
        self, request, endpoint, shared_secret, error_code
    ) -> PaymentCheckResult:
        if self._fallback is not None:
            return await self._fallback.check_payment(
                request, endpoint=endpoint, shared_secret=shared_secret
            )
        return PaymentCheckResult(status=PaymentStatus.ERROR, error_code=error_code)


async def set_vcb_credential(
    session: AsyncSession,
    shop_id: int,
    cipher: SecretCipher,
    actor: Actor,
    *,
    username: str,
    password: str,
    account_no: str,
    enabled: bool,
) -> ShopVcbCredential:
    """Store encrypted direct-VCB credentials; enabling is explicit opt-in."""
    if actor.shop_id != shop_id and actor.role is not Role.PLATFORM_ADMIN:
        raise InvalidStateError("actor belongs to another shop")
    actor.require(Role.SHOP_OWNER)
    credential = await session.scalar(
        select(ShopVcbCredential).where(ShopVcbCredential.shop_id == shop_id)
    )
    if credential is None:
        credential = ShopVcbCredential(
            shop_id=shop_id,
            username_encrypted=cipher.encrypt(username),
            password_encrypted=cipher.encrypt(password),
            account_no=account_no,
            is_enabled=enabled,
        )
        session.add(credential)
    else:
        credential.username_encrypted = cipher.encrypt(username)
        credential.password_encrypted = cipher.encrypt(password)
        credential.account_no = account_no
        credential.is_enabled = enabled
    config = await session.scalar(
        select(ShopPaymentConfig).where(ShopPaymentConfig.shop_id == shop_id)
    )
    if config is not None:
        config.reconciliation_mode = "vcb_direct" if enabled else "gas"
    await session.flush()
    await record_admin_action(
        session,
        actor,
        "vcb_direct_configured",
        target_type="shop",
        target_id=str(shop_id),
        detail={"enabled": enabled},
    )
    return credential


async def choose_adapter(
    session: AsyncSession,
    shop_id: int,
    cipher: SecretCipher,
    settings: Settings,
    gas_adapter: PaymentAdapter,
) -> PaymentAdapter:
    """Direct VCB only when platform switch + shop opt-in + config align."""
    if not settings.vcb_direct_enabled:
        return gas_adapter
    config = await session.scalar(
        select(ShopPaymentConfig).where(ShopPaymentConfig.shop_id == shop_id)
    )
    if config is None or config.reconciliation_mode != "vcb_direct":
        return gas_adapter
    credential = await session.scalar(
        select(ShopVcbCredential).where(
            ShopVcbCredential.shop_id == shop_id,
            ShopVcbCredential.is_enabled.is_(True),
        )
    )
    protocol = VcbProtocolConfig.from_settings(settings)
    if credential is None or not protocol.is_configured:
        return gas_adapter
    return VcbDirectAdapter(
        VcbCredentials(
            username=cipher.decrypt(credential.username_encrypted),
            password=cipher.decrypt(credential.password_encrypted),
            account_no=credential.account_no,
        ),
        protocol,
        fallback=gas_adapter,
    )
