"""What an online model is not shown, and what it must still see."""

import pytest
from helpers import Rig, say

from groundjump.core.elements import Element, Snapshot, Window
from groundjump.core.private import HIDDEN, hide
from groundjump.core.reading import changes
from groundjump.models.base import ModelCaps
from groundjump.platform.mock import MockPlatform, button, field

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


# ------------------------------------------------- by the name of the field


BANK = {"IBAN": "GB29NWBK60161331926819", "Security code": "123", "Passport number": "925 665 416", "Account number": "31926819"}
SHOWN = {"Password": "hunter2 blue", "PIN": "4821", "Recovery phrase": "apple river stone cloud"}


def form():
    return MockPlatform([field("Email"), *(field(name) for name in (*BANK, *SHOWN)), button("Hide password")], title="Sign in", app="chrome")


@pytest.mark.parametrize("remote", [True, False])
async def test_no_model_is_told_a_password_on_show_and_an_online_one_no_bank_details(remote):
    page = form()
    for name, value in {**BANK, **SHOWN, "Email": "andrew@example.com"}.items():
        page.change(name, value=value)
    numbers = {e.name: e.id for e in page.elements}
    read = [say({"do": "read", "id": numbers[name]}) for name in ("IBAN", "Passport number", "PIN")]
    # a press and a read in one reply: the next turn answers that read, by another way
    late = [say({"do": "click", "id": numbers["Hide password"]}, {"do": "read", "id": numbers[name]}) for name in ("Security code", "Password")]
    async with Rig([*read, *late, say({"do": "done"})], platform=page, caps=ModelCaps(remote=remote), max_troubles=9) as rig:
        await rig.order("what is on this page?")
        told = "\n".join(request.user for request in rig.model.requests)
    assert len(rig.model.requests) == 6 and "andrew@example.com" in told
    assert not [value for value in SHOWN.values() if value in told]
    assert [value in told for value in BANK.values()] == [not remote] * len(BANK)
    assert 'edit "PIN" value="[hidden]"' in told  # it still sees that something is there


def test_a_change_of_a_secret_is_not_told_either():
    def screen(pin, iban):
        named = {"PIN": pin, "IBAN": iban}
        return Snapshot(Window(1, "Card"), [Element(n, "edit", name, value=value) for n, (name, value) in enumerate(named.items(), 1)])

    told = changes(screen("4821", "GB29NWBK60161331926819"), screen("9377", "GB94BARC10201530093459"))
    assert len(told) == 1 and hide("- after that the screen showed: " + told[0]).endswith(f'edit "IBAN" = "{HIDDEN}"')


def test_a_code_the_user_asked_about_is_shown_and_other_fields_keep_theirs():
    line = '3 edit "Verification code" value="482913"'
    assert hide(line, "type the code into the box") == line and "482913" not in hide(line)
    assert "123" not in hide('4 edit "Security code" value="123"', "type the code into the box")
    for line in ('5 edit "Shipping address" value="1 Card Street"', '6 edit "Notes" value="my passport is in the drawer"', '7 button "IBAN" value="x"'):
        assert hide(line) == line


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
