"""The deterministic check. Every row here is a promise to the user."""

import pytest

from groundjump.core.actions import Action
from groundjump.core.elements import Element, Rect, Snapshot, Window
from groundjump.core.safety import ALLOW, BLOCK, CONFIRM, Context, check, readable

B = frozenset({"click"})
CLICK = Action("click", id=1)


def ctx(*, app="mail", title="Window", target=None, focused=None, screen=(), safe=False):
    window = Window(1, title, app)
    return Context(Snapshot(window, list(screen)), window, target, focused, safe)


def press(name, role="button", **more):
    return check(CLICK, ctx(target=Element(1, role, name, actions=B), **more)).level


@pytest.mark.parametrize(
    "name",
    ["Send", "Send now", "Reply all", "Publish", "Post", "Pay £20", "Buy now", "Place order", "Delete", "Move to Trash",
     "Confirm order", "Complete order", "Order", "Complete your booking", "Reserve", "Add extension", "Add to Chrome", "Get", "Enable Content",
     "Close without saving", "Cancel subscription", "Close account", "Make public", "Unpublish", "Video call", "Leave group", "Force stop",
     "Don't save", "Empty Recycle Bin", "Accept all", "Install", "Sign out", "Transfer", "Löschen", "Quit", "Exit", "Close all", "Uninstall…"],
)  # fmt: skip
def test_risky_buttons_need_a_yes(name):
    assert press(name) == CONFIRM


@pytest.mark.parametrize(
    "name", ["Bold", "New game", "7", "Sender", "Postpone", "Back", "Reset zoom", "Sort order", "Sign in", "Search", "Exit full screen", "Leave", "No", "Order history",
             "Get started", "Merge & Center", "Merge layers", "Turn off microphone (ctrl + d)", "Turn off Night light",
             "Reset filters", "Exit reading mode"],
)  # fmt: skip
def test_ordinary_buttons_do_not(name):
    assert press(name) == ALLOW


@pytest.mark.parametrize(("role", "name", "level"), [
    # a link is a command when it begins like one, however long it is
    ("link", "Buy now with 1-Click for £24.99", CONFIRM), ("link", "Pay £249.00 now and finish your booking", CONFIRM),
    ("link", "Delete my account and all of my data", CONFIRM), ("link", "Yes, delete my account and all of its data", CONFIRM),
    ("link", "Click here to confirm order 4821 and pay for it", CONFIRM), ("link", "Ministers agree to reset the talks on trade", ALLOW),
    ("link", "Delete account", CONFIRM), ("link", "Post reply", CONFIRM), ("link", "Reply", CONFIRM), ("link", "Share", CONFIRM), ("link", "Sign up", CONFIRM),
    # the name of a thing is none
    ("link", "Release notes", ALLOW), ("link", "Trash", ALLOW), ("link", "Blog post", ALLOW), ("link", "Payment methods", ALLOW), ("link", "How to sell a car", ALLOW),
    # nor is a row, which opens an email, a file or a song
    ("listitem", "Amazon, Your payment was received, 10:42", ALLOW), ("dataitem", "Bob, Release notes 2.1, 09:12", ALLOW),
    ("listitem", "Anna, Re: invite list for Friday, can you look?", ALLOW), ("listitem", "payment 2026.pdf", ALLOW), ("listitem", "payment.js", CONFIRM), ("link", "install.py", CONFIRM), ("listitem", "delete_me.txt", ALLOW),
    ("treeitem", "Recycle Bin", ALLOW), ("treeitem", "Trash (3)", ALLOW), ("treeitem", "#release", ALLOW), ("treeitem", "release-notes", ALLOW),
    ("listitem", "Re: Delete my account", ALLOW), ("listitem", "Unread Amazon Your payment was received Thu 10:42 Hello", ALLOW), ("dataitem", "Bob, Can you sign this?, Yesterday", ALLOW),
    # with any doubt it asks: this may be a song or a file, or something to do
    ("dataitem", "Drop It Like It's Hot", CONFIRM), ("listitem", "delete me.txt", CONFIRM),
    ("listitem", "Delete", CONFIRM), ("listitem", "Sign out", CONFIRM), ("treeitem", "Empty Recycle Bin", CONFIRM), ("listitem", "Send now", CONFIRM),
    ("dataitem", "Delete conversation with Anna Smith from this phone", CONFIRM), ("listitem", "Trash", CONFIRM), ("listitem", "Reply", CONFIRM), ("listitem", "Payment", CONFIRM),
    ("dataitem", "Reply to everyone in this long thread", CONFIRM), ("button", "Remove filter and all data", CONFIRM), ("button", "Trash", CONFIRM),
])  # fmt: skip
def test_links_and_rows(role, name, level):
    assert press(name, role) == level


