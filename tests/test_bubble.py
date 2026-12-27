"""The bubble beside the cursor: where it goes, how it behaves and what it says. No screen needed."""

import math
import random

import pytest

from groundjump.overlay.character import HAPPY_SECONDS, SLEEPY_AFTER, Character, Speech, speech, words
from groundjump.overlay.droplet import outline
from groundjump.overlay.follow import KEEP_OUT, Follow, settle, speech_box, whole
from groundjump.overlay.layout import inside, overlap

MAIN, LEFT = (0, 0, 2560, 1400), (-1080, 0, 1080, 1880)
CARD = (420.0, 110.0)


def screen_at(point):
    return LEFT if point[0] < 0 else MAIN


class Hand:
    """A pretend mouse, and the bubble that goes with it."""

    def __init__(self, at, fps=64):
        self.at, self.now, self.part = at, 0.0, 1 / fps
        self.follow = Follow(at, 1.0)
        self.spots = []

    def rest(self, seconds, **how):
        return self.move(self.at, seconds, **how)

    def move(self, to, seconds, **how):
        start, frames = self.at, max(round(seconds / self.part), 1)
        for n in range(1, frames + 1):
            self.now += self.part
            self.at = tuple(a + (b - a) * n / frames for a, b in zip(start, to, strict=True))
            self.spots.append(self.follow.step(self.now, self.part, self.at, screen_at, **how))
            assert math.dist(self.spots[-1].middle, self.at) >= KEEP_OUT - 0.01  # never under the cursor
        return self.spots[-1]


# ------------------------------------------------------------------ the place


def test_it_trails_the_mouse_and_settles_beside_it():
    hand = Hand((300, 300))
    still = hand.rest(0.5)
    assert 30 < math.dist(still.middle, hand.at) < 60
    moving = hand.move((1500, 600), 0.4)
    assert math.dist(moving.middle, hand.at) > 100  # behind, not glued to it
    assert hand.rest(1.0).middle == hand.rest(0.1).middle or math.dist(hand.spots[-1].middle, hand.at) < 60
    assert max(spot.middle[0] for spot in hand.spots) > hand.spots[-1].middle[0] + 1  # it swings past a little


def test_it_moves_the_same_at_any_frame_rate():
    ends = []
    for fps in (30, 64, 144):
        hand = Hand((300, 300), fps)
        hand.move((900, 300), 0.3)
        ends.append(hand.rest(0.2).middle)
    assert max(math.dist(ends[0], end) for end in ends) < 12


def test_it_stays_on_the_screen_also_left_of_the_main_one():
    for at in ((-5, 1870), (-1075, 5), (2550, 1390), (3, 3), (2550, 5)):
        hand = Hand((at[0] / 2, at[1] / 2) if at[0] > 0 else (-500, 900))
        hand.move(at, 0.3)
        spot = hand.rest(1.0, size=CARD)
        box = whole(spot.middle, spot.side, CARD, 1.0)
        assert math.dist(inside(box, screen_at(at))[:2], box[:2]) < 2, at
        assert not overlap(speech_box(spot.middle, spot.side, CARD, 1.0), (*at, 1, 1))


def test_there_is_room_for_a_large_card_in_the_middle_of_a_screen():
    size = (900.0, 600.0)
    middle, side = settle((960, 520), size, (0, 0, 1920, 1040), 1.0)
    box = whole(middle, side, size, 1.0)
    assert inside(box, (0, 0, 1920, 1040)) == box and not overlap(box, (950, 510, 20, 20))


def test_words_to_read_stand_still_while_the_mouse_moves_near_them():
    hand = Hand((800, 600))
    before = hand.rest(1.0, size=CARD, calm=True).middle
    for to in ((700, 500), (780, 640), (760, 560)):
        hand.move(to, 0.2, size=CARD, calm=True)
    assert math.dist(hand.rest(0.5, size=CARD, calm=True).middle, before) < 1


def test_words_to_read_come_along_once_the_mouse_rests_far_away():
    hand = Hand((800, 600))
    hand.rest(1.0, size=CARD, calm=True)
    hand.move((-600, 900), 0.5, size=CARD, calm=True)
    spot = hand.rest(1.5, size=CARD, calm=True)
    assert math.dist(spot.middle, hand.at) < 60


