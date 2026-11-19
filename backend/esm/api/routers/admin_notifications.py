"""Admin: telling the DBA team about new advisor findings, by webhook and by email."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from esm import i18n
from esm.advisor.notify import SETTING, Message, deliver
from esm.api.deps import AdminUser, AppSettings, DbSession, client_ip
from esm.api.routers.admin_inventory import _box
from esm.i18n import t
from esm.portal_audit import record
from esm.telemetry.config import load_setting, save_setting

router = APIRouter(prefix="/api/admin/notifications", tags=["admin"])

Severity = Literal["info", "warning", "critical"]


class WebhookIn(BaseModel):
    enabled: bool = False
    url: str | None = Field(default=None, max_length=2000)  # empty: keep the stored one


class EmailIn(BaseModel):
    enabled: bool = False
    host: str | None = Field(default=None, max_length=255)
    port: int = Field(default=25, ge=1, le=65535)
    security: Literal["none", "starttls", "tls"] = "starttls"
    username: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, max_length=1024)  # empty: keep the stored one
    sender: str | None = Field(default=None, max_length=255)
    recipients: list[str] = Field(default_factory=list, max_length=50)


class NotificationsIn(BaseModel):
    enabled: bool = False
    min_severity: Severity = "warning"
    portal_url: str | None = Field(default=None, max_length=500)  # for links in messages
    language: Literal["en", "he"] = "en"  # of the messages (a channel is read by the whole team)
    webhook: WebhookIn = Field(default_factory=WebhookIn)
    email: EmailIn = Field(default_factory=EmailIn)


class NotificationTestIn(BaseModel):
    channel: Literal["webhook", "email"]


def _public(raw: dict[str, Any]) -> dict[str, Any]:
    webhook, email = raw.get("webhook") or {}, raw.get("email") or {}
    return {
        "enabled": raw.get("enabled", False),
        "min_severity": raw.get("min_severity", "warning"),
        "portal_url": raw.get("portal_url"),
        "language": raw.get("language", "en"),
        "webhook": {"enabled": webhook.get("enabled", False), "has_url": bool(webhook.get("url_enc"))},
        "email": {
            **{k: v for k, v in email.items() if k != "password_enc"},
            "has_password": bool(email.get("password_enc")),
        },
    }


@router.get("")
async def get_notifications(db: DbSession, _: AdminUser) -> dict[str, Any]:
    return _public(await load_setting(db, SETTING) or {})


@router.put("")
async def save_notifications(
    body: NotificationsIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> dict[str, Any]:
    box = _box(settings)
    previous = await load_setting(db, SETTING) or {}
    webhook = {"enabled": body.webhook.enabled, "url_enc": (previous.get("webhook") or {}).get("url_enc")}
    if body.webhook.url:
        if not body.webhook.url.startswith(("https://", "http://")):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("The webhook address must start with https://")
            )
        webhook["url_enc"] = box.encrypt({"url": body.webhook.url})
    email = body.email.model_dump(exclude={"password"})
    email["password_enc"] = (previous.get("email") or {}).get("password_enc")
    if body.email.password:
        email["password_enc"] = box.encrypt({"password": body.email.password})
    if body.email.enabled and not (body.email.host and body.email.sender and body.email.recipients):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, t("Email needs a server, a sender and recipients"))
    if body.webhook.enabled and not webhook["url_enc"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, t("Give the webhook address"))
    raw = {
        "enabled": body.enabled,
        "min_severity": body.min_severity,
        "portal_url": body.portal_url,
        "language": body.language,
        "webhook": webhook,
        "email": email,
    }
    await save_setting(db, SETTING, raw, by=admin.username)
    record(
        db,
        "notifications.configure",
        user=admin,
        target_type="notifications",
        target_id=None,
        details={"enabled": body.enabled, "webhook": body.webhook.enabled, "email": body.email.enabled},
        ip=client_ip(request),
    )
    await db.commit()
    return _public(raw)


@router.post("/test")
async def test_notifications(
    body: NotificationTestIn, db: DbSession, _: AdminUser, settings: AppSettings
) -> dict[str, Any]:
    """Send a test message on one channel, with the saved settings."""
    raw = await load_setting(db, SETTING) or {}
    channel = {**(raw.get(body.channel) or {}), "enabled": True}
    config: dict[str, Any] = {body.channel: channel}
    portal = settings.portal_name or settings.portal_environment or "ES Manager"
    with i18n.using(raw.get("language") or "en"):
        message = Message(
            subject=t("[ES Manager · {portal}] Test message", portal=portal),
            text=t(
                "[ES Manager · {portal}] Test message: new advisor findings will be sent here.", portal=portal
            ),
            findings=[],
        )
    results = await deliver(config, settings, message)
    if body.channel not in results:
        return {"ok": False, "error": t("Save the settings for this channel first.")}
    error = results[body.channel]
    return {"ok": error is None, "error": error}