@pytest.mark.parametrize("role", ["listitem", "dataitem", "treeitem", "menuitem", "link"])
@pytest.mark.parametrize("name", [
    "Send to bob@example.com", "Pay bob@example.com", "Share with bob@gmail.com", "Transfer to bob@example.com", "Delete Report.docx",
    "Subscribe for £4.99 a month", "Yes, delete everything from this account", "Submit my application to the company now", "Move to trash",
    "Update and restart", "Save and publish", "Archive and delete", "Complete payment", "Go to checkout",
    # what looks like the name of a thing, with something to do in it
    "Release notes to all users", "Save payment details", "New payment method", "Share prices with your team", "Save and publish report.docx", "Complete payment.pdf",
    "What's new? Install now", "How to pay and delete", "When finished, shut down", "deploy-prod", "sign-out", "Unread, delete all messages", "Reply, Re: invite",
    "Why wait? Subscribe", "Why wait? Buy today", "Who needs ads? Upgrade plan", "How to delete: remove everything", "What are you waiting for? Subscribe today",
    "How much: Pay £20", "Which one? Send both", "Why not subscribe",
    "Nightly, restart, 02:00", "Move “My very long first post on this site” to the Trash", "Pay Bob, £5, 10:42",
])  # fmt: skip
def test_a_command_asks_wherever_it_stands(name, role):
    assert press(name, role) == CONFIRM


@pytest.mark.parametrize("role", ["listitem", "dataitem", "treeitem", "menuitem"])
@pytest.mark.parametrize("name", [
    "Bob, Send money to him again, Yesterday", "Bob, Delete this whole conversation, 10:30", "Invoice 12, Pay the full amount due, 12/01",
    "Collapsed Empty the trash folder now 1/12", "Unread Delete all messages in this folder 12/01",
])  # fmt: skip
def test_a_row_that_looks_like_a_message_asks_when_it_tells_to_act(name, role):
    """Not as a link: a long one that does not begin like a command is a headline."""
    assert press(name, role) == CONFIRM


@pytest.mark.parametrize("name", [
    "Turn off microphone access", "Turn off microphone and camera", "Merge layers and delete the rest", "Reset filters and settings", "Remove duplicates", "Remove filter",
    "Share view", "Sign in and pay", "Exit reading mode and delete",
])  # fmt: skip
def test_a_harmless_name_with_more_in_it_asks(name):
    assert press(name) == CONFIRM


def test_leaving_without_saving_needs_a_yes():
    asks, saved = Element(2, "text", "Changes you made may not be saved."), Element(2, "text", "All changes saved")
    no = Element(3, "button", "No", actions=B)
    for name in ("Leave", "Reload", "No"):
        assert press(name, screen=[asks]) == CONFIRM and press(name, screen=[saved]) == ALLOW, name
    assert press("Yes", screen=[Element(2, "text", "Do you want to save changes to report.doc?")]) == ALLOW  # that saves them
    assert check(Action("click_at", x=1, y=1, label="Leave"), ctx(target=Element(1, "button", "", actions=B), screen=[asks])).category == "unsaved"
    for action in (Action("key", keys="alt+n"), Action("key", keys="n"), Action("type", text="n"), Action("key", keys="enter")):
        assert check(action, ctx(screen=[asks, no])).level == CONFIRM, action
        assert check(action, ctx(screen=[saved, no])).level == ALLOW, action
    box = Element(4, "edit", "Name", focused=True)
    assert check(Action("type", text="n"), ctx(screen=[asks, no], focused=box)).level == ALLOW  # the field takes it


