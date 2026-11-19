"""Telling the DBA team about new findings: a webhook (JSON with a "text" field, as Mattermost, Slack and
Rocket.Chat accept) and email (SMTP). Both are off until an admin sets them up; one message per check."""

import asyncio
import smtplib
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm import i18n
from esm.advisor.engine import OPEN, rank
from esm.clusters import secret_box
from esm.config import Settings
from esm.crypto import SecretBox
from esm.db.models import AdvisorFinding, Cluster
from esm.i18n import t
from esm.telemetry.config import load_setting

log = structlog.get_logger("esm.advisor")

SETTING = "notifications"
TIMEOUT = 15
LISTED = 20


@dataclass
class Message:
    subject: str
    text: str
    findings: list[dict[str, Any]]


def compose(
    rows: list[AdvisorFinding], clusters: dict[int, Cluster], portal: str, url: str | None
) -> Message:
    """The message, in the language of the current context (the notifications' language, see notify)."""
    critical = sum(1 for r in rows if r.severity == "critical")
    subject = (
        t(
            "[ES Manager · {portal}] {count} new finding(s), {critical} critical",
            portal=portal,
            count=len(rows),
            critical=critical,
        )
        if critical
        else t("[ES Manager · {portal}] {count} new finding(s)", portal=portal, count=len(rows))
    )
    lines = []
    items = []
    for row in rows[:LISTED]:
        cluster = clusters.get(row.cluster_id) if row.cluster_id else None
        texts = row.texts or {}
        title = i18n.render(texts.get("title"), fallback=row.title) or row.title
        severity = t(row.severity)
        lines.append(
            t("- [{severity}] {title} ({cluster})", severity=severity, title=title, cluster=cluster.name)
            if cluster
            else t("- [{severity}] {title}", severity=severity, title=title)
        )
        items.append(
            {
                "severity": row.severity,
                "title": title,
                "detail": i18n.render(texts.get("detail"), fallback=row.detail) or row.detail,
                "rule": row.rule,
                "cluster": cluster.name if cluster else None,
                "link": f"{url.rstrip('/')}/advisor?finding={row.id}" if url else None,
            }
        )
    if len(rows) > LISTED:
        lines.append(t("- and {count} more", count=len(rows) - LISTED))
    if url:
        lines.append("\n" + t("All findings: {link}", link=f"{url.rstrip('/')}/advisor"))
    return Message(subject=subject, text=subject + "\n\n" + "\n".join(lines), findings=items)


async def send_webhook(
    config: dict[str, Any], box: SecretBox, message: Message, ca_bundle: Path | None
) -> None:
    url = box.decrypt(config["url_enc"])["url"]
    verify: ssl.SSLContext | bool = ssl.create_default_context(cafile=str(ca_bundle)) if ca_bundle else True
    async with httpx.AsyncClient(timeout=TIMEOUT, verify=verify) as http:
        response = await http.post(
            url, json={"text": message.text, "subject": message.subject, "findings": message.findings}
        )
    if response.status_code >= 300:
        raise RuntimeError(
            t(
                "the webhook answered HTTP {status_code}: {text}",
                status_code=response.status_code,
                text=response.text[:200],
            )
        )


def _send_email(
    config: dict[str, Any], password: str | None, message: Message, ca_bundle: Path | None
) -> None:
    mail = EmailMessage()
    mail["Subject"] = message.subject
    mail["From"] = config["sender"]
    mail["To"] = ", ".join(config["recipients"])
    mail.set_content(message.text)
    context = ssl.create_default_context(cafile=str(ca_bundle) if ca_bundle else None)
    security = config.get("security", "starttls")
    if security == "tls":
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(
            config["host"], int(config["port"]), timeout=TIMEOUT, context=context
        )
    else:
        smtp = smtplib.SMTP(config["host"], int(config["port"]), timeout=TIMEOUT)
    with smtp:
        if security == "starttls":
            smtp.starttls(context=context)
        if config.get("username"):
            smtp.login(config["username"], password or "")
        smtp.send_message(mail)


async def send_email(
    config: dict[str, Any], box: SecretBox, message: Message, ca_bundle: Path | None
) -> None:
    password = box.decrypt(config["password_enc"])["password"] if config.get("password_enc") else None
    await asyncio.to_thread(_send_email, config, password, message, ca_bundle)


async def deliver(config: dict[str, Any], settings: Settings, message: Message) -> dict[str, str | None]:
    """Send on every channel that is on; returns channel -> error (None when sent)."""
    box = secret_box(settings)
    results: dict[str, str | None] = {}
    webhook, email = config.get("webhook") or {}, config.get("email") or {}
    if webhook.get("enabled") and webhook.get("url_enc"):
        try:
            await send_webhook(webhook, box, message, settings.ca_bundle)
            results["webhook"] = None
        except Exception as exc:
            results["webhook"] = str(exc)[:300] or type(exc).__name__
    if email.get("enabled") and email.get("host") and email.get("recipients"):
        try:
            await send_email(email, box, message, settings.ca_bundle)
            results["email"] = None
        except Exception as exc:
            results["email"] = str(exc)[:300] or type(exc).__name__
    return results


async def notify(sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """Tell about open findings nobody was told about yet (new, back again, or more severe)."""
    async with sessionmaker() as db:
        config = await load_setting(db, SETTING) or {}
        if not config.get("enabled"):
            return 0
        least = rank(config.get("min_severity", "warning"))
        rows = [
            r
            for r in await db.scalars(
                select(AdvisorFinding).where(
                    AdvisorFinding.status == OPEN, AdvisorFinding.notified_at.is_(None)
                )
            )
            if rank(r.severity) >= least
        ]
        if not rows:
            return 0
        rows.sort(key=lambda r: (-rank(r.severity), r.title))
        clusters = {c.id: c for c in await db.scalars(select(Cluster))}
        portal = settings.portal_name or settings.portal_environment or "ES Manager"
        with i18n.using(config.get("language") or "en"):
            message = compose(rows, clusters, portal, config.get("portal_url"))
        results = await deliver(config, settings, message)
        if results and all(error is None for error in results.values()):
            now = datetime.now(UTC)
            for row in rows:
                row.notified_at = now
            await db.commit()
        for channel, error in results.items():
            if error:
                log.warning("advisor.notify_failed", channel=channel, error=error)
        return len(rows) if results and not any(results.values()) else 0
