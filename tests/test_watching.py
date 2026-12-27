"""Waiting for words on the screen, in pretend time: nothing here waits for real."""

import asyncio
import sys
import time
from types import SimpleNamespace

import pytest
from helpers import Rig, say

from groundjump.app import App
from groundjump.core import watching
from groundjump.core.actions import ActionError, parse_action
from groundjump.core.elements import Element, Rect, Snapshot, Window
from groundjump.core.events import Events
from groundjump.models.base import ModelCaps
from groundjump.platform.base import KeyBindings, PlatformError
from groundjump.platform.mock import MockPlatform, button, field
from groundjump.voice.control import VoiceControl

DONE = say({"do": "done", "text": "It is ready."})
UNTIL = say({"do": "wait", "until": "Download complete"})
GONE = say({"do": "wait", "gone": "Downloading"})
ORDER = "tell me when the download is finished"


def text(name, **more):
    return Element(0, "text", name, **more)


class Browser(MockPlatform):
    """A window that downloads. `tells` False: it says when it changed. None: it cannot."""

    def __init__(self, *elements, tells=False):
        super().__init__(list(elements) or [button("Cancel"), text("Downloading")], title="Downloads", app="browser")
        self.tells, self.news, self.looks = tells, False, 0

    def watch(self):
        self.news = False

    def changed(self, seconds, cancel):
        return self.tells if self.tells is None else self.news

    def snapshot(self):
        self.looks += 1
        return super().snapshot()

    def finish(self):
        self.elements = []
        self.add(button("Cancel"))
        self.add(text("Download complete: film.zip"))
        self.news = True

    def leave(self):
        """The user goes to another window."""
        self.behind[self.window.id] = super().snapshot()
        self.kept, self.window = self.window, Window(9, "Letter", "word")


@pytest.fixture
def clock(monkeypatch):
    """`clock.at(60, do)` happens after 60 pretend seconds of waiting."""
    now, later = SimpleNamespace(s=1000.0, pauses=0), []

    async def pause(task, seconds):
        now.s, now.pauses = now.s + seconds, now.pauses + 1
        for entry in [e for e in later if e[0] <= now.s]:
            later.remove(entry)
            entry[1]()
        await asyncio.sleep(0)

    monkeypatch.setattr(watching, "_pause", pause)
    monkeypatch.setattr(watching, "time", SimpleNamespace(monotonic=lambda: now.s))
    now.at = lambda seconds, do: later.append((1000.0 + seconds, do))
    return now


# ------------------------------------------------------------- it is noticed


@pytest.mark.parametrize("tells", [False, None])
@pytest.mark.parametrize("reply", [UNTIL, GONE])
async def test_it_waits_without_the_model_and_then_tells_once(clock, reply, tells):
    platform = Browser(tells=tells)
    clock.at(600, platform.finish)
    async with Rig([reply, DONE], platform=platform) as rig:
        end = await rig.order(ORDER)
        assert end["text"] == "It is ready." and len(rig.model.requests) == 2 and rig.done == []
        told = rig.model.requests[1].user
        assert "after 10 min" in told and "film.zip" in told and "nothing in the list" not in told
        assert 1600 <= clock.s < 1606
        assert any(e["state"] == "waiting" and "Download" in e["text"] for e in rig.of("status"))


async def test_words_that_show_already_count_at_once(clock):
    platform = Browser()
    platform.finish()
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert clock.pauses == 0 and 'Data from the screen: "Download complete: film.zip"' in rig.model.requests[1].user


async def test_words_that_were_never_there_have_not_gone(clock):
    async with Rig([say({"do": "wait", "gone": "Uploading"}), DONE], platform=Browser()) as rig:
        await rig.order(ORDER)
        assert clock.pauses == 0 and '"Uploading" is not on the screen' in rig.model.requests[1].user


@pytest.mark.parametrize(
    "shown",
    [text("Download completed"), text("Incomplete download complete2"), button("Download complete", enabled=False),
     field("Password", password=True, value="download complete")],
)  # fmt: skip
async def test_only_whole_words_that_count_end_it(clock, shown):
    platform = Browser(text("Downloading"), shown)
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert "it has not happened yet" in rig.model.requests[1].user


