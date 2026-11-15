"""Portal roles. Admin can do everything; viewer sees all clusters read-only; developer sees own projects."""

ADMIN = "admin"
VIEWER = "viewer"
DEVELOPER = "developer"

ALL_ROLES = (ADMIN, VIEWER, DEVELOPER)


def has_any_role(user_roles: list[str], required: tuple[str, ...]) -> bool:
    """True if the user holds one of the required roles. Admin implies every role; no roles = any user."""
    if ADMIN in user_roles or not required:
        return True
    return any(role in user_roles for role in required)
