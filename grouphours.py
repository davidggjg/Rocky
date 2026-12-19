#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""grouphours — שעות פתיחה וסגירה קבועות של הקבוצה.

## מה זה

"אני רוצה שהקבוצה תהיה סגורה בלילה." לוח שבועי, יום־יום, עם שעת
פתיחה ושעת סגירה לכל יום בנפרד — כי יום שישי אינו יום שלישי.

## הייצוג

שורה אחת לכל יום, מופרדת בפסיקים, בדיוק כמו ‎policy_rules‎:

    sun=08:00-23:00, mon=08:00-23:00, fri=off, sat=closed

    ‎off‎      אין כלל ליום הזה — הקבוצה פתוחה כרגיל
    ‎closed‎   סגור כל היום
    ‎HH:MM-HH:MM‎  פתוח בטווח, סגור מחוצה לו

שעת סגירה **קטנה** משעת הפתיחה פירושה חציית חצות: ‎22:00-02:00‎ הוא
פתוח מעשר בלילה עד שתיים. זה הניסוח הטבעי, ובלי התמיכה הזאת כל
קבוצת לילה הייתה צריכה לפצל את היום לשתי שורות.

## למה טהור

שום שורה כאן אינה יודעת מה זה טלגרם או מסד. הקלט הוא טקסט ושעה,
הפלט הוא ‎True/False‎ ומתי המעבר הבא — ולכן אפשר לבדוק שבוע שלם
בלולאה אחת, ולא להמתין ליום שלישי בשתיים בלילה.

## שבת

נעילת שבת אינה כאן אלא ב-‎zmanim‎: היא נגזרת מזמנים שזזים בכל שבוע,
והלוח הזה הוא קבוע. כששניהם פעילים — **הסוגר מנצח**. קבוצה שננעלה
לשבת לא תיפתח ביום שבת בשמונה בבוקר רק מפני שכך כתוב בלוח.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")   # 0=שני, כמו tm_wday

# אזורי הזמן שמוצעים בבורר.
#
# שם IANA ולא היסט קבוע, כי היסט קבוע שובר שעון קיץ פעמיים בשנה —
# והשבירה מתגלה בשתיים בלילה. **אין כאן תוויות בעברית**: הבוט הזה
# מיועד לעולם, והשם שמוצג נגזר מהמזהה עצמו (‎Asia/Tokyo‎ → ‎Tokyo‎)
# ומההיסט הנוכחי. מי שרוצה שם מתורגם מוסיף מפתח ‎zone.<מזהה>‎
# ב-i18n, ושפה בלעדיו מקבלת את שם העיר — שהוא ממילא מה שרוב
# האנשים מחפשים ברשימה.
ZONES: tuple[str, ...] = (
    # אמריקה
    "America/Los_Angeles", "America/Denver", "America/Chicago",
    "America/New_York", "America/Toronto", "America/Mexico_City",
    "America/Bogota", "America/Lima", "America/Santiago",
    "America/Sao_Paulo", "America/Argentina/Buenos_Aires",
    # אירופה
    "Europe/London", "Europe/Dublin", "Europe/Lisbon", "Europe/Madrid",
    "Europe/Paris", "Europe/Berlin", "Europe/Rome", "Europe/Amsterdam",
    "Europe/Warsaw", "Europe/Stockholm", "Europe/Athens", "Europe/Bucharest",
    "Europe/Kyiv", "Europe/Moscow", "Europe/Istanbul",
    # אפריקה והמזרח התיכון
    "Africa/Casablanca", "Africa/Lagos", "Africa/Cairo",
    "Africa/Johannesburg", "Africa/Nairobi",
    "Asia/Jerusalem", "Asia/Amman", "Asia/Beirut", "Asia/Baghdad",
    "Asia/Riyadh", "Asia/Dubai", "Asia/Tehran",
    # אסיה
    "Asia/Karachi", "Asia/Kolkata", "Asia/Dhaka", "Asia/Bangkok",
    "Asia/Jakarta", "Asia/Shanghai", "Asia/Hong_Kong", "Asia/Singapore",
    "Asia/Manila", "Asia/Seoul", "Asia/Tokyo",
    # אוקיאניה
    "Australia/Perth", "Australia/Brisbane", "Australia/Sydney",
    "Australia/Melbourne", "Pacific/Auckland",
    "UTC",
)

ZONES_PER_PAGE = 12

# ניחוש ראשוני לפי השפה שנבחרה. **ניחוש בלבד** — הוא נקבע רק
# כשאזור הזמן עוד לא נקבע, ואפשר לשנות אותו בכפתור אחד. בלי זה כל
# קבוצה מתחילה ב-UTC, וזה המקום שבו לוח השעות נכשל בשקט.
#
# אנגלית אינה כאן בכוונה: היא מדוברת בעשרים אזורי זמן, וניחוש שם
# גרוע מאין ניחוש.
LANG_TZ: dict[str, str] = {
    "he": "Asia/Jerusalem",
    "ru": "Europe/Moscow",
    "tr": "Europe/Istanbul",
    "fa": "Asia/Tehran",
    "hi": "Asia/Kolkata",
    "id": "Asia/Jakarta",
    "fr": "Europe/Paris",
    "de": "Europe/Berlin",
    "es": "Europe/Madrid",
    "pt": "America/Sao_Paulo",
}