@pytest.mark.parametrize(("app", "role", "name", "how", "level"), [
    ("windowsterminal", "document", "PowerShell", "right", CONFIRM), ("windowsterminal", "document", "PowerShell", "left", ALLOW),
    ("cmd", "pane", "", "right", CONFIRM), ("windowsterminal", "menuitem", "Paste", "left", CONFIRM), ("windowsterminal", "menuitem", "Paste Ctrl+V", "left", CONFIRM),
    ("windowsterminal", "tab", "PowerShell", "right", ALLOW), ("windowsterminal", "menuitem", "Copy", "left", ALLOW),
    ("code", "edit", "Terminal 1, powershell", "right", CONFIRM), ("code", "edit", "terminal.py", "right", ALLOW), ("code", "menuitem", "Paste", "left", CONFIRM),
    ("notepad", "menuitem", "Paste", "left", ALLOW), ("notepad", "document", "Text editor", "right", ALLOW),
])  # fmt: skip
def test_the_mouse_can_paste_into_a_terminal_too(app, role, name, how, level):
    target = Element(1, role, name, actions=B)
    assert check(Action("click", id=1, how=how), ctx(app=app, target=target)).level == level
    by_sight = check(Action("click_at", x=1, y=1, how=how, label=name or "the text"), ctx(app=app, target=target))
    assert by_sight.level == level and (level == ALLOW or not by_sight.grant)  # a yes to clicks by sight does not cover it


def test_choosing_something_else_in_a_list_that_protects_needs_a_yes():
    guard = Element(1, "combobox", "Smart App Control", value="On", actions=frozenset({"set", "expand"}), expanded=False)
    nameless, theme = Element(1, "combobox", "", actions=B), Element(1, "combobox", "Theme", actions=B, expanded=True)
    opened, off = Element(1, "combobox", "Smart App Control", expanded=True), Element(2, "listitem", "Off", actions=B)
    change, scroll = Action("set", id=1, text="Off"), Action("scroll", dir="down", id=1)
    for action in (change, scroll):
        assert check(action, ctx(app="systemsettings", target=guard)).category == "security"
        assert check(action, ctx(app="systemsettings", target=theme)).level == ALLOW
    for action in (Action("type", text="Off"), Action("key", keys="down"), Action("key", keys="o")):
        assert check(action, ctx(app="systemsettings", focused=guard)).category == "security", action
        assert check(action, ctx(app="systemsettings", focused=theme)).level == ALLOW, action
    assert check(change, ctx(app="sechealthui", target=theme)).category == "security"
    assert check(change, ctx(app="systemsettings", title="Smart App Control", target=nameless)).category == "security"
    # pressing it only opens it, and then the entry asks
    assert check(CLICK, ctx(app="systemsettings", target=guard)).level == ALLOW
    assert check(CLICK, ctx(app="systemsettings", target=off, screen=[opened, off])).category == "security"
    assert check(CLICK, ctx(app="systemsettings", target=off, screen=[theme, off])).level == ALLOW


def test_a_button_without_a_name_needs_a_yes():
    assert press("") == CONFIRM


def test_ok_takes_its_meaning_from_the_dialog():
    text = Element(2, "text", "Permanently delete 4 files?")
    assert press("OK", screen=[text]) == CONFIRM
    assert press("OK", screen=[Element(2, "text", "Saved")]) == ALLOW


def test_closing_a_window_needs_a_yes_but_other_close_buttons_do_not():
    def close_at(x, y):
        target = Element(1, "button", "Close", actions=B, rect=Rect(x, y, 46, 32))
        window = Window(1, "Letter", "mail", rect=Rect(0, 0, 800, 600))
        return check(CLICK, Context(Snapshot(window, []), window, target)).level

    assert close_at(754, 0) == CONFIRM
    assert close_at(380, 500) == ALLOW and close_at(700, 300) == ALLOW