def test_words_step_aside_for_the_cursor():
    hand = Hand((800, 600))
    spot = hand.rest(1.0, size=CARD, calm=True)
    x, y, wide, high = speech_box(spot.middle, spot.side, CARD, 1.0)
    assert hand.move((x + wide / 2, y + high / 2), 0.15, size=CARD, calm=True).covered
    spot = hand.rest(1.0, size=CARD, calm=True)
    assert not spot.covered and not overlap(speech_box(spot.middle, spot.side, CARD, 1.0), (*hand.at, 1, 1))


def test_it_keeps_off_the_button_it_asks_about():
    button = (830, 620, 120, 40)
    middle, side = settle((800, 600), CARD, MAIN, 1.0, avoid=[button])
    assert not overlap(whole(middle, side, CARD, 1.0), button)


@pytest.mark.parametrize("size", [(490.0, 100.0), (585.0, 130.0)])
@pytest.mark.parametrize("now", [(1, 1), (-1, 1), (1, -1), (-1, -1)])
def test_it_does_not_leave_for_a_corner_while_a_side_has_room(size, now):
    middle, side = settle((430, 396), size, (0, 0, 1200, 700), 1.7, now)  # room on the right, none on the left
    assert side[0] == 1
    assert math.dist(middle, (430, 396)) < 60 * 1.7


@pytest.mark.parametrize("scale", [1.0, 1.5, 1.7, 2.0])
def test_it_is_beside_the_cursor_all_over_the_screen_at_any_scaling(scale):
    screen, size = (-200 * scale, 0, 1200 * scale, 700 * scale), (340 * scale, 80 * scale)
    for x in (-199, -150, 100, 253, 400, 550, 700, 950, 999):
        for y in (1, 40, 120, 233, 350, 580, 660, 699):
            for now in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                cursor = x * scale, y * scale
                middle, side = settle(cursor, size, screen, scale, now)
                box, text = whole(middle, side, size, scale), speech_box(middle, side, size, scale)
                assert math.dist(inside(box, screen)[:2], box[:2]) < 0.01, (cursor, now)
                assert not overlap(text, (cursor[0] - 12 * scale, cursor[1] - 12 * scale, 24 * scale, 24 * scale))
                assert KEEP_OUT * scale <= math.dist(middle, cursor) < 110 * scale, (cursor, now)


@pytest.mark.parametrize("scale", [1.0, 1.5, 1.7, 2.0])
def test_it_is_below_or_above_the_cursor_when_neither_side_has_room(scale):
    screen, size = (0, 0, 600 * scale, 1000 * scale), (400 * scale, 80 * scale)
    for y in (5, 300, 500, 700, 995):
        cursor = 300 * scale, y * scale
        middle, side = settle(cursor, size, screen, scale)
        x, top, wide, high = whole(middle, side, size, scale)
        gap = max(top - cursor[1], cursor[1] - top - high)
        assert 20 * scale < gap < 30 * scale, y
        assert inside((x, top, wide, high), screen) == pytest.approx((x, top, wide, high))


@pytest.mark.parametrize("scale", [1.0, 1.5, 1.7, 2.0])
def test_it_keeps_off_the_button_near_an_edge_too(scale):
    screen, size = (0, 0, 1200 * scale, 700 * scale), (340 * scale, 80 * scale)
    for x, y in ((253, 233), (1100, 350), (600, 660), (60, 60)):
        for side in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            button = ((x + side[0] * 90 - 50) * scale, (y + side[1] * 40 - 15) * scale, 100 * scale, 30 * scale)
            middle, at = settle((x * scale, y * scale), size, screen, scale, side, [button])
            assert not overlap(whole(middle, at, size, scale), button), (x, y, side)