def zone_city(name: str) -> str:
    """‎'America/Argentina/Buenos_Aires'‎ → ‎'Buenos Aires'‎."""
    return (name or "").split("/")[-1].replace("_", " ")


def zone_pages() -> int:
    return max(1, (len(ZONES) + ZONES_PER_PAGE - 1) // ZONES_PER_PAGE)


def zone_page(page: int) -> tuple[str, ...]:
    p = max(0, min(page, zone_pages() - 1))
    return ZONES[p * ZONES_PER_PAGE:(p + 1) * ZONES_PER_PAGE]


def offset_label(minutes: Optional[int]) -> str:
    """‎120‎ → ‎'UTC+2'‎ · ‎-210‎ → ‎'UTC-3:30'‎."""
    if minutes is None:
        return "UTC"
    sign = "+" if minutes >= 0 else "-"
    h, m = divmod(abs(int(minutes)), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


def zone_offset(name: str, now: Optional[float] = None) -> Optional[int]:
    """ההיסט **בדקות** של אזור הזמן ברגע הזה, או ‎None‎ אם אינו מוכר.

    מחושב בכל קריאה ולא נשמר: שעון קיץ מזיז אותו פעמיים בשנה, וכל
    ערך שמור הופך לשגוי בלילה שבו השעון זז."""
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        import datetime as _dt
        t = _dt.datetime.fromtimestamp(
            now if now is not None else time.time(), ZoneInfo(name))
        off = t.utcoffset()
        return int(off.total_seconds() // 60) if off else 0
    except Exception:
        return None
DAY_KEY = {d: f"day.{d}" for d in DAYS}

_RX = re.compile(r"^(\d{1,2}):(\d{2})-(\d{1,2}):(\d{2})$")

CLOSED = "closed"
OFF = "off"


SHUT = "shut"          # טווח **סגירה**: ‎!00:00-07:00‎


@dataclass(frozen=True)
class Day:
    """‎open_min‎/‎close_min‎ בדקות מחצות.

    ‎mode‎ הוא ‎range‎ (פתוח בטווח) · ‎shut‎ (סגור בטווח) · ‎closed‎
    (סגור כל היום) · ‎off‎ (אין כלל).

    ‎shut‎ קיים כי כך אנשים חושבים: "סגור מ-12 בלילה עד 7 בבוקר".
    מתמטית זה אותו דבר כמו "פתוח מ-7 עד 12", אבל מי שרוצה לסגור את
    הלילה ונאלץ לנסח את זה הפוך טועה — ואז הקבוצה סגורה כל היום
    במקום כל הלילה. הניסוח נשמר כפי שנבחר, גם בתצוגה."""
    mode: str = OFF
    open_min: int = 0
    close_min: int = 0

    @property
    def wraps(self) -> bool:
        return self.mode in ("range", SHUT) and self.close_min <= self.open_min

    @property
    def span(self) -> str:
        return (f"{self.open_min // 60:02d}:{self.open_min % 60:02d}"
                f"-{self.close_min // 60:02d}:{self.close_min % 60:02d}")


def _mins(h: str, m: str) -> Optional[int]:
    hh, mm = int(h), int(m)
    if not (0 <= hh < 24 and 0 <= mm < 60):
        return None
    return hh * 60 + mm


def parse(raw: str) -> dict[str, Day]:
    """טקסט → לוח. יום עם ניסוח שגוי מדלג ולא מפיל את השאר.

    שורה אחת שגויה לא אמורה להשאיר קבוצה סגורה לנצח."""
    out: dict[str, Day] = {}
    for chunk in (raw or "").replace("\n", ",").split(","):
        chunk = chunk.strip().lower()
        if not chunk or "=" not in chunk:
            continue
        day, _, val = chunk.partition("=")
        day = day.strip()[:3]
        val = val.strip()
        if day not in DAYS:
            continue
        if val in (CLOSED, OFF):
            out[day] = Day(val)
            continue
        shut = val.startswith("!")
        if shut:
            val = val[1:].strip()
        m = _RX.match(val)
        if not m:
            continue
        a = _mins(m.group(1), m.group(2))
        b = _mins(m.group(3), m.group(4))
        if a is None or b is None:
            continue
        out[day] = Day(SHUT if shut else "range", a, b)
    return out


def format_sched(sched: dict[str, Day]) -> str:
    bits = []
    for d in DAYS:
        day = sched.get(d)
        if day is None or day.mode == OFF:
            continue
        if day.mode == CLOSED:
            bits.append(f"{d}={CLOSED}")
        elif day.mode == SHUT:
            bits.append(f"{d}=!{day.span}")
        else:
            bits.append(f"{d}={day.span}")
    return ", ".join(bits)


def set_day(raw: str, day: str, value: str) -> str:
    """מחזיר לוח חדש עם יום אחד שהוחלף. ‎off‎ מסיר את היום מהלוח."""
    sched = parse(raw)
    one = parse(f"{day}={value}")
    if day in one:
        sched[day] = one[day]
    return format_sched(sched)


def _local(ts: float, tz_offset: int) -> tuple[int, int]:
    """‎(יום בשבוע לפי DAYS, דקות מחצות)‎ בשעון הקבוצה."""
    lt = time.gmtime(ts + tz_offset * 60)
    return lt.tm_wday, lt.tm_hour * 60 + lt.tm_min


def _in_span(day: Day, mins: int) -> bool:
    """האם השעה בתוך הטווח של היום, כולל חציית חצות."""
    if day.wraps:
        return mins >= day.open_min
    return day.open_min <= mins < day.close_min


def _open_at(sched: dict[str, Day], wday: int, mins: int) -> bool:
    today = sched.get(DAYS[wday], Day(OFF))
    # זליגה מאתמול: טווח שחצה חצות ממשיך לתוך הבוקר של היום הזה —
    # ‎22:00-02:00‎ פתוח בשתיים, ו-‎!00:00-07:00‎ של אתמול כבר נגמר
    # בחצות ולכן אינו זולג.
    y = sched.get(DAYS[(wday - 1) % 7], Day(OFF))
    if y.wraps and mins < y.close_min:
        return y.mode == "range"
    if today.mode == OFF:
        return True
    if today.mode == CLOSED:
        return False
    inside = _in_span(today, mins)
    return inside if today.mode == "range" else not inside


def is_open(raw: str, *, now: Optional[float] = None,
            tz_offset: int = 0) -> bool:
    """האם הקבוצה אמורה להיות פתוחה עכשיו. לוח ריק = תמיד פתוחה."""
    sched = parse(raw)
    if not sched:
        return True
    wday, mins = _local(now if now is not None else time.time(), tz_offset)
    return _open_at(sched, wday, mins)


def next_change(raw: str, *, now: Optional[float] = None,
                tz_offset: int = 0) -> Optional[tuple[float, bool]]:
    """‎(מתי, האם ייפתח)‎ — המעבר הבא, או ‎None‎ אם אין מעבר בשבוע.

    נבדק בצעדי דקה על פני שבוע. שבוע הוא 10,080 בדיקות של השוואת
    מספרים — זול לאין ערוך מלנסות לנסח את כל מקרי הקצה של חציית
    חצות בנוסחה אחת, שבה כל באג מתגלה פעם בשבוע בשתיים בלילה."""
    sched = parse(raw)
    if not sched:
        return None
    t = now if now is not None else time.time()
    wday, mins = _local(t, tz_offset)
    state = _open_at(sched, wday, mins)
    for step in range(1, 7 * 24 * 60 + 1):
        m = mins + step
        w = (wday + m // (24 * 60)) % 7
        cur = _open_at(sched, w, m % (24 * 60))
        if cur != state:
            return (t + step * 60 - (t % 60), cur)
    return None


def day_now(raw: str, *, now: Optional[float] = None,
            tz_offset: int = 0) -> tuple[str, str, str]:
    """‎(מפתח היום, מצב, טווח)‎ של **היום הנוכחי** בשעון הקבוצה.

    ‎describe‎ מדלג על ימים שאין להם כלל, ולכן יום בלי הגדרה פשוט
    אינו מופיע בלוח — ומי שקורא אותו אינו רואה שהיום הזה חסר. זה
    נראה בדיוק כמו "הבוט לא סוגר": הלוח מלא שורות, והיום שחשוב
    עכשיו אינו אחת מהן."""
    wday, _mins = _local(now if now is not None else time.time(), tz_offset)
    key = DAYS[wday]
    day = parse(raw).get(key)
    if day is None or day.mode == OFF:
        return key, OFF, ""
    if day.mode == CLOSED:
        return key, CLOSED, ""
    return key, day.mode, day.span


def describe(raw: str, labels: Optional[dict[str, str]] = None,
             closed_word: str = "closed", off_word: str = "") -> str:
    """לוח כטקסט לקריאה, שורה ליום. ‎labels‎ מתרגם את שמות הימים.

    ‎off_word‎ מציג גם ימים שאין להם כלל. בלעדיו הלוח מראה רק את מה
    שהוגדר, ויום חסר פשוט אינו שורה — מה שנראה בדיוק כמו בוט שלא
    סוגר: הלוח מלא, והיום שחשוב עכשיו אינו בו."""
    sched = parse(raw)
    lines = []
    for d in DAYS:
        day = sched.get(d)
        if day is None or day.mode == OFF:
            if off_word:
                lines.append(f"{(labels or {}).get(d, d)}: {off_word}")
            continue
        name = (labels or {}).get(d, d)
        if day.mode == CLOSED:
            lines.append(f"{name}: {closed_word}")
        elif day.mode == SHUT:
            lines.append(f"{name}: 🔒 {day.span.replace('-', '–')}")
        else:
            lines.append(f"{name}: {day.span.replace('-', '–')}")
    return "\n".join(lines)