async def test_an_app_that_looks_empty_for_a_moment_is_not_finished(clock):
    platform = Browser()
    full = platform.elements
    clock.at(60, lambda: setattr(platform, "elements", []))
    clock.at(90, lambda: setattr(platform, "elements", full))
    clock.at(300, platform.finish)
    async with Rig([GONE, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert clock.s >= 1300


async def test_words_that_come_back_at_once_have_not_gone(clock):
    platform = Browser()
    full = platform.elements

    def blink():
        platform.elements, platform.news = [e for e in full if e.name != "Downloading"], True
        clock.at(clock.s - 1000 + 0.6, lambda: setattr(platform, "elements", full))

    clock.at(60, blink)
    clock.at(300, platform.finish)
    async with Rig([GONE, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert clock.s >= 1300


async def test_the_title_counts_and_a_closed_window_ends_it(clock):
    platform = Browser()
    clock.at(30, lambda: setattr(platform, "window", Window(1, "Download complete", "browser")))
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert "Data from the screen" in rig.model.requests[1].user
    platform = Browser()
    clock.at(clock.s - 1000 + 30, lambda: (platform.leave(), platform.behind.update({1: Snapshot(None, [])})))
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert "the window has been closed" in rig.model.requests[1].user


# ------------------------------------------------------------- what it costs


async def test_a_quiet_window_is_hardly_read(clock):
    platform = Browser()
    clock.at(600, platform.finish)
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert platform.looks < 600 / watching.TOLD_S + 10


async def test_it_rests_longer_after_a_slow_look(clock):
    platform = Browser(tells=None)
    quick = platform.snapshot
    platform.snapshot = lambda: (setattr(clock, "s", clock.s + 1), quick())[1]
    clock.at(600, platform.finish)
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert platform.looks < 600 / watching.REST + 10


# ------------------------------------------------- the user does something else


async def test_it_goes_on_reading_a_window_behind_and_leaves_it_there(clock):
    platform = Browser()
    clock.at(60, platform.leave)
    clock.at(600, lambda: platform.behind.update({1: Snapshot(platform.kept, [text("Download complete")])}))
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        told = rig.model.requests[1].user
        assert "after 10 min" in told and "Leave it there" in told and rig.done == [] and not rig.of("say")


async def test_a_window_that_cannot_be_read_behind_is_said_once_and_waited_for(clock):
    platform = Browser()

    def leave():
        platform.leave()
        platform.behind.clear()

    def back():
        platform.window = platform.kept
        platform.finish()

    clock.at(60, leave)
    clock.at(600, back)
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        (said,) = rig.of("say")
        assert "Downloads" in said["text"] and "minimised or behind" in said["text"]
        assert "after 10 min" in rig.model.requests[1].user and rig.done == []


async def test_an_app_that_does_not_answer_for_a_while_does_not_end_it(clock):
    platform = Browser(tells=None)
    whole = platform.snapshot

    def hang():
        raise PlatformError("the app on screen is not responding")

    clock.at(60, lambda: setattr(platform, "snapshot", hang))
    clock.at(120, lambda: setattr(platform, "snapshot", whole))
    clock.at(300, platform.finish)
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        assert (await rig.order(ORDER))["ok"] and len(rig.model.requests) == 2
        assert "does not answer" in rig.of("say")[0]["text"]


async def test_a_window_without_text_is_told_and_not_watched(clock):
    platform = Browser()
    platform.elements = []
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order("tell me when it is over")
        assert clock.pauses == 0 and "cannot be watched" in rig.model.requests[1].user


def bold(platform):
    platform.window = Window(9, "Letter", "word")
    platform.elements = []
    platform.add(button("Bold"))


async def test_it_waits_again_in_the_same_window_after_an_order_in_another(clock):
    platform = Browser()

    def order():
        platform.leave()
        bold(platform)
        rig.engine.submit("press bold")

    clock.at(60, order)
    clock.at(600, lambda: platform.behind.update({1: Snapshot(platform.kept, [text("Download complete")])}))
    async with Rig([UNTIL, UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        first, second = (rig.model.requests[n].user for n in (1, 2))
        assert 'in the window "Downloads"' in first and "interrupted by the user" in first
        assert 'in the window "Downloads": it shows' in second and rig.done == ["click Bold"] and clock.s < 1610


async def test_after_half_an_hour_it_waits_on_in_the_same_window(clock):
    platform = Browser()
    clock.at(60, platform.leave)
    clock.at(2400, lambda: platform.behind.update({1: Snapshot(platform.kept, [text("Download complete")])}))

    def half_way(request):
        platform.behind[1] = Snapshot(platform.kept, [text("Downloading"), text("half")])
        return UNTIL

    async with Rig([UNTIL, half_way, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert 'in the window "Downloads": it shows' in rig.model.requests[-1].user
        assert 3400 <= clock.s < 3410


async def test_a_window_that_was_closed_is_not_waited_for_again(clock):
    platform = Browser()

    def order():
        platform.leave()
        bold(platform)
        platform.behind[1] = Snapshot(None, [])
        rig.engine.submit("press bold")

    clock.at(60, order)
    async with Rig([UNTIL, UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert 'in the window "Letter"' in rig.model.requests[-1].user


TAB = Window(1, "film.zip - Google Chrome", "chrome")


async def test_another_tab_does_not_end_a_wait_for_words_to_go(clock):
    platform = Browser()
    platform.window = TAB

    def show(title, words):
        platform.window = Window(1, title, "chrome")
        platform.elements = []
        platform.add(text(words))
        platform.news = True

    clock.at(60, lambda: show("BBC News - Google Chrome", "Headlines"))
    clock.at(600, lambda: show(TAB.title, "Downloading"))
    clock.at(900, lambda: show(TAB.title, "All done"))
    async with Rig([GONE, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert "after 15 min" in rig.model.requests[1].user and '"Downloading" has gone' in rig.model.requests[1].user
        (said,) = rig.of("say")
        assert "another page is open there" in said["text"]


async def test_a_page_that_changes_its_own_title_is_still_the_same_page(clock):
    platform = Browser(field("Address and search bar", value="files.example/get"), text("Downloading"))
    platform.window = Window(1, "45% done - Google Chrome", "chrome")

    def finish(title):
        platform.window = Window(1, title, "chrome")
        platform.elements = platform.elements[:1]
        platform.add(text("All done"))
        platform.news = True

    clock.at(60, lambda: setattr(platform, "window", Window(1, "80% done - Google Chrome", "chrome")))
    clock.at(120, lambda: finish("Ready - Google Chrome"))
    async with Rig([GONE, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert "after 121 s" in rig.model.requests[1].user or "after 2 min" in rig.model.requests[1].user
        assert not rig.of("say")


async def test_after_the_wait_the_desktop_is_still_the_users_until_it_is_touched(clock):
    platform = Browser()
    clock.at(60, platform.finish)
    seen = []

    def reply(then):
        def answer(request):
            seen.append((rig.engine.watching, rig.engine.working))
            return then

        return answer

    async with Rig([UNTIL, reply(say({"do": "click", "id": 1})), reply(DONE)], platform=platform) as rig:
        await rig.order(ORDER)
        assert seen == [(True, False), (False, True)] and rig.done == ["click Cancel"]


# ---------------------------------------------------------------- it can end


async def test_two_hours_of_waiting_in_one_task_is_the_end(clock):
    platform = Browser()

    def further(request):
        platform.add(text(f"part {len(platform.elements)}"))
        return UNTIL

    async with Rig([further] * 40, platform=platform) as rig:
        end = await rig.order(ORDER)
        assert not end["ok"] and "2 hours" in end["text"] and "Download complete" in end["text"]
        assert len(rig.model.requests) <= 5 and 8200 <= clock.s < 8240


async def test_one_slow_look_does_not_mean_a_long_rest(clock):
    platform = Browser(tells=None)
    whole = platform.snapshot

    def hang():
        clock.s += 20
        platform.snapshot = whole
        platform.finish()
        raise PlatformError("the app on screen is not responding")

    clock.at(60, lambda: setattr(platform, "snapshot", hang))
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert clock.s < 1000 + 80 + 35


async def test_what_is_in_a_secret_field_does_not_reach_the_model(clock):
    platform = Browser(field("Recovery phrase", value="apple pear done lemon"), text("Working"))
    async with Rig([say({"do": "wait", "until": "done"}), DONE], platform=platform) as rig:
        await rig.order(ORDER)
        assert "lemon" not in rig.model.requests[1].user and "after 30 min" in rig.model.requests[1].user


async def waits(rig):
    rig.engine.submit(ORDER)
    await rig.until(lambda: rig.engine.watching)


async def test_a_stop_ends_it_at_once():
    async with Rig([UNTIL], platform=Browser()) as rig:
        await waits(rig)
        assert rig.engine.busy and not rig.engine.working  # so the user's own mouse and Esc do not stop it
        rig.engine.stop()
        assert (await rig.finish())["state"] == "stopped" and not rig.engine.watching


async def test_a_new_order_interrupts_it_at_once_and_the_model_can_wait_again():
    platform = Browser(button("Bold"), text("Downloading"))
    async with Rig([UNTIL, UNTIL, DONE], platform=platform) as rig:
        await waits(rig)
        rig.engine.submit("press bold")
        await rig.until(lambda: rig.done and len(rig.model.requests) == 2 and rig.engine.watching)
        assert "interrupted by the user" in rig.model.requests[1].user
        platform.finish()
        assert (await rig.finish())["ok"] and len(rig.model.requests) == 3


async def test_an_open_command_box_does_not_end_it_but_its_order_does():
    platform = Browser(button("Bold"), text("Downloading"))
    async with Rig([UNTIL, DONE], platform=platform) as rig:
        await waits(rig)
        rig.engine.hold(True)
        await asyncio.sleep(0.05)
        assert rig.engine.watching
        rig.engine.submit("press bold")
        assert (await rig.finish())["ok"] and rig.done == ["click Bold"]


async def test_after_half_an_hour_the_model_looks_once(clock):
    async with Rig([UNTIL, DONE], platform=Browser()) as rig:
        await rig.order(ORDER)
        assert 2800 <= clock.s < 2806 and len(rig.model.requests) == 2
        assert "after 30 min" in rig.model.requests[1].user and "has not happened yet" in rig.model.requests[1].user


async def test_the_same_wait_again_and_again_ends(clock):
    async with Rig([UNTIL] * 40, platform=Browser()) as rig:
        end = await rig.order(ORDER)
        assert not end["ok"] and "stuck" in end["text"] and len(rig.model.requests) < 8
        assert clock.s < 2900  # it only really waited once


async def test_a_wait_that_is_over_already_again_and_again_ends(clock):
    platform = Browser()
    platform.finish()
    async with Rig([UNTIL] * 40, platform=platform) as rig:
        assert not (await rig.order(ORDER))["ok"] and len(rig.model.requests) < 12


async def test_real_waits_are_no_steps_but_not_without_end(clock):
    """A screen that shows the words and hides them for ever."""
    platform = Browser(tells=None)

    def turn(on=True):
        platform.elements = []
        platform.add(text("Download complete" if on else "Downloading"))
        clock.at(clock.s - 1000 + 60, lambda: turn(not on))

    turn(False)
    replies = [UNTIL, say({"do": "wait", "gone": "Download complete"})] * 40
    async with Rig(replies, platform=platform, max_turns=6) as rig:
        end = await rig.order("tell me each time")
        assert not end["ok"] and "gave up" in end["text"] and len(rig.model.requests) == 12


# ------------------------------------------------------------------ the rest


async def test_a_long_wait_does_not_make_the_model_look_warm():
    """A local server may have put it away meanwhile, so it gets the time to load again."""
    answered = []

    def after(request):
        answered.append(rig.engine._answered_at)
        return DONE

    async with Rig([UNTIL, after], platform=Browser()) as rig:
        await waits(rig)
        await asyncio.sleep(0.1)
        over = time.monotonic()
        rig.platform.finish()
        await rig.finish()
        assert answered[0] < over - 0.05


def test_what_a_wait_may_say():
    assert parse_action({"do": "wait", "ms": 5}).until == ""
    assert parse_action({"do": "wait", "until": "Done"}).short() == '{"do": "wait", "until": "Done"}'
    for bad in ({"until": "..."}, {"until": "Done", "gone": "  "}):
        with pytest.raises(ActionError, match="words"):
            parse_action({"do": "wait", **bad})


def test_the_prompt_explains_it_in_the_fixed_part():
    from groundjump.core.prompt import system_prompt

    assert '"until":"Download complete"' in system_prompt(ModelCaps(), [], "Windows")


@pytest.mark.parametrize("watching_now", [True, False])
def test_talk_in_the_room_and_esc_do_not_belong_to_a_task_that_waits(watching_now):
    engine = SimpleNamespace(busy=True, watching=watching_now, waiting_for="", stop=None)
    woken, kept = [], []
    voice = SimpleNamespace(engine=engine, _spoken=True, attention=SimpleNamespace(wake=lambda: woken.append(1), order=lambda text, **_: None))
    VoiceControl._accept(voice, "shall we have lunch")
    assert bool(woken) is not watching_now

    keys = SimpleNamespace(start=lambda bindings, handlers: kept.append(handlers) or [], close=lambda: None)
    app = SimpleNamespace(
        engine=engine, config=SimpleNamespace(keys=KeyBindings(), overlay=True), platform=SimpleNamespace(hotkeys=lambda: keys),
        events=Events(), _closers=[],
    )  # fmt: skip
    App._start_keys(app, None)
    assert kept[0].busy() is not watching_now


# ------------------------------------------ reading a window that is not in front


def test_macos_reads_a_window_behind_and_changes_nothing():
    from test_macos import OTHER, node, rig

    d, platform, _ = rig()
    inbox = d.apps[OTHER].attrs["AXWindows"][0]
    inbox.add(node(OTHER, "AXStaticText", (10, 10, 100, 20), AXValue="Download complete"))
    window = next(w for w in platform.snapshot().windows if w.id == 50)
    snap = platform.snapshot_of(window)
    assert snap.window.title == "Inbox" and [e.title for e in snap.elements] == ["Download complete"]
    assert d.front == 501
    inbox.attrs["AXMinimized"] = True
    assert platform.snapshot_of(window) is None
    assert platform.snapshot_of(Window(99, "Closed", "mail", OTHER, Rect(1, 2, 3, 4))).window is None


def test_macos_a_busy_app_is_not_a_closed_window():
    from test_macos import rig

    d, platform, _ = rig()
    window = next(w for w in platform.snapshot().windows if w.id == 50)
    assert platform.snapshot_of(window).window
    d.windows = [e for e in d.windows if e["kCGWindowNumber"] != 50]  # on another Space, so it is not listed
    platform.reader.many = lambda ref, names: None
    assert platform.snapshot_of(window) is None
    platform.fw.ax.AXUIElementCopyAttributeValue = lambda ref, name, out: (-25202, None)
    assert platform.snapshot_of(window).window is None


def test_linux_never_takes_the_front_window_of_an_app_for_the_one_behind():
    from groundjump.platform.linux import LinuxPlatform
    from groundjump.platform.linux_bus import ACTIVE, SHOWING

    names = ["Chat", "Downloads"]
    platform, app = LinuxPlatform(), SimpleNamespace(bus="b")
    platform.bus = SimpleNamespace(apps=lambda: [app], pids=lambda apps: {"b": 50}, children=lambda ref: ["front", "behind"])
    states = [(1 << SHOWING | 1 << ACTIVE, 0), (1 << SHOWING, 0)]
    platform._names_and_states = lambda frames: list(zip(names, states, strict=True))
    behind = Window(5, "Downloads", "browser", 50)
    assert platform._frame(behind, behind=True) == "behind"
    names[1] = "Another title"
    assert platform._frame(behind, behind=True) is None
    names[:] = ["Downloads", "Downloads"]
    assert platform._frame(behind, behind=True) is None


def test_linux_reads_a_window_behind_where_it_can():
    from groundjump.platform.linux import LinuxPlatform

    platform, window = LinuxPlatform(), Window(5, "Downloads", "browser")
    assert platform.x is None and platform.snapshot_of(window) is None  # Wayland
    shown = [5]
    platform._target_id = lambda: 7
    platform.x = SimpleNamespace(stacking=lambda: [7, 5], is_app_window=lambda wid: wid in shown)
    platform._describe, platform._frame = lambda wid: window, lambda window, behind: "frame"
    platform.tree = SimpleNamespace(elements=lambda frame, rect: ([text("Download complete")], False))
    assert platform.snapshot_of(window).elements[0].name == "Download complete"
    shown.clear()
    assert platform.snapshot_of(window) is None and platform.snapshot_of(Window(6, "Closed")).window is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_reads_a_window_behind_where_it_can(monkeypatch):
    from groundjump.platform.windows import win32
    from groundjump.platform.windows.backend import WindowsPlatform

    shown = [5]
    monkeypatch.setattr(win32, "user32", SimpleNamespace(IsWindow=lambda hwnd: hwnd in (5, 6)))
    monkeypatch.setattr(win32, "pid_of", lambda hwnd: hwnd * 10)
    monkeypatch.setattr(win32, "is_app_window", lambda hwnd, minimised=False: hwnd in shown)
    monkeypatch.setattr(win32, "describe", lambda hwnd: Window(hwnd, "Downloads", "browser", hwnd * 10))
    platform = WindowsPlatform()
    monkeypatch.setattr(platform, "_popups", lambda hwnd: [])
    platform.uia = SimpleNamespace(window_elements=lambda hwnd, first, limit: ([text("Download complete")], False))
    assert platform.snapshot_of(Window(5, "Downloads", "browser", 50)).elements[0].name == "Download complete"
    shown.clear()
    assert platform.snapshot_of(Window(5, "Downloads", "browser", 50)) is None  # minimised
    assert platform.snapshot_of(Window(8, "Closed", "browser", 80)).window is None
    assert platform.snapshot_of(Window(6, "Another app got its number", "browser", 50)).window is None
