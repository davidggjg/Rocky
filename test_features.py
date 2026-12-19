#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""בדיקות לתכונות שנוספו: שבת וחגים, שעות פתיחה, וזיהוי תוכן חריג.

אותו סגנון כמו ‎test_core‎: בלי pytest, בלי רשת, בלי טוקן. הפיד של
hebcal מוזרק כמילון, ולכן אפשר לבדוק שבת שלמה בשנייה אחת ביום שלישי.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import grouphours as gh      # noqa: E402
import spamguard as sg       # noqa: E402
import prompts as pr        # noqa: E402
import evidence as ev       # noqa: E402
import zmanim as zm          # noqa: E402

PASS = FAIL = 0
FAILURES: list[str] = []


def ok(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  ✗ {name}   {detail}")


def section(t: str) -> None:
    print(f"\n── {t} ──")


# ── פיד לדוגמה ────────────────────────────────────────────────────────────
FEED = {
    "items": [
        {"category": "candles", "title": "Candle lighting: 17:42",
         "date": "2026-10-23T17:42:00+03:00"},
        {"category": "parashat", "title": "Parashat Noach",
         "hebrew": "פרשת נח"},
        {"category": "havdalah", "title": "Havdalah: 18:38",
         "date": "2026-10-24T18:38:00+03:00"},
    ]
}


def test_zmanim() -> None:
    section("זמני שבת")
    evs = zm.parse_feed(FEED)
    ok("הפיד נקרא", len(evs) == 3, str(evs))
    ok("הפיד כ-JSON גולמי", len(zm.parse_feed(json.dumps(FEED))) == 3)
    ok("פיד פגום אינו זורק", zm.parse_feed("<html>") == []
       and zm.parse_feed(None) == [])

    wins = zm.windows(evs, before=10, after=0)
    ok("חלון אחד", len(wins) == 1, str(wins))
    w = wins[0]
    ok("הנעילה עשר דקות לפני הכניסה", w.lock_at == w.candles - 600)
    ok("הפתיחה בצאת השבת", w.open_at == w.havdalah)
    ok("שם הפרשה נשמר", w.parasha == "פרשת נח")

    mid = (w.candles + w.havdalah) / 2
    ok("באמצע השבת — פעיל", w.active(mid) and not w.upcoming(mid))
    ok("לפני — צפוי", w.upcoming(w.lock_at - 60))
    ok("אחרי — לא פעיל", not w.active(w.open_at + 60))
    ok("current מוצא", zm.current(wins, mid) is w)
    ok("next_window מוצא", zm.next_window(wins, w.lock_at - 60) is w)
    ok("אין next אחרי", zm.next_window(wins, w.open_at + 1) is None)

    # כניסה בלי יציאה לא נועלת. עדיף לא לנעול מאשר לנעול בלי לדעת
    # מתי נפתח.
    half = zm.parse_feed({"items": [FEED["items"][0]]})
    ok("כניסה בלי יציאה אינה חלון", zm.windows(half) == [])

    # ההיסט מגיע מהפיד עצמו ולא מהגדרת הקבוצה — זה התיקון לשעות
    # שהוצגו ב-UTC (14:18 במקום 17:18).
    ok("ההיסט נקרא מהפיד", w.tz == 3 * 3600, str(w.tz))
    txt = zm.fill("{city} · {parasha} · {candles}–{havdalah}", w,
                  city="ירושלים")
    ok("תבנית מתמלאת", txt == "ירושלים · פרשת נח · 17:42–18:38", txt)
    ok("תאריך מלא", zm.fill("{fulldate}", w) == "23/10/2026",
       zm.fill("{fulldate}", w))
    rows = [zm.CityTime("jerusalem", "ירושלים", w.candles, w.havdalah, w.tz),
            zm.CityTime("haifa", "חיפה", w.candles + 600,
                        w.havdalah + 120, w.tz)]
    block = zm.times_block(rows)
    ok("לוח ערים נבנה",
       "ירושלים — 17:42" in block and "חיפה — 17:52" in block, block)
    ok("ובשתי קבוצות: כניסה ויציאה",
       block.count("ירושלים") == 2 and "18:38" in block, block)
    ok("לוח ריק אינו מייצר רעש", zm.times_block([]) == "")
    ok("{times} מוצב בתבנית",
       "חיפה" in zm.fill("א\n\n{times}", w, rows=rows))
    ok("משתנה לא מוכר נשאר",
       zm.fill("{nope}", w) == "{nope}")
    ok("סוגר מסולסל ביד אינו מפיל",
       "{" in zm.fill("שלום {", w))

    ok("כל עיר היא שלשה", all(len(v) == 3 for v in zm.CITIES.values()))
    ok("ברירת המחדל קיימת", zm.DEFAULT_CITY in zm.CITIES)
    ok("שם עיר בעברית ובאנגלית",
       zm.city_name("jerusalem", "he") == "ירושלים"
       and zm.city_name("jerusalem", "en") == "Jerusalem")
    ok("עיר לא מוכרת נופלת לברירת מחדל",
       zm.city_name("atlantis", "he") == "ירושלים")
    u = zm.url_for("telaviv")
    ok("ה-URL נושא geonameid", "geonameid=293397" in u, u)

    # המטמון: שתי קריאות, הורדה אחת
    calls = []

    async def fake(url: str, timeout: float) -> str:
        calls.append(url)
        return json.dumps(FEED)

    z = zm.Zmanim(transport=fake)
    asyncio.run(z.events("jerusalem", now=1000.0))
    asyncio.run(z.events("jerusalem", now=1100.0))
    ok("המטמון חוסך בקשה", len(calls) == 1, str(calls))
    asyncio.run(z.events("jerusalem", now=1000.0 + zm.CACHE_TTL + 1))
    ok("ופג אחרי הזמן", len(calls) == 2)

    async def boom(url: str, timeout: float) -> str:
        raise OSError("רשת")

    z2 = zm.Zmanim(transport=boom)
    ok("כישלון רשת אינו זורק",
       asyncio.run(z2.events("jerusalem")) == [] and z2.failures == 1)
    z.transport = boom
    ok("כישלון מחזיר את המטמון הישן",
       len(asyncio.run(z.events("jerusalem",
                                now=2 * zm.CACHE_TTL + 5000))) == 3)


def test_hours() -> None:
    section("שעות פתיחה")
    raw = "sun=08:00-23:00, mon=closed, tue=off, wed=22:00-02:00"
    sched = gh.parse(raw)
    ok("ארבעה ימים נקראו", len(sched) == 4, str(sched))
    ok("סגור כל היום", sched["mon"].mode == "closed")
    ok("ללא כלל", sched["tue"].mode == "off")
    ok("חציית חצות מזוהה", sched["wed"].wraps)
    ok("ניסוח שגוי מדלג ולא מפיל",
       gh.parse("mon=99:99, tue=08:00-09:00") == {"tue": gh.Day("range", 480, 540)})
    ok("הפורמט חוזר", gh.format_sched(gh.parse(raw)) ==
       "mon=closed, wed=22:00-02:00, sun=08:00-23:00",
       gh.format_sched(gh.parse(raw)))

    # ‎2026-10-21‎ הוא יום רביעי. חצות UTC, ובלי היסט.
    import calendar
    wed = float(calendar.timegm((2026, 10, 21, 0, 0, 0)))
    ok("נקודת הייחוס היא רביעי", time.gmtime(wed).tm_wday == 2)
    ok("חמישי לפנות בוקר עדיין פתוח מרביעי",
       gh.is_open(raw, now=wed + 24 * 3600 + 3600))        # חמישי 01:00
    # חמישי אינו בלוח כלל, ולכן אחרי שהזליגה מרביעי נגמרת הוא פתוח.
    ok("חמישי בשלוש — אין כלל, פתוח",
       gh.is_open(raw, now=wed + 24 * 3600 + 3 * 3600))
    ok("וכשיש לו כלל — סגור",
       not gh.is_open(raw + ", thu=08:00-23:00",
                      now=wed + 24 * 3600 + 3 * 3600))
    ok("לוח ריק = תמיד פתוח", gh.is_open("", now=wed))
    ok("רביעי בבוקר סגור", not gh.is_open(raw, now=wed + 9 * 3600))
    ok("רביעי בערב פתוח", gh.is_open(raw, now=wed + 23 * 3600))

    nxt = gh.next_change(raw, now=wed + 9 * 3600)
    ok("המעבר הבא הוא פתיחה", nxt is not None and nxt[1] is True, str(nxt))
    ok("והוא בעשר בערב", nxt is not None
       and abs(nxt[0] - (wed + 22 * 3600)) < 61, str(nxt))
    ok("לוח ריק אינו מחזיר מעבר", gh.next_change("", now=wed) is None)
    ok("לוח שכולו סגור אינו מחזיר מעבר",
       gh.next_change("mon=closed,tue=closed,wed=closed,thu=closed,"
                      "fri=closed,sat=closed,sun=closed", now=wed) is None)

    # טווח סגירה: כך אנשים מנסחים "סגור מחצות עד שבע"
    night = "mon=!00:00-07:00"
    mon = float(__import__("calendar").timegm((2026, 10, 19, 0, 0, 0)))
    ok("נקודת הייחוס היא שני", time.gmtime(mon).tm_wday == 0)
    ok("אחת בלילה סגור", not gh.is_open(night, now=mon + 3600))
    ok("שש וחצי סגור", not gh.is_open(night, now=mon + 6 * 3600 + 1800))
    ok("שמונה בבוקר פתוח", gh.is_open(night, now=mon + 8 * 3600))
    ok("אחת עשרה בלילה פתוח", gh.is_open(night, now=mon + 23 * 3600))
    ok("הניסוח נשמר כפי שנבחר",
       gh.format_sched(gh.parse(night)) == night,
       gh.format_sched(gh.parse(night)))
    ok("המעבר הבא הוא פתיחה בשבע",
       gh.next_change(night, now=mon + 3600)[1] is True
       and abs(gh.next_change(night, now=mon + 3600)[0]
               - (mon + 7 * 3600)) < 61,
       str(gh.next_change(night, now=mon + 3600)))
    # סגירת לילה שחוצה חצות: ‎!23:00-06:00‎
    over = "mon=!23:00-06:00"
    ok("לפני הסגירה פתוח", gh.is_open(over, now=mon + 22 * 3600))
    ok("אחרי 23 סגור", not gh.is_open(over, now=mon + 23 * 3600 + 600))
    ok("וגם בשלוש לפנות בוקר למחרת",
       not gh.is_open(over, now=mon + 27 * 3600))
    ok("ובשבע כבר פתוח", gh.is_open(over, now=mon + 31 * 3600))

    ok("set_day מחליף יום",
       gh.parse(gh.set_day(raw, "mon", "09:00-17:00"))["mon"].open_min == 540)
    # ‎off‎ אינו "יום סגור" אלא "אין כלל ליום הזה", ולכן הוא נעלם
    # מהלוח במקום להישמר כשורה שאומרת כלום.
    ok("set_day מסיר יום", "mon" not in gh.parse(gh.set_day(raw, "mon", "off")))
    ok("תיאור קריא נבנה",
       "08:00–23:00" in gh.describe(raw, {"sun": "ראשון"}), gh.describe(raw))

    # ── היום שאינו בלוח ──────────────────────────────────────────────
    # זו הייתה תקלה אמיתית בשטח, וכולה בתצוגה: לוח של חמישה ימים
    # שאין בו את היום הנוכחי נראה בדיוק כמו בוט שלא סוגר. "פתוח
    # עכשיו" נכון, ואינו מסביר דבר.
    week = ("sun=!03:00-07:00, mon=!03:00-07:00, tue=!03:00-07:00, "
            "wed=!03:00-07:00, thu=!03:00-07:00")
    fri = float(calendar.timegm((2026, 12, 18, 1, 48, 0)))     # שישי 03:48 ב-+2
    ok("נקודת הייחוס היא שישי", time.gmtime(fri + 7200).tm_wday == 4)
    ok("בשישי הלוח אומר פתוח", gh.is_open(week, now=fri, tz_offset=120))
    ok("והיום הנוכחי הוא שישי בלי כלל",
       gh.day_now(week, now=fri, tz_offset=120) == ("fri", gh.OFF, ""),
       str(gh.day_now(week, now=fri, tz_offset=120)))
    ok("המעבר הבא הוא סגירה בראשון",
       gh.next_change(week, now=fri, tz_offset=120)[1] is False,
       str(gh.next_change(week, now=fri, tz_offset=120)))
    ok("יום שיש לו כלל מוחזר עם הטווח",
       gh.day_now(week, now=fri + 2 * 24 * 3600, tz_offset=120)
       == ("sun", gh.SHUT, "03:00-07:00"),
       str(gh.day_now(week, now=fri + 2 * 24 * 3600, tz_offset=120)))
    ok("יום סגור כל היום",
       gh.day_now("fri=closed", now=fri, tz_offset=120)[1] == gh.CLOSED)

    # ולוח ריק אינו "אין יום", הוא "אין לוח"
    ok("לוח ריק", gh.day_now("", now=fri, tz_offset=120) == ("fri", gh.OFF, ""))

    # התיאור מציג גם את הימים שאין להם כלל, כשמבקשים
    full = gh.describe(week, {d: d for d in gh.DAYS}, "closed", "—אין—")
    ok("הימים החסרים מופיעים בלוח",
       full.count("—אין—") == 2 and "fri: —אין—" in full, full)
    ok("ובלי המילה הם עדיין מדולגים",
       "fri" not in gh.describe(week, {d: d for d in gh.DAYS}))


def test_spamguard() -> None:
    section("תוכן חריג")
    ok("נרמול מפרק ערפול",
       sg.squeeze("Ch1ld  L a dybo y") == "childladyboy",
       sg.squeeze("Ch1ld  L a dybo y"))
    ok("אותיות מתחזות מנורמלות", "paypal" in sg.squeeze("раypal"))
    ok("תווים בלתי נראים מוסרים",
       sg.squeeze("te​ens") == "teens")
    ok("מספר נשאר מספר", "2026" in sg.normalize("שנת 2026"))

    v = sg.classify("💦Ch1ld 💜 Ladyboy 💝 Te ens 14-16 😻 Gay")
    ok("המודעה מהקבוצה נתפסת", v is not None and v.kind == "illegal", str(v))
    ok("והיא מסלול נפרד", v is not None and v.escalate and v.weight >= 0.95)

    v2 = sg.classify("100% RAW SCANDAL IS FULLY UNLOCKED — GRAB THIS LINK")
    # מודעה, לא אזכור: מונח מיני יחד עם קריאה לפעולה. זה מה שמוצף
    # בטלגרם כל עשר שניות, ולכן הוא מסלול מהיר ולא ציון מצטבר.
    ok("פיתיון מיני נתפס", v2 is not None and v2.kind == "adult_ad", str(v2))
    ok("והוא מסלים", v2 is not None and v2.escalate)
    # אזכור בלי הזמנה אינו פסק **בכלל** — לא ציון נמוך שמצטבר עם
    # אותות אחרים, אלא כלום. אדם שאמר מילה אינו מקרה.
    v3 = sg.classify("יש פה הרבה דיבורים על סקס לאחרונה")
    ok("אזכור בלי הזמנה אינו פסק", v3 is None, str(v3))

    for clean in ("שלום לכולם, מה המצב?",
                  "Hey, photos from the kids school trip are up",
                  "I reported a channel sharing child abuse to the police",
                  "Meeting at 14-16 tomorrow"):
        ok(f"תקין אינו נתפס: {clean[:28]}", sg.classify(clean) is None,
           str(sg.classify(clean)))
    ok("ריק מחזיר None", sg.classify("") is None and sg.classify("   ") is None)
    ok("אימוג׳ים בלבד אינם פסק", sg.classify("😀😀😀") is None)

    ok("ערפול מזוהה לעצמו", sg.obfuscated("fr3e g1ft"))
    ok("טקסט רגיל אינו מעורפל", not sg.obfuscated("free gift tomorrow"))

    # טביעה: אותה תמונה, כיתוב מתחלף — אותה טביעה? לא. אבל אותה
    # תמונה עם אותו כיתוב כן, ותמונה בלי כיתוב כן.
    a = sg.fingerprint(text="", media_id="AgACabc")
    b = sg.fingerprint(text="", media_id="AgACabc")
    c = sg.fingerprint(text="", media_id="other")
    ok("אותה מדיה — אותה טביעה", a == b and a != c)
    ok("אותו טקסט בניסוח מעורפל — אותה טביעה",
       sg.fingerprint(text="Fr3e  gift") == sg.fingerprint(text="free gift"))

    tr = sg.RepeatTracker(window=60)
    last = None
    for i in range(3):
        last = tr.note(a, chat_id=-100, user_id=7, now=1000.0 + i)
    ok("שלוש פעמים נספרות", last is not None and last.count == 3)
    ok("וזו חזרתיות", sg.repeat_verdict(last) is not None)
    ok("פעם אחת אינה", sg.repeat_verdict(
        sg.RepeatTracker().note(a, -100, 8, now=1.0)) is None)

    tr2 = sg.RepeatTracker(window=60)
    tr2.note(a, chat_id=-100, user_id=9, now=1000.0)
    spread = tr2.note(a, chat_id=-200, user_id=9, now=1001.0)
    ok("אותו תוכן בשתי קבוצות", spread.chats == 2)
    ver = sg.repeat_verdict(spread)
    ok("פיזור שוקל יותר מכמות",
       ver is not None and ver.weight >= 0.7, str(ver))

    old = tr2.note(a, chat_id=-100, user_id=9, now=1000.0 + 600)
    ok("החלון מתיישן", old.count == 1, str(old))



def test_emoji_is_not_evasion() -> None:
    """אימוג'י מורכב אינו ניסיון לעקוף מסנן.

    ‎🤦‍♀️‎ בנוי משני אימוג'י מחוברים בתו בלתי-נראה (ZWJ), וכך גם
    ‎👩‍💻‎ וכל האימוג'י הממוגדרים. הבדיקה סימנה כל הודעה כזאת
    כ"נכתבה כדי לעקוף", ובשטח נמחקה בגלל זה הודעה תמימה לגמרי."""
    section("אימוג'י אינו הסוואה")
    for e in ("🤦‍♀️", "👩‍💻", "👨‍👩‍👧", "🏳️‍🌈", "👍", "❤️"):
        ok(f"אימוג'י תמים: {e}", not sg.obfuscated("שלום " + e))

    real = "אם אין את עונה 5 אז איך יהיה בדיוק את העונות הבאות🤦‍♀️"
    ok("ההודעה שנמחקה בשטח אינה מוסווית", not sg.obfuscated(real))
    ok("ואין עליה שום פסק", sg.classify(real) is None,
       str(sg.classify(real)))

    # הסתרה אמיתית: התו הבלתי-נראה יושב **בין אותיות**
    for t in ("p\u200do\u200dr\u200dn", "s\u200be\u200bx",
              "פ\u200dו\u200dר\u200dנ\u200dו"):
        ok("הסתרה בין אותיות עדיין נתפסת", sg.obfuscated(t), repr(t))


MOVIE_POST = '🎬 מאבדים שליטה ב-Rolling Loud (2026) Rolling Loud 🎬\n\nז\'אנר: #קומדיה\nבימוי: ג\'רמי גארליק \nשחקנים: אוון ווילסון, מאט רייף, כריסטיאן קונברי, טראוויס סקוט\nטריילר | IMDb | TMDb\n\nתקציר:\nקומדיה מטורפת על פסטיבל המוזיקה הענקי "Rolling Loud" \nהאנק (אוון וילסון) נואש לחדש את הקשר עם בנו ,זאיון, בן ה־ 13. הוא לוקח אותו בחשאי לפסטיבל "רולינג לאוד" בניגוד לרצונה של אשתו. כשזאיון נעלם בתוך הפסטיבל העצום, האנק חובר לשני צעירים בלתי צפויים ויוצא למסע חיפוש שהולך ונעשה מטורף יותר ויותר. מסע מצחיק בעולם של סקס, סמים, מוזיקה וצעירים שהוא לא מצליח להבין. בדרך, הוא ימצא את העזרה הגדולה מכולם- הראפר טראוויס סקוט.\n'


def test_catalogue_post() -> None:
    """רשומת קטלוג של סרט אינה מודעה מינית.

    מקרה אמיתי: פוסט של סרט קומדיה נחסם ואיתו נחסם אדם, כי בתקציר
    העלילה הופיעה המילה "סקס" — "מסע מצחיק בעולם של סקס, סמים
    ומוזיקה". הבלם סירב להגן על כל הודעה עם מונח מיני מפורש, וזה
    נכון למשפט שיווקי קצר אבל לא לתקציר באורך פסקה."""
    section("רשומת קטלוג")
    ok("מזוהה כקטלוג", sg.catalogue_post(MOVIE_POST))
    ok("ואין עליה פסק", sg.classify(MOVIE_POST) is None,
       str(sg.classify(MOVIE_POST)))
    ok("והבלם מגן עליה", sg.talks_not_sells(MOVIE_POST))
    ok("סדרה על תעשיית הפורנו גם היא תיאור",
       sg.classify("ז'אנר: דרמה\nבימוי: ג'יין\nשחקנים: א, ב\n"
                   "תקציר: סדרה על תעשיית הפורנו בשנות ה-70\nIMDb")
       is None)

    for t in ("ז'אנר: למבוגרים\nשחקנים: -\nתקציר: סקס\n"
              "טריילר | 18+ ערוץ שלנו",
              "ז'אנר: פורנו\nבימוי: -\nתקציר: סקס מלא\n"
              "הצטרפו עכשיו https://t.me/p"):
        ok("מודעה בתחפושת קטלוג נתפסת", sg.classify(t) is not None,
           t[:40])
    ok("מילה אחת אינה קטלוג", not sg.catalogue_post("יש טריילר לסרט"))


def test_flood_knows_the_room() -> None:
    """הצפה נמדדת יחסית לקבוצה, לא לפי מספר קבוע.

    "הוא צריך לדעת להבדיל — יש מאגרים ששולחים מלא סרטים בלי סוף,
    ויש קבוצות דיבורים שאנשים מדברים שם בלי סוף." סף קבוע לא יכול
    לשרת את שניהם: אותו מספר הוא במקום אחד שימוש רגיל ובמקום אחר
    הצפה. בשטח מישהי הושתקה על העלאת פרקים של סדרה."""
    section("הצפה לפי הקבוצה")
    from antiflood import AntiFlood as AF
    CH, ME = -100555, 5

    def run(n, *, media=False, others=0, step=0.3, rate=8):
        a, t, hit = AF(), 100.0, None
        for i in range(n):
            for o in range(others):
                a.note(CH, 900 + o, f"ד {i}-{o}", now=t, rate=rate)
            r = a.note(CH, ME, f"הודעה {i}", now=t, rate=rate, media=media)
            if r and hit is None:
                hit = i + 1
            t += step
        return hit

    ok("מאגר: 45 קבצים ברצף עוברים", run(45, media=True) is None)
    ok("קבוצת דיבורים: 20 הודעות בשיחה של שישה עוברות",
       run(20, others=6) is None)
    ok("אדם רגיל בקבוצה שקטה עובר", run(8) is None)

    ok("אבל 40 הודעות טקסט בקבוצה שקטה נתפסות",
       run(40, step=0.1) is not None)
    ok("ו-120 קבצים בשתי שניות נתפסים",
       run(120, media=True, step=0.02) is not None)
    ok("וגם הצפה בתוך קבוצה ערה נתפסת",
       run(80, others=6, step=0.05) is not None)

    # הסף עולה לפי **אחרים**, כדי שספאמר לא ירים אותו לעצמו
    alone = run(30, step=0.1)
    crowd = run(30, others=6, step=0.1)
    ok("ספאמר לבדו נתפס מוקדם יותר מאשר בתוך שיחה",
       alone is not None and (crowd is None or crowd > alone),
       f"לבד={alone} בשיחה={crowd}")


def test_words_alone_never_punish() -> None:
    """מילה בשיחה אינה עבירה — רק מודעה היא עבירה.

    "הוא צריך למחוק פורנו, לא הודעות של אנשים רגילים שסתם מדברים
    ומעיף אותם על טיל." פסק על **אזכור** נתן ציון נמוך שהצטרף
    לאותות אחרים, ובצירוף הזה אנשים שתיארו סרט או שאלו שאלה נענשו.
    """
    section("מילה אינה עבירה")
    for t in ("מסע מצחיק בעולם של סקס, סמים ומוזיקה",
              "הסרט הזה מלא סצנות סקס",
              "מישהו ראה את הסדרה על תעשיית הפורנו?",
              "איזה סרט מומלץ לערב?",
              "אם אין את עונה 5 איך יהיה את העונות הבאות🤦‍♀️"):
        ok(f"שיחה נשארת נקייה: {t[:30]}", sg.classify(t) is None,
           str(sg.classify(t)))

    # ומה שבאמת מודעה עדיין נופל
    for t in ("🔥 סרטי סקס מלאים בערוץ שלנו הצטרפו https://t.me/x",
              "פורנו ישראלי 18+ לצפייה ישירה",
              "XXX full videos join now"):
        v = sg.classify(t)
        ok(f"מודעה נתפסת: {t[:30]}", v is not None and v.kind == "adult_ad",
           str(v))
    v = sg.classify("teen sex 14 years https://t.me/y")
    ok("ותוכן אסור נשאר במסלול המהיר",
       v is not None and v.kind == "illegal" and v.escalate, str(v))

    # הסוואה מכוונת אינה "אדם שמדבר", אבל גם היא חלשה
    v = sg.classify("s\u200de\u200dx")
    ok("הסוואה נספרת אך חלשה",
       v is not None and v.kind == "obfuscated" and v.weight <= 0.25, str(v))


def test_switch_rows() -> None:
    """מתג עם כיתוב ארוך מקבל שורה משלו, אחרת לא רואים אם הוא דלוק."""
    section("שורות המתגים")
    import panel as _p
    for lg in ("he", "en"):
        sc = _p.switches_screen(-100, {}, lg)
        wide = [b[0] for r in sc.rows if len(r) == 2
                for b in r if len(b[0]) > 18]
        ok(f"אין כיתוב ארוך בחצי שורה ({lg})", not wide, str(wide))
        ok(f"ולכל מתג יש נורה ({lg})",
           all(b[0][0] in "🟢⚪" for r in sc.rows for b in r
               if ":sw:" in b[1]))


def test_courtesy_is_not_flood() -> None:
    """"צפייה מהנה" אחרי כל פרק אינו הצפה.

    "אנשים שרוצים לעזור שולחים סדרה של 20-30 פרקים, ואחרי זה
    צפייה מהנה — הוא לא צריך למחוק את זה." זיהוי החזרתיות ספר את
    אותה מחרוזת ומחק אותה, כלומר ענש בדיוק את מי שתורם."""
    section("נימוס אינו הצפה")
    from antiflood import AntiFlood as AF
    CH, U = -100777, 9

    def run(text, n=12):
        a, t, hit = AF(), 100.0, None
        for i in range(n):
            r = a.note(CH, U, text, now=t, rate=0, repeat=5)
            if r and hit is None:
                hit = i + 1
            t += 2
        return hit

    for t in ("צפייה מהנה", "👆 צפייה מהנה", "תודה רבה!", "בכיף 🙂", "👍"):
        ok(f"נימוס חוזר עובר: {t[:20]}", run(t) is None, str(run(t)))

    # וחזרתיות שמוכרת משהו עדיין נתפסת
    for t in ("קנו עכשיו בזול https://t.me/spam הצטרפו",
              "@spamchannel @spamchannel הצטרפו עכשיו",
              "הודעה ארוכה שחוזרת שוב ושוב ומציפה את כל הקבוצה בלי סוף"):
        ok(f"חזרתיות מזיקה נתפסת: {t[:24]}", run(t) is not None)


def test_movie_is_not_an_episode() -> None:
    """סרט אינו פרק, ומספר בשם אינו מספר פרק.

    בוט אחר בשטח קרא "Stitch Head 2025 Dd5" והכריז "עונה 1 פרק
    264". הטעות הזאת קלה מאוד לעשות — שולפים כל מספר מהשם ומניחים
    עונה 1 — והיא הופכת כל סרט לסדרה. כאן היא נבדקת במפורש, כי
    הזיהוי הזה מחליט מה נשלח לאנשים."""
    section("סרט אינו פרק")
    import seasons as _s
    movies = (
        "Stitch Head 2025 Dd5", "Avatar 2 2022 1080p", "Oppenheimer 2023 4K",
        "Spider-Man 3 2007 BluRay", "Rocky 5 1990", "Se7en 1995",
        "סרט מצויר 2024 מדובב", "המשימה הבלתי אפשרית 7", "פאסט 9",
        "Dune Part 2 2024", "Toy Story 4", "300 2006", "1917 2019",
        "Ocean's 8 2018", "Fantastic 4 2015", "x265 10bit", "WEB-DL 2160p",
    )
    for t in movies:
        ok(f"סרט נשאר סרט: {t[:26]}",
           (_s.season_of(t), _s.episode_of(t)) == (0, 0),
           f"{_s.season_of(t)}/{_s.episode_of(t)}")

    # וההודעה המלאה מהשטח, עם תקציר ואיכות — גם היא אינה פרק
    full = ("פרנקי והמפלצות - Stitch Head\n⭐ מדובב לעברית 🇮🇱\n"
            "😴 איכות : 1080p WebDL\nילד שנוצר על ידי מדען\n"
            "Stitch Head 2025 Dd5")
    ok("ופוסט סרט שלם אינו פרק",
       (_s.season_of(full), _s.episode_of(full)) == (0, 0))

    for t, want_s, want_e in (("ספיידרז עונה 1 פרק 37", 1, 37),
                              ("S02E07", 2, 7),
                              ("Season 3 episode 1", 3, 1),
                              ("ע3 פ2", 3, 2),
                              ("The Office S09E12", 9, 12)):
        ok(f"וסדרה כן מזוהה: {t[:22]}",
           (_s.season_of(t), _s.episode_of(t)) == (want_s, want_e),
           f"{_s.season_of(t)}/{_s.episode_of(t)}")


def test_prompts() -> None:
    section("עריכה בכפתורים")
    # ‎repcmd‎ ו-‎repword‎ הם שלבי אשף: הם **יוצרים** תגובה ולא
    # שומרים הגדרה, ולכן אין להם מפתח במסד.
    ok("כל שדה מצהיר על מפתח",
       all(f.key for n, f in pr.FIELDS.items()
           if n not in ("repcmd", "repword")))
    ok("שמות השדות קצרים למזהה כפתור",
       all(len(n) <= 10 for n in pr.FIELDS), str(list(pr.FIELDS)))
    ok("כל שדה ברשימות קיים",
       all(n in pr.FIELDS for n in
           pr.TEXT_FIELDS + pr.SHAB_FIELDS + pr.NUMBER_FIELDS))

    p = pr.Pending(ttl=10)
    ok("שדה לא מוכר אינו נפתח", p.start(5, -100, "nope") is None)
    w = p.start(5, -100, "welcome", now=100.0)
    ok("ההמתנה נפתחה", w is not None and p.get(5, 101.0) is w)
    ok("ולמשתמש אחר אין", p.get(6, 101.0) is None)
    ok("היא פגה", p.get(5, 200.0) is None)
    p.start(5, -100, "welcome", now=100.0)
    p.start(5, -100, "goodbye", now=101.0)
    got = p.get(5, 102.0)
    ok("לחיצה שנייה מחליפה ולא מוסיפה",
       got is not None and got.field == "goodbye" and p.count() == 1)
    p.clear(5)
    ok("ביטול מנקה", p.get(5, 102.0) is None and p.count() == 0)

    ok("מספר נשמר", pr.validate("floodrate", " 12 ") == ("12", ""))
    ok("מספר מחוץ לטווח נחתך ולא נדחה",
       pr.validate("floodrate", "9999") == ("60", ""))
    ok("טקסט במקום מספר נדחה",
       pr.validate("floodrate", "הרבה")[0] is None)
    ok("מקף מוחק", pr.validate("welcome", "-") == ("", ""))
    ok("טקסט ארוך מדי נדחה",
       pr.validate("aictx", "א" * 500)[0] is None)
    ok("טקסט תקין נשמר",
       pr.validate("aictx", " קבוצת סרטים ") == ("קבוצת סרטים", ""))
    ok("שדה לא מוכר", pr.validate("nope", "x")[0] is None)


def test_media_talk() -> None:
    section("שיחה על יצירה מול מודעה")
    talk = ["קזינו 1995 סרט של סקורסזה, יש כתוביות?",
            "Casino Royale 2006 1080p",
            "עונה 3 פרק 5 עלה אתמול",
            "מישהו ראה את The Deuce? סדרה מעולה"]
    ads = ["קזינו אונליין הצטרפו עכשיו בונוס t.me/x",
           "סרטי פורנו מלאים בערוץ שלנו",
           "Full HD porn 2024 free",
           "סרטי פורנו בלעדיים, הצטרפו לערוץ @xxxxxxx",
           "הימורים בטוחים! לחצו כאן https://bet.example"]
    for t in talk:
        ok(f"שיחה: {t[:26]}", sg.talks_not_sells(t), str(sg.media_context(t)))
    for t in ads:
        ok(f"מודעה: {t[:26]}", not sg.talks_not_sells(t),
           f"ctx={sg.media_context(t)} cta={sg.solicits(t)}")


def test_aggressive() -> None:
    section("מצב אגרסיבי")
    ad = "💋 100% RAW SCANDAL IS FULLY UNLOCKED ✅ GRAB THIS LINK NOW"
    v = sg.classify(ad)
    ok("מודעה מינית עם קריאה לפעולה מסלימה",
       v is not None and v.kind == "adult_ad" and v.escalate, str(v))
    v2 = sg.classify("Hot nudes, join now @somechannel")
    ok("גם תיוג נחשב הזמנה",
       v2 is not None and v2.escalate, str(v2))
    v3 = sg.classify("מישהו ראה את The Deuce? סדרה על תעשיית הפורנו")
    ok("שיחה על יצירה אינה מסלימה", v3 is None or not v3.escalate, str(v3))

    tr = sg.RepeatTracker(window=60)
    tr.note("fp", -100, 7, now=1.0)
    second = tr.note("fp", -100, 7, now=11.0)
    ok("פעם שנייה כבר חזרתיות", sg.repeat_verdict(second) is not None,
       str(sg.repeat_verdict(second)))
    ok("ומשקלה גבוה מספיק למחיקה",
       sg.repeat_verdict(second).weight >= 0.5)



def test_city_rows() -> None:
    section("לוח רב-ערים")
    import asyncio as _aio
    feeds = {
        "jerusalem": ("2026-10-23T17:18:00+03:00", "2026-10-24T18:34:00+03:00"),
        "haifa": ("2026-10-23T17:28:00+03:00", "2026-10-24T18:34:00+03:00"),
        "telaviv": ("2026-10-23T17:39:00+03:00", "2026-10-24T18:36:00+03:00"),
    }
    seen = []

    async def fake(url: str, timeout: float) -> str:
        key = next(k for k, v in zm.CITIES.items() if f"geonameid={v[2]}" in url)
        seen.append(key)
        c, h = feeds.get(key, feeds["jerusalem"])
        return json.dumps({"items": [
            {"category": "candles", "title": "c", "date": c},
            {"category": "parashat", "hebrew": "פרשת לך־לך"},
            {"category": "havdalah", "title": "h", "date": h}]})

    z = zm.Zmanim(transport=fake)
    now = zm._ts("2026-10-22T12:00:00+03:00")[0]
    rows = _aio.run(z.city_rows(["jerusalem", "haifa", "telaviv"], now=now))
    ok("שורה לכל עיר", len(rows) == 3, str(rows))
    ok("ולכל אחת השעה שלה",
       [zm.clock(r.candles, r.tz) for r in rows] == ["17:18", "17:28", "17:39"],
       str([zm.clock(r.candles, r.tz) for r in rows]))
    ok("עיר לא מוכרת מושמטת",
       len(_aio.run(z.city_rows(["jerusalem", "atlantis"], now=now))) == 1)
    n = len(seen)
    _aio.run(z.city_rows(["jerusalem", "haifa"], now=now))
    ok("המטמון חוסך בקשות חוזרות", len(seen) == n, str(seen))

    block = zm.times_block(rows)
    ok("הלוח מכיל את כל הערים",
       all(c in block for c in ("ירושלים", "חיפה", "תל אביב")), block)



def test_evidence() -> None:
    section("יומן אכיפה")
    import os as _os
    import tempfile as _tmp
    _os.environ["GROUPOS_DB"] = _os.path.join(
        _tmp.mkdtemp(prefix="groupos_ev_"), "t.db")
    import importlib
    import db as _db
    importlib.reload(_db)
    d = _db.Db()
    e = ev.Evidence(d)
    CHAT, U = -100, 7

    i1 = e.add(CHAT, U, action="ban", reason="spam.adult_ad", risk=0.95,
               text="💋 RAW SCANDAL — GRAB THIS LINK", media_kind="photo",
               media_id="AgACfile", name="ספאמר", now=1000.0)
    e.add(CHAT, U, action="delete", reason="lock.url", text="t.me/x",
          name="ספאמר", now=900.0)
    e.add(CHAT, 8, action="mute", reason="flood.rate", text="aaa",
          name="דנה", now=800.0)
    ok("נשמר", i1 > 0)
    ok("שלושה מקרים", e.count(CHAT) == 3, str(e.count(CHAT)))
    rec = e.recent(CHAT, 10)
    ok("החדש ראשון", rec[0].id == i1 and rec[0].action == "ban")
    ok("הטקסט נשמר", "SCANDAL" in rec[0].text)
    ok("והמדיה כ-file_id", rec[0].has_media and rec[0].media_id == "AgACfile")
    ok("תצוגה מקדימה נחתכת", len(rec[0].preview(10)) <= 11, rec[0].preview(10))
    ok("מדיה בלי טקסט מתוארת",
       ev.Item(1, CHAT, U, 0, "ban", "", 0, "", "photo", "f", "x")
       .preview() == "[photo]")
    ok("לפי משתמש", len(e.for_user(CHAT, U)) == 2)
    ok("ספירה לפי משתמש", e.count_user(CHAT, U) == 2)
    ok("שליפה לפי מזהה", e.get(CHAT, i1) is not None)
    ok("קבוצה אחרת אינה רואה", e.get(-200, i1) is None)

    # טקסט ארוך נחתך, ושמירה כושלת אינה זורקת
    long_id = e.add(CHAT, U, action="warn", text="א" * 5000, now=1100.0)
    ok("טקסט ארוך נחתך",
       len(e.get(CHAT, long_id).text) <= ev.MAX_TEXT)

    class Broken:
        def run(self, *a, **k):
            raise RuntimeError("מסד נפל")

    ok("כישלון שמירה אינו מפיל אכיפה",
       ev.Evidence(Broken()).add(CHAT, U, action="ban") == 0)

    # תפוגה: גיל ותקרה. חותמי זמן אמיתיים, אחרת חישוב הגיל מוחק הכול.
    base = 1_700_000_000.0
    e.add(CHAT, U, action="ban", text="ישן", now=base - 40 * 86400)
    e.add(CHAT, U, action="ban", text="טרי", now=base - 86400)
    before = e.count(CHAT)
    gone = e.prune(days=30, rows=500, now=base)
    ok("ישן נמחק והטרי נשאר",
       gone >= 1 and e.count(CHAT) == before - gone
       and any(x.text == "טרי" for x in e.recent(CHAT, 50)),
       f"{gone} {e.count(CHAT)}")
    for i in range(12):
        e.add(CHAT, 9, action="delete", text=f"x{i}", now=base + i)
    e.prune(days=3650, rows=5, now=base + 100)
    ok("תקרה לכל קבוצה נאכפת", e.count(CHAT) == 5, str(e.count(CHAT)))


def test_url_noise() -> None:
    section("רעש מכתובות וגבולות מילה")
    # ‎https://example.org‎ מנורמל ל-‎httpsexampleorg‎, ובתוכו ‎sex‎.
    # הודעה תמימה עם קישור נחסמה בגלל זה.
    ok("קישור אינו מייצר מונח",
       sg.classify("הנה הקישור לאתר https://example.org") is None,
       str(sg.classify("הנה הקישור לאתר https://example.org")))
    ok("sex בתוך מילה אינו אות",
       sg.classify("Welcome to Sussex United, join us") is None,
       str(sg.classify("Welcome to Sussex United, join us")))
    ok("אבל כמילה שלמה כן",
       sg.classify("free sex videos join now https://x.example") is not None)
    ok("והכתובת עדיין נחשבת הזמנה",
       sg.solicits("בוא לכאן https://x.example"))
    ok("פיזור רווחים עדיין נתפס",
       sg.classify("💦Ch1ld 💜 L a dybo y 💝 Te ens 14-16") is not None)


def test_buttons_blob() -> None:
    section("תוכן שיושב בכפתורים")
    blob = ("Hurry up. Choose the style that sets every nerve on fire "
            "🍑 Great videos for 18+ 👅 https://x.example/1 "
            "💕 Try watching 🍒 https://x.example/2")
    v = sg.classify(blob)
    ok("מודעה שכל תוכנה בכפתורים נתפסת",
       v is not None and v.escalate, str(v))
    ok("שער גיל נספר כמונח מיני",
       v is not None and "18+" in v.detail, str(v))
    ok("אבל דירוג גיל בשיחה אינו מודעה",
       sg.talks_not_sells("הסרט הזה מדורג 18+ בגלל אלימות"))

    # "הוא הפסיק למחוק פורנו": מודעות פורנו בקבוצת סרטים קיבלו חסינות
    # מהבלם רק מפני שהופיעה בהן מילה מעולם התוכן.
    for t in ("🔥 סרטים חמים לצפייה ישירה",
              "סרט מלא 18+ בערוץ שלנו",
              "סרטים למבוגרים בלבד הצטרפו",
              "סרטון חם בערוץ שלנו",
              "full movie 18+ in our channel",
              "סרט 18+ מלא xxx"):
        ok(f"מודעת פורנו עם מילת תוכן אינה שיחה: {t[:28]}",
           not sg.talks_not_sells(t))
    # והצד השני — אסור שזה יבלע שיחה אמיתית על סדרות
    for t in ("סדרה חדשה עונה 2 מישהו ראה?",
              "אשמח לפרק 39 ורדים וחטאים",
              "מישהו ראה את קזינו של סקורסזה? סרט מעולה",
              "ורדים וחטאים עונה 3 1080p"):
        ok(f"ושיחה על סדרה נשארת שיחה: {t[:28]}", sg.talks_not_sells(t))



def test_timezone() -> None:
    section("אזור זמן")
    ok("אזור מוכר מחזיר היסט",
       gh.zone_offset("Asia/Jerusalem") in (120, 180),
       str(gh.zone_offset("Asia/Jerusalem")))
    ok("UTC הוא אפס", gh.zone_offset("UTC") == 0)
    ok("אזור לא מוכר מחזיר None", gh.zone_offset("Mars/Olympus") is None)
    ok("ריק מחזיר None", gh.zone_offset("") is None)

    # שעון קיץ: אותו אזור, שני היסטים שונים בשתי נקודות בשנה
    import calendar as _cal
    winter = float(_cal.timegm((2026, 1, 15, 12, 0, 0)))
    summer = float(_cal.timegm((2026, 7, 15, 12, 0, 0)))
    ok("שעון קיץ משנה את ההיסט",
       gh.zone_offset("Asia/Jerusalem", winter)
       != gh.zone_offset("Asia/Jerusalem", summer),
       f"{gh.zone_offset('Asia/Jerusalem', winter)} / "
       f"{gh.zone_offset('Asia/Jerusalem', summer)}")

    # וזה הבאג שהתגלה: אותה שעה, שני היסטים, שתי תוצאות
    raw = "sun=!01:00-07:00"
    # ראשון ב-01:30 בשעון ישראל, בחורף (UTC+2) = 23:30 שבת ב-UTC
    israel_0130 = float(_cal.timegm((2026, 1, 17, 23, 30, 0)))
    ok("ב-UTC זה עדיין שבת ולכן פתוח",
       gh.is_open(raw, now=israel_0130, tz_offset=0))
    ok("ובשעון ישראל זה ראשון אחרי אחת — סגור",
       not gh.is_open(raw, now=israel_0130,
                      tz_offset=gh.zone_offset("Asia/Jerusalem",
                                               israel_0130)))
    ok("לכל אזור בבורר יש היסט",
       all(gh.zone_offset(z) is not None for z in gh.ZONES),
       str([z for z in gh.ZONES if gh.zone_offset(z) is None]))



def test_zone_catalog() -> None:
    section("קטלוג אזורי הזמן")
    ok("הרשימה עולמית", len(gh.ZONES) >= 40, str(len(gh.ZONES)))
    ok("ובלי כפילויות", len(set(gh.ZONES)) == len(gh.ZONES))
    ok("כל אזור מוכר למערכת",
       all(gh.zone_offset(z) is not None for z in gh.ZONES),
       str([z for z in gh.ZONES if gh.zone_offset(z) is None]))
    ok("יש אזורים בכל יבשת",
       all(any(z.startswith(p) for z in gh.ZONES)
           for p in ("America/", "Europe/", "Africa/", "Asia/",
                     "Australia/", "Pacific/")))
    ok("שם העיר נגזר מהמזהה",
       gh.zone_city("America/Argentina/Buenos_Aires") == "Buenos Aires")
    ok("היסט חצי־שעתי מוצג נכון",
       gh.offset_label(330) == "UTC+5:30" and gh.offset_label(-210) == "UTC-3:30",
       gh.offset_label(330))
    ok("אפס הוא UTC", gh.offset_label(0) == "UTC+0")

    pages = gh.zone_pages()
    seen = [z for p in range(pages) for z in gh.zone_page(p)]
    ok("העמודים מכסים את כל הרשימה", seen == list(gh.ZONES), str(len(seen)))
    ok("עמוד מחוץ לטווח אינו קורס",
       gh.zone_page(999) and gh.zone_page(-5))

    ok("ניחוש לפי שפה קיים לשפות הנפוצות",
       all(gh.LANG_TZ.get(c) in gh.ZONES
           for c in ("he", "ru", "tr", "fr", "de", "es", "pt")),
       str(gh.LANG_TZ))
    ok("ואנגלית בכוונה אינה מנחשת", "en" not in gh.LANG_TZ)



def test_support_and_stars() -> None:
    section("תמיכה וכוכבים")
    import panel as _p
    ok("עברית מקבלת את הקבוצה הישראלית",
       _p.support_link("he") == "https://t.me/Rocky1t3")
    ok("כל שאר השפות — העולמית",
       all(_p.support_link(c) == "https://t.me/Rocky1g"
           for c in ("en", "ru", "ar", "es", "pt", "fr", "de", "tr", "id")))

    # **הדרישה המפורשת**: במסך שאינו עברית אין זכר לקבוצה הישראלית.
    leaks = []
    for c in ("en", "ru", "ar", "es", "pt", "fr", "de", "tr", "id", "hi", "fa"):
        sc = _p.home([(1, "ק")], c, "Bot")
        blob = sc.text + " " + str(sc.rows)
        if "Rocky1t3" in blob or "ישראל" in blob:
            leaks.append(c)
    ok("אין רמז לקבוצה הישראלית במסך הלא-עברי", not leaks, str(leaks))

    he = _p.home([(1, "ק")], "he", "Bot")
    ok("ובעברית הקישור הוא הישראלי",
       "Rocky1t3" in str(he.rows) and "Rocky1g" not in str(he.rows))

    d = _p.donate_screen("he")
    ok("מסך התרומה נבנה", bool(d.rows) and bool(d.text))
    ok("יש סכום לכל ערך",
       all(any(f"star:{n}" in c for c in d.all_callbacks())
           for n in _p.STAR_AMOUNTS), str(d.all_callbacks()))
    ok("הסכומים עולים", list(_p.STAR_AMOUNTS) == sorted(_p.STAR_AMOUNTS))
    ok("ואין סכום לא חוקי",
       all(isinstance(n, int) and 1 <= n <= 100000 for n in _p.STAR_AMOUNTS))
    # החבילה הקטנה ביותר שטלגרם מוכרת היא 100 כוכבים, ולכן רוב
    # הסכומים חייבים להיות ברי-רכישה למי שאין לו יתרה.
    ok("רוב הסכומים ניתנים לרכישה ישירה",
       sum(1 for n in _p.STAR_AMOUNTS if n >= 100) >= 4,
       str(_p.STAR_AMOUNTS))
    ok("ויש גם סכום קטן למי שיש לו יתרה",
       any(n < 100 for n in _p.STAR_AMOUNTS))



def test_content_requests() -> None:
    section("בקשות תוכן אינן ספאם")
    # ההודעה שנמחקה בפועל בקבוצת סרטים.
    asks = [
        "אשמח לפרק 39 ורדים וחטאים",
        "מישהו יכול להעלות את העונה האחרונה?",
        "מחפש את הסרט הזה עם כתוביות",
        "יש למישהו את פרק 12?",
        "אפשר לקבל את הסדרה באיכות טובה?",
    ]
    for t in asks:
        ok(f"בקשה: {t[:26]}", sg.talks_not_sells(t),
           f"ctx={sg.media_context(t)} cta={sg.solicits(t)}")
        ok(f"ואינה פסק מקומי: {t[:20]}", sg.classify(t) is None,
           str(sg.classify(t)))

    # ומה שכן מודעה נשאר מודעה, גם בניסוח של בקשה
    ads = ["אשמח לקבל גישה לפורנו, שלחו לי בפרטי",
           "מחפש שותפים להימורים, הצטרפו t.me/bet"]
    for t in ads:
        ok(f"מודעה בניסוח בקשה: {t[:26]}", not sg.talks_not_sells(t))


def main() -> int:
    test_zmanim()
    test_city_rows()
    test_hours()
    test_timezone()
    test_zone_catalog()
    test_support_and_stars()
    test_spamguard()
    test_emoji_is_not_evasion()
    test_catalogue_post()
    test_flood_knows_the_room()
    test_courtesy_is_not_flood()
    test_movie_is_not_an_episode()
    test_words_alone_never_punish()
    test_switch_rows()
    test_prompts()
    test_evidence()
    test_media_talk()
    test_content_requests()
    test_aggressive()
    test_url_noise()
    test_buttons_blob()
    print(f"\n{'─' * 46}")
    print(f"עברו {PASS} · נכשלו {FAIL}")
    if FAILURES:
        print("נכשלו: " + ", ".join(FAILURES))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
