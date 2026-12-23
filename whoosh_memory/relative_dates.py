"""Période déduite d'une requête en langage naturel : « la semaine dernière », « hier »…

Sert au rappel automatique et à ``whoosh_search`` quand l'agent ne donne pas ``since`` /
``until`` : « qu'est-ce que j'ai fait la semaine dernière ? » ne cherche que dans cette période.
Français et anglais. Les bornes sont en secondes UTC, sur la date locale du processus.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime, timedelta
from typing import Optional

__all__ = ["period_from_query"]

_UNITS = {
    "jour": 1, "jours": 1, "day": 1, "days": 1,
    "semaine": 7, "semaines": 7, "week": 7, "weeks": 7,
    "mois": 30, "month": 30, "months": 30,
    "an": 365, "ans": 365, "année": 365, "années": 365, "year": 365, "years": 365,
}
_NUMBERS = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6,
            "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "quinze": 15, "a": 1, "an": 1, "one": 1,
            "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}


def _ts(d: date) -> int:
    return int(time.mktime(datetime(d.year, d.month, d.day).timetuple()))


def _span(start: date, end: date) -> tuple[int, int]:
    """Du début de ``start`` à la fin de ``end`` (inclus)."""
    return _ts(start), _ts(end + timedelta(days=1)) - 1


def period_from_query(query: str, today: Optional[date] = None) -> Optional[tuple[int, int]]:
    """``(since, until)`` si la requête nomme une période, sinon ``None``."""
    q = " " + re.sub(r"[^\w-]+", " ", (query or "").lower().replace("’", "'")) + " "
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)
    if re.search(r" avant-hier | avant hier | day before yesterday ", q):
        d = today - timedelta(days=2)
        return _span(d, d)
    if re.search(r" hier | yesterday ", q):
        d = today - timedelta(days=1)
        return _span(d, d)
    if re.search(r" aujourd hui | ce matin | today | this morning ", q):
        return _span(today, today)
    if re.search(r" la semaine derni[eè]re | semaine pass[ée]e | last week ", q):
        return _span(monday - timedelta(days=7), monday - timedelta(days=1))
    if re.search(r" cette semaine | this week ", q):
        return _span(monday, today)
    if re.search(r" le mois dernier | mois pass[ée] | last month ", q):
        end = first - timedelta(days=1)
        return _span(end.replace(day=1), end)
    if re.search(r" ce mois-ci | ce mois ci | this month ", q):
        return _span(first, today)
    if re.search(r" l ann[ée]e derni[eè]re | ann[ée]e pass[ée]e | last year ", q):
        return _span(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))
    if re.search(r" cette ann[ée]e | this year ", q):
        return _span(date(today.year, 1, 1), today)
    m = re.search(r" il y a (\d+|\w+) (jours?|semaines?|mois|ans?|ann[ée]es?) "
                  r"| (\d+|\w+) (days?|weeks?|months?|years?) ago ", q)
    if m:
        raw = m.group(1) or m.group(3)
        unit = m.group(2) or m.group(4)
        n = int(raw) if raw.isdigit() else _NUMBERS.get(raw)
        if n and unit in _UNITS:
            days = n * _UNITS[unit]
            center = today - timedelta(days=days)
            margin = max(1, days // 7)  # « il y a 3 semaines » : à quelques jours près
            end = min(today, center + timedelta(days=margin))
            return _span(center - timedelta(days=margin), end)
    return None
