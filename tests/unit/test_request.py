"""Reading a show and an episode out of plain words."""

from __future__ import annotations

import pytest

from anime_sh.domain.request import Request, parse_request, split_range


@pytest.mark.parametrize("typed, expected", [
    ("frieren", Request("frieren")),
    ("one piece e1100", Request("one piece", 1100)),
    ("one piece ep 1100", Request("one piece", 1100)),
    ("one piece episode 1100", Request("one piece", 1100)),
    ("one piece #1100", Request("one piece", 1100)),
    ("frieren e5.5", Request("frieren", 5.5)),
    ("attack on titan s2e5", Request("attack on titan", 5, 2)),
    ("attack on titan S02E05", Request("attack on titan", 5, 2)),
    ("attack on titan s2 e5", Request("attack on titan", 5, 2)),
    ("attack on titan season 2 episode 5", Request("attack on titan", 5, 2)),
    ("attack on titan s2", Request("attack on titan", None, 2)),
    ("attack on titan season 2", Request("attack on titan", None, 2)),
    ("attack on titan s2 5", Request("attack on titan", 5, 2)),
    ("mob psycho 100 s2e3", Request("mob psycho 100", 3, 2)),
])
def test_a_clear_request_reads_one_way(typed, expected):
    assert parse_request(typed) == expected


@pytest.mark.parametrize("typed, title, number", [
    ("one piece 1100", "one piece", 1100),
    ("mob psycho 100", "mob psycho", 100),
    ("kaiju no 8", "kaiju no", 8),
    ("hunter x hunter 1999", "hunter x hunter", 1999),
    ("one piece 99999", "one piece", 99999),  # a typo to refuse, not a title
])
def test_a_number_on_the_end_keeps_both_readings(typed, title, number):
    """Only the catalogue knows which of these are titles."""
    assert parse_request(typed) == Request(title, number, None, typed)


@pytest.mark.parametrize("typed", [
    "86", "attack on titan final season part 2", "2.5 dimensional seduction",
    "eighty six", "code geass r2", "pokemon movie 3",
])
def test_words_that_are_all_title_stay_whole(typed):
    assert parse_request(typed) == Request(typed)


def test_separate_words_and_one_quoted_string_mean_the_same():
    assert parse_request(["one", "piece", "1100"]) == parse_request("one piece 1100")
    assert parse_request(["one piece", "e5"]) == parse_request("one piece e5")


def test_the_first_season_is_looked_up_without_a_marker():
    assert parse_request("attack on titan s1").query == "attack on titan"
    assert parse_request("attack on titan s2").query == "attack on titan season 2"


def test_an_episode_given_separately_leaves_the_numbers_to_the_title():
    assert parse_request("mob psycho 100", 5) == Request("mob psycho 100", 5)
    assert parse_request("attack on titan s2", 5) == Request("attack on titan", 5, 2)


@pytest.mark.parametrize("typed, title, spec", [
    ("frieren 1-12", "frieren", "1-12"),
    ("frieren 1,3,5", "frieren", "1,3,5"),
    ("one piece 1-3,1100", "one piece", "1-3,1100"),
    ("frieren 5", "frieren 5", None),
    ("mob psycho 100", "mob psycho 100", None),
])
def test_a_range_of_episodes_comes_off_the_end(typed, title, spec):
    assert split_range(typed) == (title, spec)
