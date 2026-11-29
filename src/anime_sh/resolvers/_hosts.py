"""Host matching for ``handles()``.

``"flixcloud." in url`` also matches ``https://evil.example/?u=flixcloud.cc`` and
``https://notmp4upload.com/``; a resolver that claims such a URL then sends the
request (and its Referer) to a host nobody chose. These helpers compare the
parsed hostname instead.
"""

from __future__ import annotations

from urllib.parse import urlsplit


def hostname(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def host_in(url: str, *domains: str) -> bool:
    """``url``'s host is one of ``domains`` or a subdomain of one."""
    host = hostname(url)
    return any(host == d or host.endswith("." + d) for d in domains)


def host_brand(url: str, *brands: str) -> bool:
    """The registrable label of ``url``'s host (``streamwish`` in
    ``a.streamwish.to``) is one of ``brands`` — for families that rotate TLDs."""
    labels = hostname(url).split(".")
    return len(labels) >= 2 and labels[-2] in brands
