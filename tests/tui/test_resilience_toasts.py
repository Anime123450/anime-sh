"""Toasts are plain text: an exception message must never be parsed as markup.

`App.notify` renders Rich/Textual markup by default, so `[/x]` in an exception
raised the markup parser's MarkupError inside the app (a crash), and a title
like `[Oshi no Ko]` was swallowed as a style tag and vanished.
"""

from __future__ import annotations

from textual.widgets._toast import Toast

from .test_app import _make_app


async def test_notify_does_not_parse_markup_from_messages():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._live_toasts.clear()
        app.notify("boom [/x] unbalanced")
        app.notify("[Oshi no Ko]: no source worked")
        await pilot.pause()
        notes = list(app._notifications)
        assert notes[-1].markup is False
        assert notes[-2].markup is False
        # Rendering the toast must not raise, and the brackets must survive.
        shown = [Toast(n).render().plain for n in notes[-2:]]
        assert shown == ["boom [/x] unbalanced", "[Oshi no Ko]: no source worked"]


async def test_notify_still_allows_explicit_markup():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._live_toasts.clear()
        app.notify("[b]bold[/b]", markup=True)
        await pilot.pause()
        assert list(app._notifications)[-1].markup is True


async def test_a_repeat_is_only_dropped_while_the_first_toast_is_on_screen():
    """The old fixed 8 s window outlived the 3-5 s toast, so a retry that failed
    the same way a few seconds after the first toast faded showed nothing."""
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        app._live_toasts.clear()
        before = len(app._notifications)

        app.notify("Episode 5: nothing played", timeout=3)
        app.notify("Episode 5: nothing played", timeout=3)  # still showing
        await pilot.pause()
        assert len(app._notifications) == before + 1

        # The first toast has left the screen: the same failure is news again.
        app._live_toasts["Episode 5: nothing played"] = 0.0
        app.notify("Episode 5: nothing played", timeout=3)
        await pilot.pause()
        assert len(app._notifications) == before + 2
