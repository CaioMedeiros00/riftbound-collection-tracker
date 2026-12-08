"""Riftbound ban list (Standard / 1v1 constructed).

Neither card source (Riftcodex, Riot's gallery) publishes ban status, so it's kept here.
A ban applies to every printing of a card (alt art, overnumbered, signature…), so cards are
matched by name, ignoring the "(Alternate Art)"-style suffix.

To update: add a line with the card name and the date the ban takes effect (YYYY-MM-DD),
then restart the app. Source: https://playriftbound.com (Riot's ban announcements).
Last checked: 2026-11-17 (includes the wave announced 2026-11-13, effective 2026-11-23).
"""
import re

BANS = [
    # name, code (for reference), effective date
    ("Called Shot",          "SFD-122", "2026-03-31"),
    ("Draven - Vanquisher",  "SFD-020", "2026-03-31"),
    ("Fight or Flight",      "OGN-168", "2026-03-31"),
    ("Scrapheap",            "OGN-182", "2026-03-31"),
    ("Obelisk of Power",     "OGN-284", "2026-03-31"),
    ("Reaver's Row",         "OGN-285", "2026-03-31"),
    ("The Dreaming Tree",    "OGN-292", "2026-03-31"),
    ("Stealthy Pursuer",     "OGN-177", "2026-07-24"),
    ("The Arena's Greatest", "OGN-290", "2026-07-24"),
    ("Aspirant's Climb",     "OGN-276", "2026-07-24"),
    ("Ekko - Recurrent",     "OGN-110", "2026-09-18"),
    ("Stacked Deck",         "OGN-183", "2026-09-18"),
    ("Riven - Broken Blade", "RAD-043", "2026-11-23"),
    ("Zhonya's Hourglass",   "OGN-077", "2026-11-23"),
    ("Stellacorn Herder",    "SFD-048", "2026-11-23"),
    ("Nocturne - Horrifying", "OGN-194", "2026-11-23"),
    ("Rhasa the Sunderer",   "OGN-195", "2026-11-23"),
    ("Brynhir Thundersong",  "OGN-026", "2026-11-23"),
    ("Dazzling Aurora",      "OGN-160", "2026-11-23"),
    ("Baited Hook",          "OGN-242", "2026-11-23"),
    ("Emperor's Dais",       "SFD-207", "2026-11-23"),
    ("Star Spring",          "UNL-215", "2026-11-23"),
]
# Not listed: Master Yi, Wuju Bladesman (2v2 only, and from Proving Grounds, which isn't tracked).

_SUFFIX = re.compile(r"\s*\([^)]*\)\s*$")


def key(name):
    """'Draven, Vanquisher (Alternate Art)' and 'Draven - Vanquisher' -> 'draven vanquisher'."""
    name = _SUFFIX.sub("", name or "").lower().replace("’", "'").replace("'", "")
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


_BY_KEY = {key(n): date for n, _code, date in BANS}


def banned_from(name):
    """Date the card is (or will be) banned from, or None."""
    return _BY_KEY.get(key(name))
