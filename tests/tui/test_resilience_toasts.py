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
        app._recent_toast = ("", 0.0)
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
        app._recent_toast = ("", 0.0)
        app.notify("[b]bold[/b]", markup=True)
        await pilot.pause()
        assert list(app._notifications)[-1].markup is True
