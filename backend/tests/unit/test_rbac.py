from esm.auth.rbac import ADMIN, DEVELOPER, VIEWER, has_any_role


def test_admin_passes_every_check() -> None:
    assert has_any_role([ADMIN], (VIEWER,))
    assert has_any_role([ADMIN], (DEVELOPER,))


def test_role_must_match() -> None:
    assert has_any_role([VIEWER], (VIEWER,))
    assert not has_any_role([DEVELOPER], (VIEWER,))
    assert not has_any_role([], (VIEWER,))


def test_no_required_roles_means_any_signed_in_user() -> None:
    assert has_any_role([DEVELOPER], ())
    assert has_any_role([], ())
