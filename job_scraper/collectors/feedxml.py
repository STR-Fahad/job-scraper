"""Shared safe RSS parsing for the feed collectors (untrusted XML: no DTDs, no entities)."""

import re
from xml.etree import ElementTree

from ..http import CollectionError

# Feeds carry full job descriptions; this raised cap is still a hard bound per feed.
MAX_FEED_BYTES = 4_000_000

# A bare '&' (for example in an image URL's query string) makes a feed malformed XML.
BARE_AMPERSAND = re.compile(r"&(?!(?:[A-Za-z][A-Za-z0-9]*|#[0-9]+|#x[0-9A-Fa-f]+);)")


def rss_items(text: str, label: str, fields: tuple[str, ...]) -> list[dict]:
    """Return one dict per <item> holding the named child elements as stripped text."""
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise CollectionError(f"{label} feed contained a DTD; refused")
    try:
        root = ElementTree.fromstring(BARE_AMPERSAND.sub("&amp;", text))
    except ElementTree.ParseError as exc:
        raise CollectionError(f"Invalid XML from {label}") from exc
    items = []
    for item in root.iter("item"):
        record = {}
        for name in fields:
            element = item.find(name)
            record[name] = (element.text or "").strip() if element is not None else ""
        items.append(record)
    return items


def split_company(title: str, company: str = "") -> tuple[str, str]:
    """Split 'Job title at Company' into (company, job title).

    A given company (a feed author field) wins; otherwise the text after the last ' at ' is used.
    """
    if company and title.endswith(f" at {company}"):
        return company, title[: -len(f" at {company}")].strip()
    if company:
        return company, title
    head, separator, tail = title.rpartition(" at ")
    if not separator or not head.strip() or not tail.strip():
        raise ValueError("title is not 'Job title at Company'")
    return tail.strip(), head.strip()