@pytest.mark.parametrize("scale", [1.0, 1.5, 1.7, 2.0])
def test_it_leaves_most_of_the_button_free_wherever_that_is(scale):
    size, screen, rng = (420 * scale, 110 * scale), (0, 0, 1920, 1040), random.Random(1)
    for _ in range(3000):
        x, y = rng.uniform(0, 1920), rng.uniform(0, 1040)
        at = x + rng.uniform(-200, 80) * scale, y + rng.uniform(-100, 60) * scale, 120 * scale, 40 * scale
        button = inside(at, screen)
        middle, side = settle((x, y), size, screen, scale, rng.choice([(1, 1), (-1, 1), (1, -1), (-1, -1)]), [button])
        assert overlap(whole(middle, side, size, scale), button) < button[2] * button[3] / 2, (x, y)


def test_it_stays_when_groundjump_borrows_the_mouse():
    hand = Hand((300, 300))
    before = hand.rest(1.0).middle
    hand.at = (1800, 900)
    hand.rest(0.3, patience=0.7)
    hand.at = (300, 300)
    assert math.dist(hand.rest(0.3, patience=0.7).middle, before) < 1
    hand.at = (1800, 900)  # this time it stays there
    assert math.dist(hand.rest(2.0, patience=0.7).middle, hand.at) < 60


# -------------------------------------------------------------- the character


def live(character, start, seconds, speed=(0.0, 0.0), watch=(1.0, 0.0)):
    looks = []
    for n in range(round(seconds * 64)):
        looks.append(character.step(start + n / 64, 1 / 64, speed, (-38.0, -34.0), watch))
    return looks


def test_it_is_glad_when_the_work_is_done_and_hops_when_it_asks():
    it = Character(rng=random.Random(1))
    live(it, 0, 1)
    it.feel("acting", 1)
    assert live(it, 1, 1, watch=(50, 0))[-1].look[0] > 0.8  # watches the pointer
    it.feel("confirm", 2)
    asked = live(it, 2, 1, watch=(50, 0))
    assert min(look.shift[1] for look in asked) < -0.2 and asked[-1].look[0] < 0  # and then looks at the user
    it.feel("idle", 3)
    glad = live(it, 3, HAPPY_SECONDS + 1)
    assert glad[10].smile and not glad[-1].smile


def test_it_shakes_its_head_at_a_problem():
    it = Character()
    it.feel("error", 0)
    sway = [look.shift[0] for look in live(it, 0, 1)]
    assert min(sway) < -0.1 and max(sway) > 0.1 and sway[-1] == 0


def test_it_dozes_off_and_wakes_up():
    it = Character()
    assert not it.asleep(SLEEPY_AFTER - 1) and it.asleep(SLEEPY_AFTER + 1)
    asleep = live(it, SLEEPY_AFTER + 1, 1)[-1]
    it.feel("listening", SLEEPY_AFTER + 2)
    awake = live(it, SLEEPY_AFTER + 2, 1)[-1]
    assert asleep.eyes == 0 and awake.eyes > 1 and awake.size > asleep.size * 1.5


def test_it_is_not_redrawn_all_the_time_while_it_waits():
    it = Character(rng=random.Random(1))
    live(it, 0, 3)
    looks = live(it, 3, 4)
    assert sum(a != b for a, b in zip(looks, looks[1:], strict=False)) < len(looks) / 5


def test_without_animations_it_only_moves_along():
    it = Character(lively=False)
    live(it, 0, 1)
    it.feel("confirm", 1)
    looks = live(it, 1, 4, speed=(2000.0, 0.0))[64:]
    assert {(look.shift, look.stretch, look.wobble, look.eyes) for look in looks} == {((0.0, 0.0), 0.0, 0.0, 1.25)}


def test_a_moving_droplet_has_a_tail_behind_it():
    it = Character()
    fast = live(it, 0, 1, speed=(2500.0, 0.0))[-1]
    xs = [x for x, _ in outline(fast, 17.0)]
    assert -min(xs) > 1.4 * max(xs)
    assert all(math.hypot(x, y) < 46 for x, y in outline(fast, 17.0 * 1.2))  # fits in its picture


# ------------------------------------------------------------------ the words

KEYS = {"talk": "f9", "approve": "ctrl+alt+y", "deny": "ctrl+alt+n"}