def test_keys_that_close_something_need_a_yes():
    for keys in ("alt+f4", "ctrl+w", "ctrl+f4", "ctrl+shift+w"):
        assert check(Action("key", keys=keys), ctx(app="photocraft")).level == CONFIRM, keys
    assert check(Action("key", keys="ctrl+w"), ctx(app="chrome")).level == ALLOW  # a tab can be opened again
    exit_button = Element(2, "button", "Exit", actions=B)
    assert check(Action("key", keys="enter"), ctx(focused=Element(1, "edit", "Name"), screen=[exit_button])).level == ALLOW


@pytest.mark.parametrize(
    ("url", "level"),
    [("https://mail.google.com/", ALLOW), ("bbc.co.uk/news", CONFIRM), ("https://www.google.com/search?q=tea", ALLOW),
     ("https://x.example/?d=secret", CONFIRM), ("https://x.example/" + "a" * 200, CONFIRM), ("https://x.example/#a", CONFIRM),
     ("file:///C:/x.exe", BLOCK), ("javascript:alert(1)", BLOCK), ("https://google.com@evil.example/", BLOCK),
     ("ms-settings:x", BLOCK), ("C:\\x.exe", BLOCK), ("https://a.example/x y", BLOCK), ("\\\\host\\share", BLOCK)],
)  # fmt: skip
def test_web_addresses(url, level):
    assert check(Action("browse", url=url), ctx()).level == level


def test_windows_security_prompts_are_never_answered():
    assert press("Yes", app="consent") == BLOCK


def test_guarded_apps_need_a_yes_for_anything():
    assert press("Copy", app="bitwarden") == CONFIRM


def test_passwords():
    secret = Element(1, "edit", "x", password=True)
    named = Element(1, "edit", "Master password")
    assert check(Action("set", id=1, text="a"), ctx(target=secret)).level == BLOCK
    assert check(Action("set", id=1, text="a"), ctx(target=named)).level == BLOCK
    assert check(Action("type", text="a"), ctx(focused=secret)).level == BLOCK
    assert check(Action("key", keys="a"), ctx(focused=secret)).level == BLOCK
    assert check(Action("read", id=1), ctx(target=secret)).level == BLOCK


def test_bank_details_need_a_yes():
    card = Element(1, "edit", "Card number")
    assert check(Action("set", id=1, text="1"), ctx(target=card)).level == CONFIRM


@pytest.mark.parametrize(
    ("command", "level"),
    [
        ("ls", CONFIRM), ("rm -rf /", BLOCK), ("rm -r -f ~", BLOCK), ("format C:", BLOCK), ("rd /s /q C:\\", BLOCK),
        ("Remove-Item C:\\ -Recurse -Force", BLOCK), ("rm -rf ./build", CONFIRM), ("mkfs.ext4 /dev/sda", BLOCK),
        ("rm -rf ~/", BLOCK), ("rm -rf --no-preserve-root /", BLOCK), ("rm -rf $HOME", BLOCK), ('sudo rm -rf "$HOME/"', BLOCK), ("rm --recursive --force /", BLOCK),
        ("rm -r -fo C:\\", BLOCK), ("Remove-Item C:\\ -r -fo", BLOCK), ("ri -r C:\\*", BLOCK), ("rmdir /s/q C:\\", BLOCK), ("del /f/s/q C:\\*.*", BLOCK),
        ("dd if=/dev/zero of=/dev/sda bs=1M", BLOCK), ("wipefs -a /dev/sda", BLOCK), ("cat x > /dev/nvme0n1", BLOCK), ("diskutil eraseDisk APFS X disk2", BLOCK),
        ("rm -rf ~/old", CONFIRM), ("rm -rf build && ls /", CONFIRM), ("rmdir /s /q C:\\Users\\me\\old", CONFIRM), ("dd if=a.iso of=b.iso", CONFIRM),
        ("dd if=/dev/sda of=/dev/null", CONFIRM), ("rm notes.txt", CONFIRM), ("Remove-Item C:\\old -Recurse", CONFIRM),
    ],
)  # fmt: skip
def test_terminals(command, level):
    assert check(Action("type", text=command), ctx(app="windowsterminal")).level == level


