"""What an online model is not shown, and what it must still see."""

import pytest
from helpers import Rig, say

from groundjump.core.elements import Element
from groundjump.core.private import HIDDEN, hide
from groundjump.models.base import ModelCaps
from groundjump.platform.mock import MockPlatform, button

# Made up on the spot, in pieces so that no scanner takes them for real ones.
SECRETS = [
    "sk-" + "proj-a1B2c3D4e5F6g7H8i9J0",
    "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2",
    "AKIA" + "ABCDEFGHIJ234567",
    "eyJhbGciOiJI" + ".eyJzdWIiOiIx" + ".abcDEF123",
    "q7Rk2Zp9" + "Xw4Lm8Tv3Bn6Hs1Yd5Gc0J",
    "4111 1111 1111 1111",
    "4111-1111-1111-1111",
]


@pytest.mark.parametrize("secret", SECRETS)
def test_secrets_are_hidden_wherever_they_stand(secret):
    assert hide(f'7 edit "Key" value="{secret}"') == f'7 edit "Key" value="{HIDDEN}"'
    assert secret not in hide(f"it says {secret}, then more")


@pytest.mark.parametrize("line", [
    '3 edit "Password" password-field', '4 button "Forgot password?"', '5 text "Order 4821 from 12/03/2026, £1,250.00"',
    '6 text "Call 020 7946 0958"', '7 link "https://example.com/a/b?id=AbCdEf123456GhIjKl789012Mn"', '8 text "3f2504e04f8911d39a0c0305e82c3301"',
    '9 text "InternationalisationSettingsPage2"', '10 text "IMG_20261215_120000_PORTRAIT.jpg"', '11 text "482913"', '12 text "ISBN 9780306406157"',
    '13 button "Token Ring Configuration"', '14 text "Secret Santa 2026"', '15 text "andrew@example.com"',
])  # fmt: skip
def test_ordinary_text_stays(line):
    assert hide(line) == line


def test_one_time_codes_are_hidden_only_where_they_are_codes():
    assert hide('1 text "Your verification code is 482913"') == f'1 text "Your verification code is {HIDDEN}"'
    assert hide('1 text "Your security code: 482 913, valid in 2026"') == f'1 text "Your security code: {HIDDEN}, valid in 2026"'
    apart = '1 text "Enter this one-time code"\n2 text "482913"\n3 text "Order 4821"'
    assert hide(apart) == f'1 text "Enter this one-time code"\n2 text "{HIDDEN}"\n3 text "Order 4821"'
    assert hide(apart, "type the code from the mail into the box") == apart  # the user asked for it


@pytest.mark.parametrize("paid", [True, False])
async def test_only_an_online_model_gets_holes(paid):
    screen = MockPlatform([button("Copy"), Element(0, "text", "Key " + SECRETS[0])], title="Keys " + SECRETS[1])
    async with Rig([say({"do": "read", "id": 2}), say({"do": "done"})], platform=screen, caps=ModelCaps(remote=paid)) as rig:
        screen.read_text = lambda element: SECRETS[0]
        await rig.order("what is this for?")
        assert len(rig.model.requests) == 2
        for request in rig.model.requests:
            assert (SECRETS[0] in request.user or SECRETS[1] in request.user) is not paid
            assert (HIDDEN in request.user) is paid and "Copy" in request.user
