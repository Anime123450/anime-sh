"""One answer to "what do I watch next", for every command and screen."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from anime_sh.domain.models import Anime, AnimeId, Status, Title, WatchProgress
from anime_sh.domain.next_up import State, next_up

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
ID = AnimeId(anilist=1)


def _show(**kw) -> Anime:
    kw.setdefault("status", Status.FINISHED)
    return Anime(id=ID, title=Title(romaji="Show"), **kw)


def _at(episode: float, position: int = 100, duration: int = 100, done: bool = True):
    return WatchProgress(ID, episode, position, duration, NOW, completed=done)


def test_a_show_you_have_not_started_begins_at_episode_one():
    up = next_up(_show(episode_count=12), [], NOW)
    assert (up.state, up.episode, up.playable) == (State.START, 1, True)


def test_a_show_that_has_not_aired_is_waited_for():
    airs = NOW + timedelta(days=9)
    up = next_up(_show(status=Status.NOT_YET_RELEASED, next_airing_episode=1,
                       next_airing_at=airs), [], NOW)
    assert (up.state, up.airs_at, up.playable) == (State.WAITING, airs, False)


def test_an_episode_left_half_way_is_the_one_to_open():
    up = next_up(_show(episode_count=12), [_at(3), _at(4, 40, 100, done=False)], NOW)
    assert (up.state, up.episode, up.fraction) == (State.RESUME, 4, 0.4)


def test_after_a_finished_episode_comes_the_next_one():
    up = next_up(_show(episode_count=12), [_at(3), _at(4)], NOW)
    assert (up.state, up.episode, up.fraction) == (State.READY, 5, 0.0)


def test_an_episode_that_has_not_aired_is_never_ready():
    """`continue` offered One Piece 1181 as ready eleven days before it aired."""
    airs = NOW + timedelta(days=11)
    show = _show(status=Status.RELEASING, next_airing_episode=1181, next_airing_at=airs)
    up = next_up(show, [_at(1180)], NOW)
    assert (up.state, up.episode, up.airs_at) == (State.WAITING, 1181, airs)


def test_the_newest_episode_is_ready_once_its_air_time_passes():
    """Nothing refetches a cached schedule, so it goes on naming an episode
    after that episode is out."""
    show = _show(status=Status.RELEASING, episode_count=12, next_airing_episode=5,
                 next_airing_at=NOW - timedelta(hours=1))
    assert next_up(show, [_at(4)], NOW).state is State.READY


def test_the_last_episode_finishes_the_show():
    up = next_up(_show(episode_count=12), [_at(12)], NOW)
    assert (up.state, up.playable) == (State.FINISHED, False)


def test_going_back_to_an_early_episode_does_not_move_you_back():
    assert next_up(_show(episode_count=40), [_at(30), _at(3)], NOW).episode == 31


def test_after_a_recap_numbered_five_and_a_half_comes_six():
    assert next_up(_show(episode_count=12), [_at(5), _at(5.5)], NOW).episode == 6


def test_a_schedule_saved_weeks_ago_does_not_hide_what_has_aired_since():
    """The saved copy names episode 5, three weeks back. Episodes 6 and 7 are out
    by now, and "has not aired" would be wrong about both."""
    show = _show(status=Status.RELEASING, next_airing_episode=5,
                 next_airing_at=NOW - timedelta(weeks=3))
    assert next_up(show, [_at(6)], NOW).state is State.READY
    assert next_up(show, [_at(8)], NOW).state is State.WAITING


def test_a_date_further_out_is_counted_weekly_from_the_known_one():
    airs = NOW + timedelta(days=2)
    show = _show(status=Status.RELEASING, next_airing_episode=5, next_airing_at=airs)
    assert next_up(show, [_at(6)], NOW).airs_at == airs + timedelta(weeks=2)