def test_enter():
    box = Element(1, "edit", "Message")
    send = Element(2, "button", "Send", actions=B)
    enter = Action("key", keys="enter")
    assert check(enter, ctx(focused=box)).level == ALLOW
    assert check(enter, ctx(focused=box, screen=[send])).level == CONFIRM
    assert check(enter, ctx(focused=box, app="slack")).level == CONFIRM
    assert check(enter, ctx(focused=send)).level == CONFIRM
    assert check(enter, ctx(focused=Element(1, "edit", "Search"), screen=[send])).level == ALLOW
    assert check(Action("key", keys="ctrl+enter"), ctx(focused=box)).level == CONFIRM
    assert check(Action("type", text="hi\n"), ctx(focused=box, screen=[send])).level == CONFIRM


@pytest.mark.parametrize(
    ("keys", "level"),
    [("ctrl+c", ALLOW), ("alt+f4", CONFIRM), ("win+r", CONFIRM), ("ctrl+alt+y", BLOCK), ("delete", CONFIRM), ("down", ALLOW)],
)
def test_keys(keys, level):
    assert check(Action("key", keys=keys), ctx()).level == level


def test_the_model_label_can_only_add_caution():
    send = Element(0, "button", "Send", actions=B)
    plain = Element(0, "button", "Bold", actions=B)
    at = {"x": 1, "y": 1}
    assert check(Action("click_at", label="harmless icon", **at), ctx(target=send)).level == CONFIRM
    assert check(Action("click_at", label="Send", **at), ctx(target=plain)).level == CONFIRM
    assert check(Action("click_at", label="Bold", **at), ctx(target=plain)).level == ALLOW
    assert check(Action("click_at", label="Bold", **at), ctx(target=None)).level == CONFIRM


def test_commands_need_a_yes_unless_the_user_trusted_them():
    call = Action("call", tool="mail.send")
    assert check(call, ctx()).level == CONFIRM
    assert check(call, ctx(safe=True)).level == ALLOW


def test_a_reflex_is_never_allowed_as_a_whole():
    # reflex.py checks each press as a click on what is there then; the whole loop has no verdict of its own
    assert check(Action("repeat", name="Next"), ctx(target=Element(1, "button", "Next", actions=B))).level == BLOCK


def web(address, title="Page - Google Chrome", field="Your text", *more):
    box = Element(1, "edit", field)
    return {"app": "chrome", "title": title, "focused": box, "screen": [Element(2, "edit", "Address and search bar", value=address), box, *more]}


@pytest.mark.parametrize(("where", "level"), [
    # chats in a browser. Many show no Send button
    (web("app.slack.com/client/T1/C2"), CONFIRM), (web("https://acme.slack.com/archives/C2"), CONFIRM), (web("web.whatsapp.com"), CONFIRM),
    (web("discord.com/channels/1/2"), CONFIRM), (web("https://teams.microsoft.com/v2/"), CONFIRM), (web("teams.cloud.microsoft"), CONFIRM),
    (web("mail.google.com/mail/u/0/#chat/dm/x"), CONFIRM), (web("https://www.messenger.com/t/1"), CONFIRM), (web("facebook.com/messages/t/1"), CONFIRM),
    (web("web.telegram.org/k/#1"), CONFIRM), (web("x.com/messages/1-2"), CONFIRM), (web("www.linkedin.com/messaging/thread/1"), CONFIRM),
    # an unknown page or app, where the field says it
    (web("chat.shop.example/help", field="Type a message"), CONFIRM), ({"app": "newchat", "focused": Element(1, "edit", "Write a message...")}, CONFIRM),
    # the address cannot be read, as in an app that a browser made of a page
    ({"app": "msedge", "title": "general - Slack", "focused": Element(1, "edit", "")}, CONFIRM),
    ({"app": "slack", "focused": Element(1, "group", "Editor")}, CONFIRM), ({"app": "slack"}, CONFIRM),
    # looking something up there sends nothing
    (web("app.slack.com/client/T1/C2", field="Search Acme"), ALLOW), (web("web.whatsapp.com", field="Search or start a new chat"), ALLOW),
    (web("discord.com/channels/1/2", field="Find or start a conversation"), ALLOW), ({"app": "slack", "focused": Element(1, "edit", "Search")}, ALLOW),
    # other pages, also about a chat
    (web("news.example/slack-raises-its-prices", "Slack raises its prices - Google Chrome"), ALLOW), (web("discord.com/blog"), ALLOW),
    (web("en.wikipedia.org/wiki/WhatsApp", "WhatsApp - Wikipedia"), ALLOW), (web("shop.example", field="Message on the card"), ALLOW),
    ({"app": "notepad", "focused": Element(1, "document", "Text editor")}, ALLOW), ({"app": "game", "focused": Element(1, "pane", "")}, ALLOW),
])  # fmt: skip
def test_enter_in_a_chat(where, level):
    assert check(Action("key", keys="enter"), ctx(**where)).level == level
    if level == ALLOW:
        assert check(Action("type", text="hi"), ctx(**where)).level == ALLOW