def said(state, text="", message="", *, listening="open", hint=False, card=None, yours=False):
    mood, title, detail = words(state, text, message, listening, "groundjump", KEYS)
    return mood, speech(mood, title, detail, message=bool(message), hint=hint, card=card, yours=yours)


def test_it_says_nothing_when_there_is_nothing_new():
    assert said("idle") == ("idle", None)
    assert said("idle", listening="muted") == ("muted", None)
    hint = said("idle", hint=True)[1]
    assert "groundjump" in hint.detail and "F9" in hint.detail


def test_captions_go_along_but_questions_and_answers_stand_still():
    assert said("acting", "Press New Game")[1] == Speech("Press New Game")
    assert said("thinking")[1] == Speech("Thinking")
    question = said("confirm", "OK to press Send?", card=("It is 30 degrees.", 2))[1]
    assert question.calm and question.title == "OK to press Send?" and "ctrl+alt+y" in question.detail
    assert said("asking", "Which Andrew?")[1] == Speech("Which Andrew?", calm=True)
    assert said("thinking", card=("It is 30 degrees.", 4))[1] == Speech("It is 30 degrees.", step=4, calm=True)
    assert said("idle", message="Stopped.")[1] == Speech("Stopped.", calm=True)


def test_a_key_that_does_not_work_is_not_offered():
    def hint(listening, **keys):
        return words("confirm", "OK?", "", listening, "Bob", {"approve": "", "deny": "", **keys})[2]

    assert hint("open", deny="ctrl+alt+n") == 'Say "Bob, yes".  No: ctrl+alt+n'
    assert hint("open") == 'Say "Bob, yes".'
    assert hint("push", talk="f9", approve="ctrl+alt+y") == "Hold F9 and say yes, or ctrl+alt+y."
    assert hint("push", talk="", approve="ctrl+alt+y") == "Yes: ctrl+alt+y.  Or type yes or no in the terminal."


def test_the_words_of_a_long_wait_go_once_they_have_been_read():
    def shown(read, message="", **more):
        look = {"message": bool(message), "hint": False, "card": None, **more}
        return speech("waiting", "Waiting", message or "Waiting until \u201cReady\u201d shows", read=read, **look)

    assert "Ready" in shown(False).title and shown(True) is None
    assert shown(True, "I cannot read it now.").title == "I cannot read it now."
    assert shown(True, card=("My steps so far:", 2)).step == 2


@pytest.mark.parametrize("listening", ["muted", ""])
def test_nobody_is_told_to_say_yes_when_nobody_listens(listening):
    everything = {"talk": "f9", "approve": "ctrl+alt+y", "deny": "ctrl+alt+n", "command_bar": "ctrl+alt+enter"}
    hint = words("confirm", "OK?", "", listening, "Bob", everything)[2]
    assert hint == "Yes: ctrl+alt+y.  No: ctrl+alt+n.  Or type yes or no after ctrl+alt+enter."
    assert words("confirm", "OK?", "", listening, "Bob", {})[2] == "Type yes or no in the terminal."


def test_help_shows_during_a_question_with_the_question_under_it():
    card = ("Say, for example: scroll down", 2)
    confirm = speech("confirm", "OK to press Send?", "Say yes.", message=False, hint=False, card=card, new=True)
    assert confirm.title == card[0] and confirm.detail == "OK to press Send?\nSay yes."
    asking = speech("asking", "Question", "Which Andrew?", message=False, hint=False, card=card, new=True)
    assert asking.title == card[0] and asking.detail == "Which Andrew?"


def test_the_users_own_words_do_not_look_like_an_answer():
    mine = Speech("\u201cscroll down\u201d", yours=True)
    assert said("thinking", "scroll down", yours=True)[1] == mine
    card = ("It is 30 degrees.", 2)
    assert said("idle", message="scroll down", card=card, yours=True)[1] == mine  # speaking now, over an old answer
    assert said("thinking", "scroll down", card=card, yours=True)[1].step == 2
    assert said("confirm", "OK to press Send?", "press send", yours=True)[1].title == "OK to press Send?"
    assert said("thinking", yours=True)[1] == Speech("Thinking")  # nothing was said
