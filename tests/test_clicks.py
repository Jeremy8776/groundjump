"""The click benchmark checked against itself: the judge, the pretend window and the scripted models.

Runs on any OS. Right, wrong and missed must come out as the pretend window really received
them, including when the scripted model presses the wrong cell on purpose.
"""

import asyncio

import pytest

from groundjump.demo import clicks
from groundjump.demo.clicks_models import PolicyModel, TargetReader, known_order, read_screen
from groundjump.demo.clicks_runs import KNOWN_NAMES, next_button, targets
from groundjump.demo.clicks_runs import known_order as measure_known
from groundjump.demo.clicks_score import Round, gaps, judge_order, summarise
from groundjump.demo.clicks_sim import TARGET_COUNT, PretendBoard, target_sequence


# -- the judge
def test_every_press_in_turn_is_right():
    assert judge_order(["a", "b"], ["a", "b"]) == [True, True]


def test_one_press_out_of_turn_costs_one_wrong_and_one_missed():
    names = ["a", "b", "c", "d"]
    flags = judge_order(names, ["b", "a", "c", "d"])  # "b" first
    assert flags.count(True) == 3 and flags.count(False) == 1
    assert judge_order(names, ["a", "x", "b", "c"]) == [True, False, True, True]


def test_nothing_pressed_is_all_missed_and_extra_presses_are_wrong():
    assert judge_order(["a", "b"], []) == []
    assert judge_order(["a"], ["a", "a"]) == [True, False]


def test_gaps_and_summary_count_right_clicks_only():
    rounds = [Round(started=0, ended=400, right_stamps=[100, 300], wrong=1, missed=0)]
    assert gaps(0, [100, 300]) == [100, 200]
    result = summarise("x", rounds)
    assert (result.right, result.wrong, result.missed) == (2, 1, 0)
    assert result.median_ms == 150
    assert result.clicks_per_minute == 2 * 60_000 / 300  # the last right click ends the round when nothing is missed


def test_a_round_with_misses_runs_until_the_engine_stopped():
    result = summarise("x", [Round(started=0, ended=1000, right_stamps=[100], wrong=0, missed=3)])
    assert result.clicks_per_minute == 1 * 60_000 / 1000
    assert result.missed == 3


def test_no_right_clicks_means_no_speed():
    result = summarise("x", [Round(0, 500, [], 2, 9)])
    assert result.median_ms is None and result.clicks_per_minute == 0
    assert "no right clicks" in result.lines()[1]


# -- the scripted reader and the pretend window
def test_the_screen_is_read_the_way_the_engine_writes_it():
    user = 'x\nSCREEN 1\n1 button "Top left"\n14 edit "Target" value="Centre"\nEND 1\n'
    screen = read_screen(user)
    assert screen["Top left"] == (1, "button", "")
    assert screen["Target"] == (14, "edit", "Centre")


def test_the_target_sequence_is_fixed_long_and_never_repeats_a_cell_at_once():
    sequence = target_sequence()
    assert sequence == target_sequence()
    assert len(sequence) == TARGET_COUNT and set(sequence) <= set(KNOWN_NAMES)
    assert all(a != b for a, b in zip(sequence, sequence[1:], strict=False))


def test_known_order_in_turn_scores_nine_of_nine():
    result = asyncio.run(measure_known(PretendBoard(), PolicyModel(known_order()), rounds=2))
    assert (result.right, result.wrong, result.missed) == (18, 0, 0)
    assert result.clicks_per_minute > 0 and result.median_ms is not None


def test_a_wrong_press_is_counted_wrong_and_the_cell_it_should_have_been_is_missed():
    result = asyncio.run(measure_known(PretendBoard(), PolicyModel(known_order(slip=True)), rounds=1))
    assert (result.right, result.wrong, result.missed) == (7, 2, 2)


def test_targets_are_all_right_when_the_model_reads_the_target_each_time():
    result = asyncio.run(targets(PretendBoard(), PolicyModel(TargetReader()), rounds=1))
    assert (result.right, result.wrong, result.missed) == (TARGET_COUNT, 0, 0)


def test_wrong_target_presses_are_counted_and_still_finish():
    board = PretendBoard()
    result = asyncio.run(targets(board, PolicyModel(TargetReader(wrong_every=3)), rounds=1))
    assert result.wrong >= 3 and result.right == TARGET_COUNT and result.missed == 0
    assert board.state()["targets_wrong"] == result.wrong


def test_targets_the_model_gives_up_on_are_missed():
    result = asyncio.run(targets(PretendBoard(), PolicyModel(TargetReader(quit_after=5)), rounds=1))
    assert (result.right, result.wrong, result.missed) == (5, 0, TARGET_COUNT - 5)


def test_next_is_pressed_until_finish_shows_with_no_model():
    result = asyncio.run(next_button(PretendBoard(), rounds=1))
    assert (result.right, result.wrong, result.missed) == (20, 0, 0)


def test_pressing_finish_goes_past_the_order_and_is_wrong():
    board = PretendBoard()
    board.platform._start_next()
    for _ in range(21):
        board.platform._next_press()
    assert (board.state()["next_presses"], board.state()["next_wrong"]) == (20, 1)


def test_a_press_on_the_board_during_the_next_task_is_wrong():
    board = PretendBoard()
    board.platform._start_next()
    board.platform._cell("Top left")
    assert board.state()["next_wrong"] == 1


def test_parts_that_need_a_model_say_so_without_one():
    assert "needs a model" in asyncio.run(measure_known(PretendBoard(), None, rounds=1))
    assert "needs a model" in asyncio.run(targets(PretendBoard(), None, rounds=1))


@pytest.fixture(scope="module")
def one_round():
    """The simulated run with one round of each part. It takes a second, so the tests that only read it share it."""
    return asyncio.run(clicks.simulated(runs=10))


def test_the_simulated_run_prints_three_parts_on_any_os(one_round):
    known, aimed, plain = one_round
    assert known.right == 9 and aimed.right == TARGET_COUNT and (plain.right, plain.wrong, plain.missed) == (20, 0, 0)


def test_the_snapshot_time_is_what_the_pretend_window_takes():
    slow = asyncio.run(clicks.simulated(snapshot_ms=400, runs=10))[1]  # targets: one look per click
    fast = asyncio.run(clicks.simulated(snapshot_ms=50, runs=10))[1]
    assert slow.median_ms > fast.median_ms


def test_the_click_games_play_as_many_rounds_as_asked(one_round) -> None:
    assert clicks.rounds_for(20) == 2 and clicks.rounds_for(5) == 1
    assert clicks.rounds_for(20, 10) == 10 and clicks.rounds_for(200, 1) == 1
    few, many = one_round[0], asyncio.run(clicks.simulated(runs=10, rounds=2))[0]
    assert not isinstance(few, str) and not isinstance(many, str) and many.right == 2 * few.right