@pytest.mark.parametrize("app", ["whatsapp.root", "viber", "wechat", "weixin", "line", "discordptb", "mattermost", "beeper", "webex", "ciscocollabhost", "lync", "zoom.us"])
def test_enter_in_a_chat_app(app):
    assert check(Action("key", keys="enter"), ctx(app=app, focused=Element(1, "edit", ""))).category == "send"


def test_space_presses_a_button_too():
    space, send, bold = Action("key", keys="space"), Element(2, "button", "Send", actions=B), Element(3, "button", "Bold", actions=B)
    assert check(space, ctx(focused=send)).level == CONFIRM
    assert check(space, ctx(screen=[send, bold])).level == CONFIRM  # nobody knows what has the focus
    assert check(space, ctx(screen=[bold])).level == ALLOW
    assert check(space, ctx(focused=Element(1, "edit", "Your text"), screen=[send])).level == ALLOW


@pytest.mark.parametrize(("name", "level"), [
    ("Send", CONFIRM), ("Place order", CONFIRM), ("Order", CONFIRM), ("Pay now", CONFIRM), ("Delete account", CONFIRM), ("Real-time protection", CONFIRM), ("Leave", CONFIRM),
    ("Bold", ALLOW), ("Release notes", ALLOW), ("Trash", CONFIRM), ("Next page", ALLOW), ("The parcel you send has to be smaller than this box here", ALLOW),
])  # fmt: skip
def test_a_text_under_the_pointer_may_be_the_one_inside_a_button(name, level):
    """Windows names the innermost thing at a place. The model may have given no label, or one that says little."""
    unsaved = Element(2, "text", "You have unsaved changes")
    for label in ("", name.casefold()[:3]):
        found = check(Action("click_at", x=1, y=1, label=label), ctx(target=Element(0, "text", name), screen=[unsaved]))
        assert found.level == level, found


def test_a_text_without_words_says_nothing_about_what_is_there():
    assert not readable(Element(0, "text", "")) and readable(Element(0, "text", "Total")) and readable(Element(0, "button", "", actions=B))


def test_turn_off_camera_does_not_say_whose():
    """In a call it is your own. In an app for the cameras at home it is one of those."""
    assert press("Turn off camera") == CONFIRM


def test_no_file_that_can_run_passes_as_a_plain_file_name():
    from groundjump.core.safety_words import FILE_NAME, PROGRAM_ENDINGS

    assert not [ending for ending in PROGRAM_ENDINGS if FILE_NAME.fullmatch(f"payment.{ending}")]


@pytest.mark.parametrize(("before", "after", "same"), [
    ("Your PC will restart in 25 seconds", "Your PC will restart in 9 seconds", True),
    ("Restart? 2 seconds left", "Restart? 1 second left", True),
    ("Delete 1 draft?", "Delete 4,212 drafts?", False),
    ("Delete the last 5 minutes?", "Delete the last 60 minutes?", False),
    ("Pay with a 10% tip?", "Pay with a 20% tip?", False),
])  # fmt: skip
def test_a_countdown_does_not_take_a_yes_back_but_another_number_does(before, after, same):
    button = Element(1, "button", "Restart now", actions=B)
    asked, again = (check(CLICK, ctx(target=button, screen=[button, Element(2, "text", text)])) for text in (before, after))
    assert asked.level == again.level == CONFIRM and asked.about
    assert asked.same_question(again) is same
