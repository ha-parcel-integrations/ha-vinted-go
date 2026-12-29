"""Tests for the shared device info."""

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.vinted_go.const import DOMAIN
from custom_components.vinted_go.device import build_device_info


def test_account_details_stay_out_of_the_device_name():
    entry = MockConfigEntry(
        domain=DOMAIN, title="user@example.com", data={"email": "user@example.com"}
    )
    assert build_device_info(entry)["name"] == "Vinted Go account"
