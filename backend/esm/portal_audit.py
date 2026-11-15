from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from esm.db.models import PortalAudit, User


def record(
    db: AsyncSession,
    action: str,
    *,
    user: User | None = None,
    username: str | None = None,
    target_type: str | None = None,
    target_id: str | int | None = None,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Add a portal audit row to the current transaction; the caller commits."""
    db.add(
        PortalAudit(
            user_id=user.id if user else None,
            username=user.username if user else username,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details=details or {},
            ip=ip,
        )
    )
