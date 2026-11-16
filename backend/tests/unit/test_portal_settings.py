import pytest
from pydantic import ValidationError

from esm.config import Settings
from esm.portal import banner_color, display_name


def test_environment_short_name_is_normalized() -> None:
    settings = Settings(portal_environment=" Prod ")
    assert settings.portal_environment == "prod"
    assert display_name(settings) == "PROD"  # no name configured: the short name in capitals


@pytest.mark.parametrize("value", ["prod env", "-prod", "prod_1", "x" * 33])
def test_invalid_environment_short_name_is_refused(value: str) -> None:
    with pytest.raises(ValidationError, match="short name"):
        Settings(portal_environment=value)


def test_blank_environment_means_none() -> None:
    settings = Settings(portal_environment="  ", portal_color="#B42318")
    assert (settings.portal_environment, display_name(settings), banner_color(settings)) == (
        None,
        None,
        "#B42318",
    )
