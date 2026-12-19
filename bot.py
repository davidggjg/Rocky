#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bot — מתאם טלגרם. השכבה הדקה היחידה שיודעת ש-aiogram קיים.

## הכלל שמחזיק את כל הארכיטקטורה

מודול אחד בלבד מייבא ‎aiogram‎ — זה. ‎db‎, ‎permissions‎, ‎audit‎, ‎locks‎,
‎moderation‎, ‎panel‎ ו-‎ratelimit‎ אינם יודעים שקיים טלגרם, ולכן 134 בדיקות
רצות בלי טוקן ובלי רשת.

## הקבוצה נשארת נקייה

שתי החלטות:

  **ניהול בפרטי.** כל ההגדרות דרך ‎/start‎ בצ'אט הפרטי — רשימת הקבוצות,
  ואז כפתורים. אין צורך לשלוח פקודות בקבוצה כדי לנעול אותה.

  **ניקוי אוטומטי.** פקודה שכן נשלחת בקבוצה, והתשובה עליה, נמחקות אחרי
  זמן שנקבע בהגדרות. כך הקבוצה לא מתמלאת בהודעות ניהול.

## זיהוי מנהלים

טלגרם היא מקור האמת. מי שמנהל בקבוצה מקבל ‎admin‎ אצלנו, והבעלים מקבל
‎owner‎ — בסנכרון עצל ששומר תשובה לחמש דקות, כי ‎getChatAdministrators‎
נספרת במכסת הבקשות.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import os
import re
import sys
import secrets
import time
from functools import wraps
from typing import Callable, Optional

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ChatType, ParseMode
from aiogram.exceptions import (TelegramAPIError, TelegramBadRequest,
                                TelegramForbiddenError, TelegramNotFound,
                                TelegramRetryAfter)
from aiogram.filters import Command, CommandStart
from aiogram.types import (BufferedInputFile, BotCommand,
                           EphemeralMessageParameters, LabeledPrice,
                           PreCheckoutQuery,
                           BotCommandScopeAllChatAdministrators,
                           BotCommandScopeAllGroupChats, BotCommandScopeChat,
                           CallbackQuery, ChatMemberUpdated,
                           ChatPermissions, InlineKeyboardButton,
                           InlineKeyboardMarkup, Message)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import i18n                                     # noqa: E402
import panel                                    # noqa: E402
import ai as aimod                              # noqa: E402
import aiclient                                 # noqa: E402
import aikeys                                   # noqa: E402
import backup                                   # noqa: E402
import analytics                                # noqa: E402
import automation as auto                       # noqa: E402
import disabling                                # noqa: E402
import linksec                                  # noqa: E402
import policy                                   # noqa: E402
import scheduler as schedmod                    # noqa: E402
import seasons                                  # noqa: E402
import captcha as cap                           # noqa: E402
import customcmd                                # noqa: E402
import emergency as emerg                       # noqa: E402
import templates as tpl                         # noqa: E402
import vision                                   # noqa: E402
import zmanim                                   # noqa: E402
import grouphours                               # noqa: E402
import spamguard                                # noqa: E402
import prompts                                  # noqa: E402
import evidence as evi                          # noqa: E402
import voice                                    # noqa: E402
from allowlist import Allowlist                 # noqa: E402
from antiflood import AntiFlood                 # noqa: E402
import federation                               # noqa: E402
from federation import Federations              # noqa: E402
from reputation import Reputation               # noqa: E402
from audit import Audit                         # noqa: E402
from blocklist import Blocklist                 # noqa: E402
from content import (Filters, Notes, GOODBYE_KEY, RULES_KEY,  # noqa: E402
                     WELCOME_KEY, parse_buttons)
from db import Db                               # noqa: E402
from locks import ACTIONS, LOCK_TYPES, Locks    # noqa: E402
from moderation import Moderation, parse_policy  # noqa: E402
from permissions import Permissions, RANK       # noqa: E402
from ratelimit import RateGuard                 # noqa: E402
from reports import Reports                     # noqa: E402

log = logging.getLogger("groupos")

# 78 = EX_CONFIG. ה-unit מורה לא להפעיל מחדש עליו: טוקן שגוי לא יתקן
# את עצמו בניסיון ה-12, הוא רק שורף מעבד.
EX_CONFIG = 78

def _int_env(name: str) -> int:
    try:
        return int(os.environ.get(name, "0").strip() or 0)
    except ValueError:
        return 0


TOKEN = os.environ.get("GROUPOS_TOKEN", "").strip()
# בעל הבוט — מי שמריץ אותו על השרת שלו.
#
# זה אינו תפקיד בקבוצה אלא בעלות על השירות: רק הוא רואה את רשימת
# **כל** הקבוצות שהבוט נמצא בהן ומה נעשה בהן. בוט שמשרת קבוצות
# של אנשים אחרים צריך שמי שמפעיל אותו יוכל לראות שלא משתמשים בו
# לרעה — ושאיש מלבדו לא יוכל.
#
# ממשתנה סביבה ולא מהמסד: מי שמחזיק בשרת הוא הבעלים, ולא מי
# שהצליח לכתוב שורה בטבלה.
OWNER_ID = _int_env("GROUPOS_OWNER_ID")
API_BASE = os.environ.get("GROUPOS_API_BASE", "").strip()

db = Db()
perms = Permissions(db)
audit = Audit(db)
locks = Locks(db)
mod = Moderation(db, audit)
notes = Notes(db)
filters = Filters(db)
blocks = Blocklist(db)
flood = AntiFlood()
pending = cap.Pending()
allow = Allowlist(db)
# המפתחות נטענים ממשתני סביבה בלבד ולעולם לא מהמסד: מסד עובר בגיבוי,
# ו-.env עם הרשאות 600 לא.
ai = aikeys.Providers.from_env()
brain = aiclient.AIClient(ai)
sched = schedmod.Scheduler(db)
zman = zmanim.Zmanim()
repeats = spamguard.RepeatTracker()
waiting = prompts.Pending()
proof = evi.Evidence(db)
feds = Federations(db)
rep = Reputation(db)
rpt = Reports(db)
cmds = customcmd.CustomCmds(db)
lang = i18n.Lang(db)
guard = RateGuard()
dp = Dispatcher()
bot: Optional[Bot] = None

GROUP_TYPES = (ChatType.GROUP, ChatType.SUPERGROUP)
_admin_cache: dict[int, tuple[float, dict[int, str]]] = {}
# ברירות המחדל של הגנת ההצפה, לדריסה פר-קבוצה דרך settings
# שמונה הודעות בעשר שניות היה סף של "קבוצה שקטה", והוא הוחל על
# כל קבוצה. בקבוצה שמדברים בה זה פשוט אנשים שמדברים.
AF_RATE, AF_WINDOW, AF_REPEAT, AF_MENTIONS = 15, 10, 5, 8
# תקרת מחיקה בפעולה אחת. כל מחיקה היא קריאת API, ומחיקה של 5000
# הודעות תתקע את הבוט לכל הקבוצות האחרות לדקות.
PURGE_MAX = 200
# תקרת הודעות בתשובה אחת של הדק.
#
# שלושים ולא שלוש מאות, ולא בגלל אחסון: טלגרם מגבילה בוט לכ-20
# הודעות לדקה בקבוצה, ותשובה של 300 הודעות פירושה בוט חנוק לכל
# הקבוצות האחרות לרבע שעה. שומר המכסות מווסת את הקצב ממילא, והתקרה
# הזאת היא מה שמונע מהדק אחד להפוך להצפה.
# כמה הודעות תגובה אחת יכולה להחזיק.
#
# "אפשר עד 30, אני רוצה שזה יהיה לא מוגבל." עונה שלמה היא ארבעים
# פרקים, וסדרה עם חמש עונות היא מאתיים — 30 היה מספר שנבחר בלי
# לחשוב על המקרה הזה. התקרה כאן היא רק הגנה מפני טעות (לולאה,
# העברה אוטומטית), ולא מגבלת שימוש: מי שמגיע אליה באמת צריך לפצל
# את התגובה ממילא.
#
# ומה שבאמת פתר את הבעיה אינו המספר אלא **בחירת עונה**: תגובה
# שפורסת מאתיים הודעות בבת אחת אינה שימושית גם אם מותר לה.
FILTER_ITEMS_MAX = 1000

# איסוף הודעות למתג אחד: ‎(צ'אט, מנהל) → (סוג, הדק, מתי התחיל)‎.
# בזיכרון, כי זו פעולה של דקה — לא מצב ששורד אתחול.
# כמה זמן איסוף נשאר פתוח **בלי פעילות**.
#
# זה היה קבוע מרגע הפתיחה ולא התחדש, ולכן מי שהעלה 52 פרקים ראה
# את המונה נתקע על 28: רבע שעה אחרי הלחיצה האיסוף נסגר, וכל מה
# שהוא המשיך לשלוח נבלע בשקט. העלאה של עונה שלמה אורכת יותר מרבע
# שעה, ובצדק.
#
# עכשיו זה חלון מתגלגל: כל הודעה שנקלטה מאריכה אותו. מי שממשיך
# לשלוח לא ייפול באמצע, ומי שהלך באמת ייסגר.
BULK_TTL = 3600.0
_bulk: dict[tuple[int, int], tuple[str, str, float]] = {}
ADMIN_TTL = 300


# ── שליחה ומחיקה ───────────────────────────────────────────────────────────
def _ephemeral(chat_id: int, user_id: Optional[int]):
    """פרמטרי "רק הוא רואה", או ‎None‎.

    טלגרם הוסיפה ב-2026 הודעות שנראות למשתמש אחד בלבד בתוך הקבוצה
    (‎EphemeralMessageParameters‎). זה בדיוק מה שברכת כניסה צריכה
    להיות: הנכנס רואה אותה, ואלף החברים האחרים לא רואים כלום.

    המתג הוא פר-קבוצה, כי יש קבוצות שדווקא רוצות שכולם יראו מי נכנס."""
    if not user_id or db.get(chat_id, "ephemeral", "1") != "1":
        return None
    return EphemeralMessageParameters(receiver_user_id=user_id)


# למה השליחה האחרונה לכל צ'אט נכשלה.
#
# שליחה שנכשלת נרשמה ללוג וזהו. בקבוצה זה נראה כך: הנעילה עבדה,
# ההודעה לא הופיעה, ואין שום רמז למה — "זה כן נעל ופתח אבל לא שלח
# שום הודעה". הסיבה קיימת, היא פשוט לא הגיעה לאף אחד.
_last_send_error: dict[int, str] = {}


async def send(chat_id: int, text: str, *, is_group: bool = True,
               markup=None, clean_after: Optional[int] = None,
               thread_id: Optional[int] = None,
               to_user: Optional[int] = None) -> Optional[Message]:
    """היציאה היחידה. עוברת דרך שומר המכסות תמיד.

    ‎thread_id‎ הוא הנושא בקבוצת נושאים. בלעדיו **כל** מה שהבוט אומר
    נוחת ב"כללי" — גם תשובה להודעה שנשלחה בנושא אחר לגמרי. מבחוץ זה
    נראה בדיוק כמו בוט שלא רואה את שאר הנושאים, וזו בדיוק התלונה
    שהגיעה: הוא רואה הכול, הוא פשוט ענה במקום אחד.

    נושא שנסגר או נמחק מחזיר שגיאה מטלגרם; במקרה כזה נשלחת ההודעה
    בלי נושא ולא נבלעת."""
    await guard.acquire(chat_id, is_group)
    try:
        m = await bot.send_message(
            chat_id, text, reply_markup=markup,
            message_thread_id=thread_id,
            ephemeral_message_parameters=_ephemeral(chat_id, to_user))
    except TelegramRetryAfter as e:
        guard.note_flood_wait(chat_id, float(e.retry_after))
        log.warning("FloodWait %ss בצ'אט %s", e.retry_after, chat_id)
        return None
    except TelegramAPIError as e:
        # הודעה אישית שנדחתה (שרת ישן, או צ'אט שאינו תומך) נשלחת
        # כרגיל. עדיף שכולם יראו ברכה מאשר שאיש לא יראה אותה.
        if to_user is not None:
            log.info("הודעה אישית בצ'אט %s נדחתה (%s) — שולח לכולם",
                     chat_id, e)
            return await send(chat_id, text, is_group=is_group, markup=markup,
                              clean_after=clean_after, thread_id=thread_id)
        if thread_id is not None:
            log.info("שליחה לנושא %s בצ'אט %s נכשלה (%s) — שולח בכללי",
                     thread_id, chat_id, e)
            return await send(chat_id, text, is_group=is_group, markup=markup,
                              clean_after=clean_after)
        log.warning("שליחה נכשלה בצ'אט %s: %s", chat_id, e)
        _last_send_error[chat_id] = str(e)[:200]
        return None
    if clean_after:
        _schedule_delete(chat_id, m.message_id, clean_after)
    return m


def _schedule_delete(chat_id: int, message_id: int, after: int) -> None:
    """מחיקה מושהית. משימת רקע ולא המתנה, כדי לא לתקוע את הטיפול בהודעה."""
    async def run():
        await asyncio.sleep(after)
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(chat_id, message_id)
    task = asyncio.create_task(run())
    _bg.add(task)
    task.add_done_callback(_bg.discard)


_bg: set = set()


def _thread_of(msg: Optional[Message]) -> Optional[int]:
    """הנושא שההודעה הגיעה ממנו, בקבוצת נושאים.

    ‎is_topic_message‎ הוא התנאי ולא עצם קיומו של ‎message_thread_id‎:
    בקבוצה רגילה השדה מאוכלס גם בתשובה בתוך שרשור, ושליחה אליו שם
    נכשלת."""
    if msg is None:
        return None
    if not getattr(msg, "is_topic_message", False):
        return None
    return getattr(msg, "message_thread_id", None)


def clean_delay(chat_id: int) -> int:
    try:
        return int(db.get(chat_id, "autoclean", "30"))
    except (TypeError, ValueError):
        return 30


def lang_of(msg: Message) -> str:
    """השפה שנקבעה לצ'אט הזה, אחרת שפת הטלגרם של מי ששלח, אחרת אנגלית.

    בצ'אט פרטי ‎chat_id‎ שווה ל-‎user_id‎, ולכן אותה שורה במסד מחזיקה
    גם את שפת הקבוצה וגם את השפה שמשתמש בחר לעצמו."""
    u = msg.from_user
    return lang.resolve(msg.chat.id, u.language_code if u else None)


def T(msg: Message, key: str, /, **kw) -> str:
    """טקסט בשפת הצ'אט.

    ‎/‎ אחרי ‎key‎ הוא תיקון של באג ולא קוסמטיקה: ‎T(msg, "set.done",
    key=key)‎ נתן ‎TypeError: got multiple values for argument 'key'‎,
    כי המפתח נקשר גם כארגומנט מקומי וגם כמציין מקום. זה הפיל בשקט את
    כל המתגים עם ‎on‎/‎off‎ מפורש, את ‎/setclean‎, ‎/setflood‎,
    ‎/floodaction‎, ‎/blockmode‎, ‎/captchatime‎ ואת ‎/aikeys‎ — הערך
    נשמר, התשובה קרסה, והמנהל הסיק שהפקודה לא עובדת.

    פרמטר שהוא **מיקומי בלבד** אינו יכול להתנגש עם שם של מציין מקום,
    ולכן כל המשפחה הזאת נסגרת כאן ולא בשבעה מקומות בנפרד."""
    return i18n.t(key, lang_of(msg), **kw)


# פקודות שהתשובה עליהן שייכת לקבוצה גם כשמנהל שאל. אלה פקודות שכל
# החברים אמורים לראות את התשובה שלהן — חוקים, רשימת מנהלים, הודעה
# נעוצה. כל השאר הוא ניהול, ולניהול אין מה לעשות בשיחה של הקבוצה.
GROUP_OUTPUT = frozenset({
    "rules", "report", "cmds", "adminlist", "pinned", "locktypes",
    "vars", "id", "health", "rep", "top",
})


async def _bad_html(msg: Message, text: str) -> bool:
    """‎True‎ אם טלגרם תדחה את הטקסט — ואז נאמר למנהל למה, עכשיו.

    בלי זה הטקסט נשמר בהצלחה, ובפעם הראשונה שהוא אמור להישלח טלגרם
    דוחה את ההודעה כולה, ‎send_content‎ תופס את החריגה, רושם שורה ביומן
    ומחזיר ‎None‎. כלומר ברכה עם ‎<‎ אחד מיותר "עובדת" בעיני המנהל
    ופשוט לא נשלחת לעולם. זה בדיוק תסמין של "הפעלתי ברכה ולא קרה
    כלום"."""
    err = tpl.check_html(text)
    if not err:
        return False
    await reply(msg, T(msg, "err.bad_html", why=err))
    return True


# ── שתי בוטים באותה קבוצה ─────────────────────────────────────────────────
# קבוצה אחת מריצה את רוקי ואת Rose יחד. לשניהם יש ‎/filter‎, ‎/filters‎,
# ‎/stop‎, ‎/ban‎ — ולטלגרם אין מושג למי המנהל התכוון. התוצאה: המנהל
# כתב ‎/stop‎ כדי לבטל פילטר ב-Rose, ורוקי ענה, **ומחק לו את ההודעה**.
# מבחינת המנהל הבוט השני הפסיק לעבוד.
#
# טלגרם כן נתנה פתרון: ‎/stop@שם_הבוט‎ פונה לבוט אחד בלבד. המתג הזה
# אומר "תתייחס רק לפקודות שפונות אליי בשם", ואז פקודה חשופה שייכת
# לבוט השני ורוקי לא נוגע בה — לא עונה ולא מוחק.
def _addressed_to_me(msg: Message) -> bool:
    """האם הפקודה נכתבה עם ‎@שם_הבוט‎ שלנו."""
    t = (msg.text or "")
    head = t.split()[0] if t.split() else ""
    _, _, at = head.partition("@")
    return bool(at) and at.lower() == (_bot_username or "").lower()


#: פקודות שתמיד שלנו, גם כש-‎onlyme‎ דלוק.
ALWAYS_MINE = frozenset({"here", "diag", "settings", "groupos"})


def _skip_foreign_command(msg: Message) -> bool:
    """‎True‎ = הפקודה אינה שלנו, ואסור לגעת בה בכלל."""
    if msg.chat.type not in GROUP_TYPES:
        return False
    name = _cmd_of(msg)
    if not name:
        return False
    if db.get(msg.chat.id, "onlyme", "0") != "1":
        return False
    if _addressed_to_me(msg):
        return False
    # פקודות שבלעדיהן אי אפשר להגדיר את הבוט בכלל. מי שהדליק את
    # המתג ואז גילה ש-‎/here‎ אינו מגיב נשאר תקוע: הפקודה שנועדה
    # לתקן את ההתנהגות הושתקה בעצמה. מתג אינו אמור לנעול את הדלת
    # מבחוץ, ואלה גם הפקודות שבוט ניהול אחר אינו מכיר.
    if name in ALWAYS_MINE:
        return False
    # פקודה ש**המנהל הגדיר כאן** לעולם אינה של הבוט השני: הוא לא
    # מכיר אותה, היא נוצרה בקבוצה הזאת. המתג נועד להתנגשות בשמות
    # המובנים (‎/filter‎, ‎/stop‎, ‎/ban‎), ולא להשתיק את ‎/סרטים‎ של
    # הקבוצה — וזה בדיוק מה שהוא עשה: מי שהדליק אותו גילה שכל
    # הפקודות שהוא בנה הפסיקו לענות.
    return (cmds.get(msg.chat.id, name) is None
            and filters.by_alias(msg.chat.id, name) is None)


@dp.message.outer_middleware()
async def only_my_commands(handler, event, data):
    """שומר אחד לכל 141 הפקודות. גדר בכל פקודה בנפרד הייתה נשכחת
    באחת מהן, וזו בדיוק זו שתתנגש."""
    if isinstance(event, Message) and _skip_foreign_command(event):
        return None
    return await handler(event, data)


def _cmd_of(msg: Message) -> str:
    t = msg.text or ""
    if not t.startswith("/"):
        return ""
    return t[1:].split()[0].split("@")[0].lower() if len(t) > 1 else ""


def _answer_in_private(msg: Message) -> bool:
    """האם התשובה הזאת צריכה לצאת בפרטי ולא בקבוצה.

    זה התיקון לתלונה "כמעט על הכל הוא מגיב זבל בתוך הקבוצה". פקודת
    ניהול מייצרת שתי הודעות בקבוצה — הפקודה והתשובה — ובקבוצה פעילה
    זה רוב הרעש. ניקוי אוטומטי מוחק אותן אחרי 30 שניות, אבל 30 שניות
    של רעש כפול לכל פעולת ניהול הן עדיין רעש.

    התשובה יוצאת לפרטי רק כשמתקיימים כל אלה:

      * זו קבוצה, וזו פקודה
      * הפקודה אינה מהרשימה שכולם אמורים לראות
      * המתג ‎adminpriv‎ דלוק (ברירת מחדל)
      * הפונה הוא לפחות עוזר — לחבר רגיל אין "ניהול בפרטי", ותשובה
        שתיעלם לו לפרטי רק תבלבל

    ואם השליחה לפרטי נכשלת — למשל מנהל שלא פתח שיחה עם הבוט — יש
    נפילה אחורה לקבוצה. תשובה שנעלמת לגמרי גרועה מתשובה רועשת.
    """
    if msg.chat.type not in GROUP_TYPES or msg.from_user is None:
        return False
    name = _cmd_of(msg)
    if not name or name in GROUP_OUTPUT:
        return False
    if db.get(msg.chat.id, "adminpriv", "1") != "1":
        return False
    return perms.rank_of(msg.chat.id, msg.from_user.id) >= RANK["helper"]


async def reply(msg: Message, text: str, markup=None) -> Optional[Message]:
    """תשובה בקבוצה שמנקה אחריה — גם את הפקודה עצמה."""
    is_group = msg.chat.type in GROUP_TYPES
    if _answer_in_private(msg):
        # הפקודה עצמה נמחקת מיד ולא אחרי שנייה: אין סיבה שהקבוצה תראה
        # אפילו לרגע פקודת ניהול שהתשובה עליה ממילא בפרטי.
        _schedule_delete(msg.chat.id, msg.message_id, 0)
        got = await send(msg.from_user.id, text, is_group=False,
                         markup=markup)
        if got is not None:
            return got
        log.info("adminpriv: לא הצלחתי לשלוח בפרטי ל-%s — עונה בקבוצה",
                 msg.from_user.id)
        # הסיבה היחידה שכמעט תמיד נכונה: המנהל מעולם לא פתח שיחה עם
        # הבוט, וטלגרם אוסר לכתוב ראשון. כפתור שפותח את השיחה הוא
        # ההפרש בין "הבוט לא עונה לי בפרטי" לבין לחיצה אחת — ולכן
        # הוא כאן ולא בתיעוד.
        markup = markup or _private_button(msg.chat.id, lang_of(msg))
        # ואם גם זה לא — לפחות שרק הוא יראה את התשובה בקבוצה.
        return await send(msg.chat.id, text, is_group=True, markup=markup,
                          clean_after=clean_delay(msg.chat.id) or None,
                          thread_id=_thread_of(msg),
                          to_user=msg.from_user.id)
    delay = clean_delay(msg.chat.id) if is_group else 0
    if delay:
        _schedule_delete(msg.chat.id, msg.message_id, delay)
    return await send(msg.chat.id, text, is_group=is_group, markup=markup,
                      clean_after=delay or None,
                      thread_id=_thread_of(msg))


def _private_button(chat_id: int,
                    lg: str) -> Optional[InlineKeyboardMarkup]:
    """כפתור שפותח את הבוט בפרטי, על הקבוצה הזאת."""
    if not _bot_username:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
        text=i18n.t("btn.private", lg),
        url=f"https://t.me/{_bot_username}?start=g{chat_id}")]])


def _button(text: str, data: str) -> InlineKeyboardButton:
    """כפתור רגיל, או כפתור קישור כשהיעד הוא כתובת.

    כך מסך יכול להחזיק גם "הוסף אותי לקבוצה" — פעולה של טלגרם
    עצמה — בלי שהמסכים יצטרכו להכיר את aiogram."""
    if data.startswith("http://") or data.startswith("https://"):
        return InlineKeyboardButton(text=text, url=data)
    return InlineKeyboardButton(text=text, callback_data=data)


def kb(screen: panel.Screen) -> Optional[InlineKeyboardMarkup]:
    if not screen.rows:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [_button(t, c) for t, c in row] for row in screen.rows])


# ── סנכרון מנהלים ──────────────────────────────────────────────────────────
async def sync_admins(chat_id: int, force: bool = False) -> dict[int, str]:
    hit = _admin_cache.get(chat_id)
    if hit and not force and time.time() - hit[0] < ADMIN_TTL:
        return hit[1]
    out: dict[int, str] = {}
    try:
        for m in await bot.get_chat_administrators(chat_id):
            # הבוט עצמו ובוטים אחרים אינם מנהלים אנושיים. בלי הסינון
            # הזה "זוהו 2 מנהלים" בקבוצה שיש בה מנהל אחד — כי הבוט
            # ספר את עצמו, וזה נראה כאילו אותו אדם נקלט פעמיים.
            if m.user.is_bot:
                continue
            role = "owner" if m.status == ChatMemberStatus.CREATOR else "admin"
            out[m.user.id] = role
    except (TelegramForbiddenError, TelegramNotFound) as e:
        # הקבוצה נמחקה, או שהבוט הוסר ממנה. נפילה חזרה למטמון כאן
        # היא בדיוק מה שהשאיר קבוצות מתות ברשימה לנצח.
        _strike(chat_id, str(e)[:80])
        return {}
    except TelegramAPIError as e:
        log.warning("שליפת מנהלים נכשלה ב-%s: %s", chat_id, e)
        return hit[1] if hit else {}
    for uid, role in out.items():
        # לא דורסים תפקיד שהוענק אצלנו ידנית והוא גבוה מזה שטלגרם מדווחת
        cur = perms.role_of(chat_id, uid)
        if RANK.get(cur, 0) < RANK[role]:
            perms.set_role(chat_id, uid, role)
    revoke_missing_admins(chat_id, out)
    _admin_cache[chat_id] = (time.time(), out)
    return out


def revoke_missing_admins(chat_id: int, current: dict[int, str]) -> int:
    """מוריד מניהול כל מי שאינו ברשימת המנהלים של טלגרם. מחזיר כמה.

    זה היה חור אמיתי: הסנכרון רק **העלה** תפקידים, ולכן מנהל שהוסר
    בטלגרם — או שעזב את הקבוצה — נשאר מנהל אצלנו לנצח והמשיך לנהל
    אותה מהפאנל הפרטי. טלגרם היא מקור האמת לניהול, ומקור אמת שלא
    מוריד אינו מקור אמת.

    ‎helper‎ ו-‎moderator‎ שהוענקו ידנית נשארים: הם נמוכים מ-‎admin‎
    ואינם נגזרים מרשימת המנהלים של טלגרם."""
    gone = 0
    for row in db.q("""SELECT user_id, role FROM members
                       WHERE chat_id=? AND role IN
                         ('owner','super_admin','admin')""", (chat_id,)):
        uid = row["user_id"]
        if uid in current or uid == _me_id:
            continue
        perms.set_role(chat_id, uid, "member")
        audit.log(chat_id, "admin.revoked", target_id=uid, actor_kind="bot",
                  before=row["role"], after="member", source="sync",
                  severity="medium")
        log.info("הוסרה הרשאת ניהול של %s ב-%s (אינו מנהל בטלגרם)",
                 uid, chat_id)
        gone += 1
    return gone


async def _has_access(chat_id: int, user_id: int) -> bool:
    """האם האדם הזה רשאי **עכשיו** לנהל את הקבוצה הזאת.

    נבדק מול טלגרם ולא רק מול המסד, כי זו בדיוק השאלה שתשובה
    ישנה עליה היא פרצה: מנהל שהוסר אמור לאבד גישה באותו רגע, ולא
    כשמישהו במקרה יכתוב בקבוצה.

    התשובה ממוטמעת לחמש דקות (‎ADMIN_TTL‎), ולכן לחיצה על תפריט
    אינה קריאת רשת בכל פעם."""
    if chat_id == 0:
        return True
    await sync_admins(chat_id)
    return perms.rank_of(chat_id, user_id) >= RANK["helper"]


# ההרשאות שהבוט צריך בקבוצה כדי לאכוף משהו. בלעדיהן הוא יזהה הפרה
# ולא יוכל לעשות איתה כלום — ועדיף לומר את זה מראש מאשר להיכשל בשקט.
NEEDED_RIGHTS = (
    ("can_delete_messages", "right.delete"),
    ("can_restrict_members", "right.restrict"),
)
_me_id: Optional[int] = None
# שם המשתמש של הבוט, לקישור העומק מהקבוצה אל השיחה הפרטית. בלי זה
# צריך להסביר לאדם "לך לבוט בפרטי ותשלח /start", וזה בדיוק הטרחה
# שגורמת לאנשים לוותר.
_bot_username: str = ""
# ‎can_read_all_group_messages‎ מ-‎getMe‎. כשהוא כבוי ("מצב פרטיות"
# ב-BotFather) הבוט מקבל רק פקודות ותשובות אליו — אלא אם הוא מנהל.
# זה המקור הנפוץ ביותר ל"הבוט לא רואה חלק מההודעות", ולכן הוא מוצג
# ב-‎/diag‎ ולא נשאר ידע סמוי.
_can_read_all: bool = True


async def bot_rights(chat_id: int) -> tuple[bool, list[str]]:
    """‎(האם מנהל, מפתחות ההרשאות החסרות)‎.

    בקבוצת נושאים נדרשת הרשאה אחת נוספת: **ניהול נושאים**. בלעדיה
    טלגרם מחזירה ‎TOPIC_CLOSED‎ על כתיבה לנושא סגור — וזה בדיוק מה
    שקרה בשטח: הקבוצה ננעלה לשבת, הנושא היה סגור, וההודעה נדחתה.
    היא לא נדרשת בקבוצה רגילה, ולכן היא נבדקת רק כשיש נושאים."""
    need = list(NEEDED_RIGHTS)
    if await _is_forum(chat_id):
        need.append(("can_manage_topics", "right.topics"))
    if _me_id is None:
        return False, [k for _, k in need]
    try:
        m = await bot.get_chat_member(chat_id, _me_id)
    except TelegramAPIError as e:
        log.warning("בדיקת ההרשאות שלי ב-%s נכשלה: %s", chat_id, e)
        return False, [k for _, k in need]
    if m.status != ChatMemberStatus.ADMINISTRATOR:
        return False, [k for _, k in need]
    return True, [k for attr, k in need if not getattr(m, attr, False)]


async def bot_is_anonymous(chat_id: int) -> bool:
    """האם הבוט עצמו הוגדר כמנהל **אנונימי**.

    מנהל אנונימי שולח בשם הקבוצה ולא בשמו, וטלגרם מפסיקה למסור
    לבוט חלק מהמידע שהוא צריך. מבחוץ זה נראה כמו בוט מת: הוא
    בקבוצה, הוא מנהל, ושום דבר לא עובד. אף אחד לא מנחש את זה
    לבד, ולכן זה נבדק ונאמר במפורש."""
    if _me_id is None:
        return False
    try:
        m = await bot.get_chat_member(chat_id, _me_id)
    except TelegramAPIError:
        return False
    return bool(getattr(m, "is_anonymous", False))


async def group_status(chat_id: int, lg: str) -> str:
    """מה חסר כדי שהבוט יעבוד כאן. תשובה אחת שאומרת את כל האמת."""
    admins = await sync_admins(chat_id, force=True)
    is_admin, missing = await bot_rights(chat_id)
    if not is_admin:
        return i18n.t("status.not_admin", lg, n=len(admins))
    # אנונימיות קודמת לכל השאר: כל עוד היא דלוקה, תיקון הרשאות
    # לא יעזור, והמנהל ירדוף אחרי הבעיה הלא נכונה.
    if await bot_is_anonymous(chat_id):
        return i18n.t("status.anonymous", lg)
    if missing:
        return i18n.t("status.missing", lg,
                      list="\n".join("• " + i18n.t(k, lg) for k in missing))
    return i18n.t("status.ready", lg, n=len(admins))


# מצב הבוט בקבוצה, ממוטמע. ‎(מתי, האם הוא מנהל שם)‎.
_me_in_chat: dict[int, tuple[float, bool]] = {}


# כמה כישלונות סופיים ברצף עד שמורידים קבוצה.
#
# פעם אחת לא מספיקה. טלגרם מחזירה שגיאות "סופיות" גם ברגעים
# חולפים, והמחיר של טעות כאן אינו סימטרי: קבוצה שהורדנו בטעות
# מפסיקה להיסגר ולהיפתח בזמן, ואיש לא ישים לב עד הבוקר. קבוצה
# מתה שנשארה עוד דקה ברשימה אינה עולה דבר.
STRIKES_OUT = 3
_chat_strikes: dict[int, int] = {}


def _strike(chat_id: int, why: str) -> None:
    """סופר כישלון סופי, ומוריד את הקבוצה רק אחרי כמה ברצף."""
    n = _chat_strikes.get(chat_id, 0) + 1
    _chat_strikes[chat_id] = n
    if n < STRIKES_OUT:
        log.info("כישלון %d/%d בקבוצה %s: %s", n, STRIKES_OUT, chat_id, why)
        return
    forget_chat(chat_id, why)


def forget_chat(chat_id: int, why: str) -> None:
    """הקבוצה יורדת מהרשימה. לא נמחקת — מסומנת לא פעילה.

    מחיקה הייתה מוחקת גם את ההגדרות, ההדקים והיומן. קבוצה שהבוט
    הוחזר אליה צריכה לחזור עם כל מה שהיה בה, ולכן זה דגל ולא ‎DELETE‎."""
    db.run("UPDATE chats SET active=0 WHERE chat_id=?", (chat_id,))
    _me_in_chat.pop(chat_id, None)
    _admin_cache.pop(chat_id, None)
    log.info("קבוצה %s ירדה מהרשימה: %s", chat_id, why)


async def bot_is_admin(chat_id: int) -> bool:
    """האם הבוט **עצמו** עדיין מנהל שם.

    זו שאלה נפרדת מ"מי המנהלים": ‎getChatAdministrators‎ מצליחה גם
    כשהבוט הודח, ולכן קבוצה שבה הוא כבר לא מנהל נשארה ברשימה
    ונראתה תקינה. וכשהקבוצה נמחקה או שהבוט הוסר ממנה, השליפה
    נכשלת — והקוד נפל חזרה למטמון הישן, כלומר הקבוצה לא ירדה לעולם.
    כאן שגיאה סופית **מורידה** את הקבוצה במקום להתעלם ממנה."""
    if _me_id is None:
        return True
    hit = _me_in_chat.get(chat_id)
    if hit and time.time() - hit[0] < ADMIN_TTL:
        return hit[1]
    try:
        m = await bot.get_chat_member(chat_id, _me_id)
    except (TelegramForbiddenError, TelegramNotFound) as e:
        # הוסר, נחסם, או שהקבוצה כבר לא קיימת.
        #
        # ‎TelegramBadRequest‎ **אינה** כאן יותר. היא מכסה המון
        # מקרים חולפים לגמרי, וכל אחד מהם הוריד קבוצה מהרשימה —
        # ומשם היא נופלת גם מלולאת התזמון ומפסיקה להיסגר ולהיפתח.
        # קבוצה שנסגרת בשלוש בלילה לא מתאוששת מזה לבד, כי אף אחד
        # לא כותב בה כדי להחזיר אותה.
        _strike(chat_id, str(e)[:80])
        return False
    except TelegramAPIError as e:
        # תקלת רשת או הגבלת קצב: לא מסקנה על הקבוצה.
        log.warning("בדיקת מצב הבוט ב-%s נכשלה: %s", chat_id, e)
        return hit[1] if hit else True
    ok_now = m.status in (ChatMemberStatus.ADMINISTRATOR,
                          ChatMemberStatus.CREATOR)
    if m.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        forget_chat(chat_id, f"status={m.status}")
        return False
    _chat_strikes.pop(chat_id, None)
    _me_in_chat[chat_id] = (time.time(), ok_now)
    return ok_now


# ── מסך הבעלים ────────────────────────────────────────────────────────────
def is_owner(user_id: int) -> bool:
    """בעל הבוט, לפי משתנה הסביבה בלבד.

    ‎OWNER_ID‎ ריק פירושו שאין בעלים — ואז המסך פשוט לא קיים לאיש.
    זה הכיוון הבטוח: בוט שהותקן בלי הגדרה לא נותן לאף אחד לראות
    את כל הקבוצות."""
    return bool(OWNER_ID) and user_id == OWNER_ID


async def _group_link(chat_id: int, username: Optional[str]) -> str:
    """קישור לקבוצה. ציבורית — לפי השם; פרטית — הזמנה, אם מותר.

    ההזמנה נוצרת רק אם לבוט יש הרשאה, ולכן אין כאן דרך לייצר
    גישה לקבוצה שלא נתנה אותה. כישלון מחזיר ריק, והמסך אומר זאת."""
    if username:
        return f"https://t.me/{username}"
    try:
        link = await bot.create_chat_invite_link(
            chat_id, name="GroupOS owner", member_limit=1)
        return link.invite_link or ""
    except TelegramAPIError:
        return ""


def _owner_rows(page: int, per: int) -> tuple[list[dict], int]:
    rows = db.q("""SELECT chat_id, title, username FROM chats
                   WHERE active=1 AND chat_id < 0
                   ORDER BY title LIMIT ? OFFSET ?""", (per, page * per))
    tot = db.one("SELECT COUNT(*) c FROM chats WHERE active=1 AND chat_id<0")
    out = []
    for r in rows:
        n = db.one("SELECT COUNT(*) c FROM members WHERE chat_id=?",
                   (r["chat_id"],))
        out.append({"chat_id": r["chat_id"], "title": r["title"],
                    "username": r["username"],
                    "members": n["c"] if n else 0,
                    "admin": _me_in_chat.get(r["chat_id"], (0, False))[1]})
    return out, (tot["c"] if tot else 0)


def _owner_actions(chat_id: int) -> list[tuple[str, str, str]]:
    """מה נעשה בקבוצה לאחרונה — מי, מתי, ומה.

    זה מה שעונה על "לראות שלא עשו לו פקודות זדוניות": פעולות
    ניהול, מי ביצע אותן, ובאיזו דרך."""
    out = []
    for r in db.q("""SELECT ts, action, actor_id, after_val, source
                     FROM audit_log WHERE chat_id=?
                     ORDER BY id DESC LIMIT 12""", (chat_id,)):
        when = time.strftime("%d/%m %H:%M", time.localtime(r["ts"]))
        who = str(r["actor_id"] or "—")
        what = r["action"] + (f" · {r['after_val']}" if r["after_val"] else "")
        out.append((when, who, what[:60]))
    return out


async def _owner_broadcast(text: str, media_id: str = "",
                           media_kind: str = "") -> tuple[int, int]:
    """שולח לכל מי שאי פעם פתח שיחה עם הבוט. ‎(הגיע, נכשל)‎.

    למי בדיוק: משתמשים שאינם בוטים שראינו, ולכל אחד **בצ'אט
    הפרטי שלו**. מי שחסם את הבוט או מחק את השיחה פשוט נכשל ונספר,
    וזה גם המידע המעניין — כמה באמת מקבלים.

    לאט בכוונה. טלגרם מגבילה שידור, ובוט שמנסה לשלוח לאלף אנשים
    בבת אחת נחסם זמנית וכל השאר לא מקבלים כלום."""
    rows = db.q("SELECT user_id FROM users WHERE is_bot=0 ORDER BY user_id")
    got = bad = 0
    for i, r in enumerate(rows):
        uid = r["user_id"]
        try:
            if media_id:
                await send_content(uid, text, media_id, media_kind or "photo",
                                   "", to_user=None)
            else:
                ok_msg = await send(uid, text, is_group=False)
                if ok_msg is None:
                    bad += 1
                    continue
            got += 1
        except TelegramAPIError:
            bad += 1
        # עשרים בשנייה הוא הקצב שטלגרם מרשה לשידור. חריגה ממנו
        # אינה "מהר יותר" — היא חסימה זמנית שעוצרת את כל השאר.
        if i % 20 == 19:
            await asyncio.sleep(1.0)
    return got, bad


async def my_groups_live(user_id: int) -> list[tuple[int, str]]:
    """הקבוצות שהאדם מנהל **באמת**, אחרי אימות מול טלגרם.

    הרשימה במסד היא נקודת מוצא בלבד: היא מתעדכנת כשמישהו כותב
    בקבוצה, ובקבוצה שקטה היא יכולה להיות בת חודש. מי שהוסר מניהול
    ראה את הקבוצה ברשימה שלו והמשיך לנהל אותה.

    ושתי שאלות ולא אחת: גם האדם עדיין מנהל, וגם **הבוט** עדיין
    מנהל שם. קבוצה שנמחקה, קבוצה שהבוט הוסר ממנה וקבוצה שבה הוא
    כבר לא מנהל — כולן נראו ברשימה כאילו כלום לא קרה."""
    out = []
    for chat_id, title in my_groups(user_id):
        if not await bot_is_admin(chat_id):
            continue
        if await _has_access(chat_id, user_id):
            out.append((chat_id, title))
    return out


def my_groups(user_id: int) -> list[tuple[int, str]]:
    return [(r["chat_id"], r["title"] or str(r["chat_id"])) for r in db.q(
        """SELECT c.chat_id, c.title FROM chats c
           JOIN members m ON m.chat_id = c.chat_id
           WHERE m.user_id=? AND m.role IN ('owner','super_admin','admin')
             AND c.active=1 ORDER BY c.title""", (user_id,))]


# ── רישום ──────────────────────────────────────────────────────────────────
def register_chat(chat) -> None:
    """הקבוצה נכנסת למסד. נקרא גם מהודעה וגם מרגע ההוספה לקבוצה."""
    db.run("""INSERT INTO chats (chat_id,title,username,type,added_at)
              VALUES (?,?,?,?,?)
              ON CONFLICT (chat_id) DO UPDATE SET
                title=excluded.title, username=excluded.username, active=1""",
           (chat.id, chat.title or "", chat.username, chat.type, time.time()))


def typed(msg: Message) -> str:
    """הפקודה שהאדם באמת הקליד — בלי הסלאש ובלי ‎@שם_הבוט‎.

    פקודות רבות חולקות מטפל: ‎/unlock‎ עם ‎/lock‎, ‎/echo‎ עם ‎/say‎,
    ‎/approve‎ עם ‎/allow‎, ‎/spurge‎ ו-‎/purgefrom‎ עם ‎/purge‎. הודעת
    השימוש נכתבה פעם אחת עם שם קבוע, ולכן מי שהקליד ‎/unlock‎ קיבל
    "שימוש: /lock" — הופנה לפקודה שלא ביקש, ובמקרה של ‎/spurge‎ גם
    לתחביר שאינו עובד שם (‎/spurge 10‎ אינו עושה דבר; הוא דורש תשובה
    להודעה).

    ‎/lock@GroupOSbot‎ הוא מה שטלגרם שולחת בקבוצה שיש בה יותר מבוט
    אחד, ולכן החיתוך ב-‎@‎ אינו קישוט."""
    head = (msg.text or msg.caption or "").strip().split(maxsplit=1)
    return head[0].lstrip("/").split("@")[0] if head else ""


def touch(msg: Message) -> None:
    now = time.time()
    u = msg.from_user
    if u is None:
        return
    db.run("""INSERT INTO users (user_id,username,first_name,language,is_bot,
                                 first_seen,last_seen)
              VALUES (?,?,?,?,?,?,?)
              ON CONFLICT (user_id) DO UPDATE SET
                username=excluded.username, first_name=excluded.first_name,
                last_seen=excluded.last_seen""",
           (u.id, u.username, u.first_name or "", u.language_code,
            1 if u.is_bot else 0, now, now))
    if msg.chat.type in GROUP_TYPES:
        register_chat(msg.chat)
        db.run("""INSERT INTO members (chat_id,user_id,msg_count,last_msg)
                  VALUES (?,?,1,?)
                  ON CONFLICT (chat_id,user_id) DO UPDATE SET
                    msg_count=members.msg_count+1, last_msg=excluded.last_msg""",
               (msg.chat.id, u.id, now))


# מנהל אנונימי: טלגרם שולחת את ההודעה **בשם הקבוצה**, ולכן
# ‎from_user‎ הוא ‎GroupAnonymousBot‎ ולא האדם. בלי טיפול מיוחד
# ‎role_of‎ מחזיר "member" — וכל פקודת ניהול נענית ב"אין לך הרשאה",
# למנהל שהוא לפעמים בעל הקבוצה עצמו. זה נראה כמו "בקושי הפקודות
# עובדות", והסיבה היא סימון אחד בהגדרות הקבוצה.
#
# ‎sender_chat.id == chat.id‎ הוא ההוכחה: רק מנהל אנונימי **של הקבוצה
# הזאת** יכול לשלוח כך. ערוץ מקושר שמפרסם בקבוצה שולח עם מזהה של
# הערוץ, שאינו שווה למזהה הקבוצה, ולכן אינו נכנס לכאן.
#
# מה שאי אפשר לדעת הוא **איזה** מנהל זה, ולכן הדירוג הוא ‎admin‎ ולא
# ‎owner‎: פעולות שמיועדות לבעלים בלבד — ייבוא, פדרציה, הפצה — עדיין
# ידרשו מנהל מזוהה.
ANON_BOT_ID = 1087968824


def _anon_admin(msg: Message) -> bool:
    sc = getattr(msg, "sender_chat", None)
    if not (sc and msg.chat and sc.id == msg.chat.id):
        return False
    uid = msg.from_user.id if msg.from_user else ANON_BOT_ID
    if perms.rank_of(msg.chat.id, uid) < RANK["admin"]:
        perms.set_role(msg.chat.id, uid, "admin")
        log.info("מנהל אנונימי ב-%s (%s) — דירוג admin", msg.chat.id, uid)
    return True


def needs(permission: str, *, owner_pm: bool = False):
    """דורש הרשאה בקבוצה.

    ‎owner_pm‎ פותח את הפקודה גם בפרטי, לבעל הבוט בלבד. יש פקודות
    שהשאלה שלהן אינה על קבוצה אחת אלא על כולן — "איזו קבוצה לא
    נסגרה הלילה" — ואת זו שואלים מהפרטי, לא מתוך עשרים קבוצות
    אחת אחת. לכל השאר אין בפרטי שום משמעות."""
    def deco(fn: Callable):
        @wraps(fn)
        async def inner(msg: Message, *a, **kw):
            if msg.from_user is None:
                return
            _anon_admin(msg)
            if msg.chat.type == ChatType.PRIVATE:
                if owner_pm and is_owner(msg.from_user.id):
                    return await fn(msg, *a, **kw)
                await reply(msg, T(msg, "err.group_only"))
                return
            admins = await sync_admins(msg.chat.id)
            # פקודה מכובה בקבוצה — למעט למנהלים. פקודה שמנהל אינו
            # יכול להריץ אינה "מכובה", היא שבורה.
            name = (msg.text or "")[1:].split()[0].split("@")[0].lower() \
                if (msg.text or "").startswith("/") else ""
            if name and disabling.is_disabled(db, msg.chat.id, name) \
                    and perms.rank_of(msg.chat.id,
                                      msg.from_user.id) < RANK["moderator"]:
                if disabling.delete_mode(db, msg.chat.id):
                    with contextlib.suppress(TelegramAPIError):
                        await bot.delete_message(msg.chat.id, msg.message_id)
                return
            d = perms.check(msg.chat.id, msg.from_user.id, permission,
                            _target_of(msg))
            if not d:
                # אבחון ולא רק סירוב. "נדרש admin ומעלה" אינו מסביר
                # למנהל אמיתי **למה** הבוט לא מזהה אותו, וזה בדיוק
                # המצב שנראה כמו "בקושי הפקודות עובדות": אם שליפת
                # המנהלים נכשלה, לבוט חסרות הרשאות ניהול בקבוצה.
                hint = "" if admins else "\n\n" + T(msg, "err.no_admins")
                await reply(msg, T(msg, "err.no_permission",
                                   reason=d.reason) + hint)
                audit.log(msg.chat.id, "permission.denied",
                          actor_id=msg.from_user.id, reason=d.reason,
                          after=permission, severity="low")
                return
            return await fn(msg, *a, **kw)
        return inner
    return deco


def _target_of(msg: Message) -> Optional[int]:
    """היעד: תשובה להודעה, ‎@שם‎ או מזהה מספרי בארגומנטים.

    Rose מאפשרת את שלושתם, ובצדק: להשיב להודעה של מי שכבר עזב אי אפשר,
    ומזהה מספרי הוא לעיתים הדרך היחידה לטפל בחשבון שנמחק."""
    if msg.reply_to_message and msg.reply_to_message.from_user:
        return msg.reply_to_message.from_user.id
    # ‎text_mention‎ נושא את המזהה גם כשאין למשתמש username
    for e in (msg.entities or []):
        if e.type == "text_mention" and e.user:
            return e.user.id
    for tok in (msg.text or "").split()[1:]:
        if tok.isdigit() or (tok.startswith("-") and tok[1:].isdigit()):
            return int(tok)
        if tok.startswith("@") and len(tok) > 1:
            r = db.one("SELECT user_id FROM users WHERE lower(username)=?",
                       (tok[1:].lower(),))
            if r:
                return r["user_id"]
    return None


def _named(msg: Message, uid: int) -> str:
    r = db.one("SELECT first_name,username FROM users WHERE user_id=?", (uid,))
    if r and r["username"]:
        return "@" + r["username"]
    return tpl.esc((r["first_name"] if r else "") or uid)


def _describe(msg: Message) -> dict:
    """ההודעה כמילון, לשכבת הנעילות — שאינה מכירה טלגרם."""
    kind = None
    for attr, name in (("photo", "photo"), ("video", "video"),
                       ("animation", "gif"), ("sticker", "sticker"),
                       ("audio", "audio"), ("voice", "voice"),
                       ("video_note", "video_note"), ("document", "document"),
                       ("poll", "poll"), ("game", "game"),
                       ("contact", "contact"), ("location", "location")):
        if getattr(msg, attr, None):
            kind = name
            break
    st = msg.sticker
    return {
        "text": msg.text or "",
        "caption": msg.caption or "",
        "media_kind": kind,
        "is_forward": bool(msg.forward_origin),
        "via_bot": bool(msg.via_bot),
        "has_buttons": bool(msg.reply_markup),
        "is_premium_sticker": bool(st and getattr(st, "premium_animation", None)),
        "media_group_id": msg.media_group_id,
        "sender_chat": msg.sender_chat.id if msg.sender_chat else None,
    }


# ── אכיפה ──────────────────────────────────────────────────────────────────
MUTED = ChatPermissions(can_send_messages=False, can_send_audios=False,
                        can_send_documents=False, can_send_photos=False,
                        can_send_videos=False, can_send_video_notes=False,
                        can_send_voice_notes=False, can_send_polls=False,
                        can_send_other_messages=False)
UNMUTED = ChatPermissions(can_send_messages=True, can_send_audios=True,
                          can_send_documents=True, can_send_photos=True,
                          can_send_videos=True, can_send_video_notes=True,
                          can_send_voice_notes=True, can_send_polls=True,
                          can_send_other_messages=True,
                          can_add_web_page_previews=True)

# ביטול השבתה הוא **לא** ‎UNMUTED‎. ‎UNMUTED‎ נועד להחזרת משתמש יחיד, ואין
# בו ‎can_invite_users‎, ‎can_pin_messages‎ ו-‎can_change_info‎ — שלוש
# הרשאות שקיימות בקבוצה רגילה. שימוש בו כדי "לפתוח" קבוצה השאיר אותה
# משותקת למחצה: כולם יכלו לכתוב, אף אחד לא יכול היה להזמין או לנעוץ.
# זה מה שנראה כמו "השבית את הקבוצה בלי אפשרות להחזיר".
OPEN_CHAT = ChatPermissions(can_send_messages=True, can_send_audios=True,
                            can_send_documents=True, can_send_photos=True,
                            can_send_videos=True, can_send_video_notes=True,
                            can_send_voice_notes=True, can_send_polls=True,
                            can_send_other_messages=True,
                            can_add_web_page_previews=True,
                            can_invite_users=True, can_pin_messages=True,
                            can_change_info=False)


async def apply_action(chat_id: int, user_id: int, kind: str,
                       duration: Optional[int], reason: str,
                       by: Optional[int], source: str = "policy") -> bool:
    """מבצע מול טלגרם ורושם. מחזיר האם הצליח."""
    try:
        if kind == "mute":
            until = int(time.time() + duration) if duration else None
            await bot.restrict_chat_member(chat_id, user_id, MUTED,
                                           until_date=until)
        elif kind == "ban":
            until = int(time.time() + duration) if duration else None
            await bot.ban_chat_member(chat_id, user_id, until_date=until)
        elif kind == "kick":
            await bot.ban_chat_member(chat_id, user_id)
            await bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
        else:
            return False
    except TelegramAPIError as e:
        log.warning("%s נכשל על %s ב-%s: %s", kind, user_id, chat_id, e)
        audit.log(chat_id, f"{kind}.failed", target_id=user_id, reason=str(e),
                  actor_id=by, severity="medium", source=source)
        return False
    if kind != "kick":
        mod.record(chat_id, user_id, kind, by, reason, duration, source)
    else:
        audit.log(chat_id, "user.kick", actor_id=by, target_id=user_id,
                  reason=reason, source=source, severity="medium")
    return True


# בוטים של טלגרם עצמה, שאינם "בוט אחר בקבוצה":
#   ‎GroupAnonymousBot‎  — מנהל שכותב אנונימית
#   ‎Channel_Bot‎         — הודעה שנשלחת בשם ערוץ
# ההתראה נשלחה עליהם, וזו הייתה אזהרה על התנגשות פקודות עם מנגנון
# פנימי של טלגרם. מנהל אנונימי אינו מתחרה.
TG_SYSTEM_BOTS = {ANON_BOT_ID, 136817688}


async def _warn_other_bot(msg: Message) -> None:
    """פעם אחת לכל קבוצה, ורק למנהלים, ורק בפרטי."""
    if _me_id is None or msg.from_user.id == _me_id:
        return
    if msg.from_user.id in TG_SYSTEM_BOTS:
        return
    if db.get(msg.chat.id, "otherbot_told", "0") == "1":
        return
    if db.get(msg.chat.id, "onlyme", "0") == "1":
        return          # כבר פתרו את זה — אין על מה להתריע
    db.set(msg.chat.id, "otherbot_told", "1")
    name = msg.from_user.username or msg.from_user.first_name or "bot"
    # **שם הקבוצה בהתראה.** בלעדיו המנהל מקבל בפרטי הודעה על
    # "הקבוצה" בלי לדעת איזו מהן, ואין לו דרך לברר.
    await _notify_admins(msg.chat.id,
                         i18n.t("otherbot.found", db.get(msg.chat.id, "lang",
                                                         i18n.DEFAULT),
                                name=tpl.esc("@" + name if
                                             msg.from_user.username else name),
                                chat=tpl.esc(msg.chat.title or
                                             str(msg.chat.id))))


# הודעות שירות (הצטרפות, עזיבה) הן הודעות בלי טקסט, ולכן ‎~F.text‎
# תופס גם אותן — והמטפל הזה רשום ראשון. בלי ההחרגה המפורשת, ברכת
# הכניסה לעולם לא הייתה נורית: ההודעה נבלעה כאן.
@dp.message(F.chat.type.in_(GROUP_TYPES), ~F.text.startswith("/"),
            ~F.new_chat_members, ~F.left_chat_member)
async def on_group_message(msg: Message):
    """הנתיב החם. כל הודעה בכל קבוצה עוברת כאן, ולכן הסדר הוא לפי מחיר.

    קודם בדיקות בזיכרון (נעילות, הצפה), אחר כך שאילתות (חסימות,
    פילטרים). הודעה של מנהל יוצאת מוקדם ככל האפשר."""
    touch(msg)
    if msg.from_user is None:
        return
    # בוט אחר דיבר כאן. מספרים למנהלים פעם אחת שיש התנגשות אפשרית
    # ואיך עוצרים אותה — אחרת הם מגלים את זה רק כשהבוט השני "מפסיק
    # לעבוד", ואין שום דרך לקשר את זה אלינו.
    if msg.from_user.is_bot:
        # מתריעים וממשיכים. בוט **הוא** גם וקטור ספאם, והודעה שלו
        # חייבת לעבור את אותן בדיקות כמו כל אחת אחרת.
        await _warn_other_bot(msg)
    await sync_admins(msg.chat.id)
    _anon_admin(msg)
    # מצב איסוף: המנהל בונה עכשיו תשובה להדק, וכל מה שהוא שולח
    # מצטרף אליה במקום לעבור בדיקות.
    if _bulk and await _bulk_take(msg):
        return

    text_early = (msg.text or msg.caption or "")
    # מנהלים ומנחים פטורים מהכול — כלל שכל בוט ניהול מקיים.
    #
    # **חוץ מתוכן אסור, במצב אגרסיבי.** זה גם מה שהסתיר את הבאג
    # המקורי: המודעה שנבדקה בקבוצה נשלחה על ידי הבעלים עצמו, ולכן
    # שום מנגנון לא נגע בה ונראה היה שהזיהוי לא עובד. חשבון מנהל
    # שנפרץ שולח בדיוק את אותו ספאם, ומנהל אינו נחסם — ההודעה
    # נמחקת והבעלים מקבל התראה בפרטי.
    if perms.rank_of(msg.chat.id, msg.from_user.id) >= RANK["moderator"]:
        if db.get(msg.chat.id, "strict", "1") == "1" \
                and db.get(msg.chat.id, "spamguard", "1") == "1":
            if await _spam_check(msg, text_early, lang_of(msg), staff=True):
                return
        # **אבל תגובות כן.** פטור מאכיפה אינו פטור משיחה: מנהל
        # שכתב "פיפא" בקבוצה שלו ולא קיבל כלום חשב שההדק לא עובד,
        # והוא הדבר הראשון שכל מנהל בודק אחרי שהוא מגדיר אותו.
        await _content_reply(msg, text_early, staff=True)
        return

    text = (msg.text or msg.caption or "")
    lg = lang_of(msg)

    # XP לפני הבדיקות: גם הודעה שתימחק היא נוכחות. מי שנענש מאבד
    # אמון בהמשך, וזה המדד שקובע — לא ספירת ההודעות.
    if db.get(msg.chat.id, "xp", "1") == "1":
        up = rep.on_message(msg.chat.id, msg.from_user.id)
        if up and db.get(msg.chat.id, "levelup", "0") == "1":
            # **בלי ניקוי.** הניקוי האוטומטי נבנה לתשובות על פקודות
            # ניהול, שהן רעש. עליית רמה היא ההפך: איש לא הקליד כלום,
            # היא מופנית לחבר עצמו, והיא כל מה שהמתג הזה עושה. מי
            # שהדליק אותו וראה את ההודעה נעלמת אחרי חצי דקה הסיק
            # שהמתג לא עובד — וההודעה דווקא נשלחה.
            await send(msg.chat.id,
                       i18n.t("rep.levelup", lg,
                              mention=tpl.mention(msg.from_user.id,
                                                  _name(msg)),
                              level=up.level),
                       thread_id=_thread_of(msg))

    # החרגת משתמש קודמת לכל בדיקה. מי שהוחרג במפורש לא נבדק, אחרת
    # ההחרגה אינה החרגה אלא הצעה.
    if allow.has_user(msg.chat.id, msg.from_user.id):
        return

    # 0. תוכן חריג. ראשון, ולפני הנעילות, משתי סיבות: הוא בזיכרון
    #    בלבד (נרמול והשוואה — בלי מסד ובלי רשת), והוא היחיד שיכול
    #    להכריע מהודעה אחת. בדיקה שמגיעה אחרי הנעילות הייתה מוחקת
    #    מודעה אסורה כ"תמונה נעולה" ומשאירה את המפרסם בקבוצה.
    if db.get(msg.chat.id, "spamguard", "1") == "1":
        if await _spam_check(msg, text, lg):
            return

    # 1. נעילות
    hit = locks.check(msg.chat.id, _describe(msg))
    if hit and hit.action == "delete" \
            and db.get(msg.chat.id, "lockwarns", "0") == "1":
        hit = type(hit)(hit.lock, "warn", hit.duration)
    # דומיין מותר מבטל נעילת קישורים — וזה מה שהופך נעילת קישורים
    # לשמישה. ההחרגה חלה רק כש**כל** הדומיינים בהודעה מותרים.
    if hit and hit.lock in ("url", "invite") and text:
        if allow.domains_ok(msg.chat.id, _bl_domains(text)):
            hit = None
    if hit:
        await _enforce(msg, hit.action, hit.duration,
                       i18n.t(hit.key, lg), "lock.triggered")
        return

    # 2. רשימת חסומים. ‎evaded‎ מסמן ניסיון לעקוף ולא הודעה מקרית —
    # ההבדל חשוב ביומן, כי הוא מבחין בין טעות לבין כוונה.
    m = blocks.check(msg.chat.id, text) if text else None
    if m:
        await _enforce(msg, m.action, None, m.pattern,
                       "blocklist.evaded" if m.evaded else "blocklist.hit",
                       severity="medium" if m.evaded else "low")
        return

    # 3. הצפה
    fl = _flood_check(msg, text)
    if fl:
        # **אזהרה ולא השתקה**, כברירת מחדל.
        #
        # השתקה לשעה היא הפעולה החמורה ביותר שאפשר להפעיל על חבר
        # קבוצה, והיא הייתה התשובה **הראשונה** לרצף הודעות. בקבוצת
        # תוכן זה נפל בדיוק על מי שהכי תורם: מישהי העלתה פרקים של
        # סדרה והושתקה ארבע פעמים באותה דקה.
        #
        # הצפה שחוזרת אחרי אזהרה עדיין מגיעה להשתקה — דרך הכללים,
        # שמצטברים. מה שהשתנה הוא שהמכה הראשונה אינה הכבדה ביותר.
        act = db.get(msg.chat.id, "flood_action", "warn")
        dur = _int(db.get(msg.chat.id, "flood_time", "3600"), 3600)
        await _enforce(msg, act, dur, fl.kind, "flood." + fl.kind,
                       severity="medium", notice=f"flood.{fl.kind}")
        return

    # 4. ניתוח תוכן. אחרון מבין הבדיקות, כי הוא היחיד שעולה כסף
    #    ולוקח זמן — ומיותר כשמנגנון זול כבר הכריע.
    if db.get(msg.chat.id, "ai", "1") == "1" and ai.pools:
        sigs = collect_signals(msg, text)
        if aimod.worth_asking(text, existing=sigs):
            v = await brain.analyze(text, lang=lg,
                                    context=_ai_context(msg.chat.id))
            sig = v.signal() if _ai_may_act(msg.chat.id, v, text) else None
            if sig:
                sigs.append(sig)
                d = policy.decide(sigs, policy.rules_for(db, msg.chat.id))
                if d:
                    await _enforce(msg, d.action, d.duration, d.explain(),
                                   "ai.action", severity="medium",
                                   notice="ai.verdict")
                    return

    # 4ב. תמונות. היקר מכולם — הורדה ואז שליחה — ולכן אחרון מבין
    #     בדיקות התוכן, ומאחורי מתג נפרד: כאן יוצאת החוצה תמונה של
    #     מישהו, ולא רק טקסט.
    if db.get(msg.chat.id, "aivision", "1") == "1" and brain.can_see:
        if await _check_image(msg, lg):
            return

    # 4ג. הקלטות. אותו מסלול בדיוק, מתג נפרד: מה שיוצא החוצה כאן הוא
    #     הקול של אדם, וזה הדבר הרגיש ביותר שהבוט שולח לספק חיצוני.
    if db.get(msg.chat.id, "aivoice", "0") == "1" and brain.can_hear:
        if await _check_voice(msg, lg):
            return

    # 5. אוטומציות של הקבוצה. אחרי הבדיקות, כי הן צורכות את ‎risk‎
    #    שנגזר מהן.
    if await run_automation(msg, "message",
                            _facts(msg, text, policy.risk_of(
                                collect_signals(msg, text)))):
        return

    # 6. הערות והדקים — אחרונים, כי הם היחידים שגם *משיבים*.
    await _content_reply(msg, text)


def _image_of(msg: Message) -> tuple[str, str, str, str, int]:
    """‎(סוג, file_id, file_unique_id, mime, גודל)‎ — או סוג ריק."""
    if msg.photo:
        s = vision.pick_size(msg.photo)
        if s is not None:
            return ("photo", s.file_id, s.file_unique_id, "image/jpeg",
                    s.file_size or 0)
    d = msg.document
    if d is not None:
        return ("document", d.file_id, d.file_unique_id,
                (d.mime_type or "").lower(), d.file_size or 0)
    return ("", "", "", "", 0)


async def _fetch_file(file_id: str) -> bytes:
    """הורדה מטלגרם. כישלון מחזיר ריק — לא מפיל את הטיפול בהודעה."""
    buf = io.BytesIO()
    try:
        await bot.download(file_id, destination=buf)
    except (TelegramAPIError, OSError, ValueError) as e:
        log.warning("הורדת קובץ נכשלה: %s", e)
        return b""
    return buf.getvalue()


async def _dm_document(user_id: int, doc, caption: str) -> bool:
    """שולח קובץ בפרטי, ואומר אם זה הצליח.

    מי שלא פתח שיחה עם הבוט אינו יכול לקבל ממנו קובץ. בלי להחזיר
    את זה כלפי מעלה, הקבוצה קיבלה "שלחתי לך בפרטי" ואיש לא קיבל
    כלום — וזה בדיוק המקרה שבו אדם מחכה לגיבוי שלא הגיע."""
    try:
        await bot.send_document(user_id, doc, caption=caption)
    except TelegramAPIError as e:
        log.info("שליחת קובץ בפרטי נכשלה ל-%s: %s", user_id, e)
        return False
    return True


async def _check_image(msg: Message, lg: str) -> bool:
    """בודק תמונה בהודעה. ‎True‎ = טופלה ואין להמשיך בנתיב.

    סדר הפעולות הוא העיקר: קודם **מסתכלים במטמון**, ורק אחר כך מורידים.
    אותה תמונה שמופצת למאה קבוצות היא ‎file_unique_id‎ אחד, ובדיקה
    שמורידה קודם הייתה משלמת מאה פעמים על תשובה שכבר יש."""
    kind, fid, uid, mime, size = _image_of(msg)
    sigs = collect_signals(msg, msg.caption or "")
    if not vision.worth_looking(kind, mime=mime, size=size, existing=sigs):
        return False
    caption = msg.caption or ""
    v = brain.seen_image(uid, caption)
    if v is None:
        data = await _fetch_file(fid)
        if not data or len(data) > vision.MAX_BYTES:
            return False
        v = await brain.analyze_image(data, mime=vision.mime_of(kind, mime),
                                      caption=caption, lang=lg,
                                      unique_id=uid,
                                      context=_ai_context(msg.chat.id),
                                      probed=bool(uid))
    sig = v.signal() if _ai_may_act(msg.chat.id, v, caption,
                                    media=True) else None
    if sig is None:
        return False
    # ‎decide‎ מחזיר החלטה **תמיד**, ו-‎action="none"‎ היא "אין מה לעשות".
    # ‎if d is None‎ היה נראה נכון ומוחק כל תמונה שקיבלה אות חלש.
    d = policy.decide(sigs + [sig], policy.rules_for(db, msg.chat.id))
    if not d:
        return False
    await _enforce(msg, d.action, d.duration, d.explain(), "vision.action",
                   severity="medium", notice="ai.verdict")
    return True


def _voice_of(msg: Message) -> tuple[str, str, str, str, int, int]:
    """‎(סוג, file_id, file_unique_id, mime, גודל, שניות)‎ — או סוג ריק.

    המשך והנפח כתובים בהודעה עצמה, ולכן שתי התקרות נבדקות לפני
    שמורידים ולא אחרי."""
    for attr in ("voice", "audio"):
        m = getattr(msg, attr, None)
        if m is not None:
            return (attr, m.file_id, m.file_unique_id,
                    (getattr(m, "mime_type", "") or "").lower(),
                    m.file_size or 0, voice.seconds_of(m))
    return ("", "", "", "", 0, 0)


async def _check_voice(msg: Message, lg: str) -> bool:
    """בודק הודעה קולית. ‎True‎ = טופלה ואין להמשיך בנתיב."""
    kind, fid, uid, mime, size, secs = _voice_of(msg)
    sigs = collect_signals(msg, msg.caption or "")
    if not voice.worth_listening(kind, seconds=secs, mime=mime, size=size,
                                 existing=sigs):
        return False
    caption = msg.caption or ""
    v = brain.seen_voice(uid, caption)
    if v is None:
        data = await _fetch_file(fid)
        if not data or len(data) > voice.MAX_BYTES:
            return False
        v = await brain.analyze_voice(data, mime=voice.mime_of(kind, mime),
                                     caption=caption, lang=lg, seconds=secs,
                                     unique_id=uid, probed=bool(uid))
    sig = v.signal()
    if sig is None:
        return False
    d = policy.decide(sigs + [sig], policy.rules_for(db, msg.chat.id))
    if not d:
        return False
    await _enforce(msg, d.action, d.duration, d.explain(), "voice.action",
                   severity="medium", notice="ai.verdict")
    return True


def _bl_domains(text: str) -> set[str]:
    import blocklist as _b
    return _b.domains(text)


def _int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _float(v, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _ai_context(chat_id: int) -> str:
    """מה הקבוצה הזאת **היא**, במילים של המנהל.

    "קבוצת סרטים וסדרות", "קבוצת רכב", "קבוצת הורים לכיתה ב". זה
    נשלח למודל, והוא ההבדל בין פוסטר של "קזינו" שנמחק כפרסומת
    להימורים לבין פוסטר של סרט בקבוצה שכל כולה סרטים."""
    return (db.get(chat_id, "ai_context", "") or "").strip()[:200]


# קטגוריות שבקבוצת תוכן הן מקור הטעות: בקשה לפרק, שם של סדרה או
# שאלה "איפה אפשר לראות" נראות למודל כמו קידום. הונאה, נשק, איומים
# והטרדה אינן כאן — הן חמורות באותה מידה בכל קבוצה.
AI_SOFT = ("spam", "advertising", "adult", "gambling")


def _ai_may_act(chat_id: int, v, text: str, *, media: bool = False) -> bool:
    """בלם מקומי מול הפסק של המודל, לפני שהוא הופך לאות.

    פורנוגרפיה והימורים הם הקטגוריות שבהן קבוצת תוכן נשרפת: שם של
    סרט, מספר עונה או שאלה איפה יש כתוביות נראים למודל — ולפעמים גם
    לאדם — כמו פרסומת. לכן כשההודעה **מדברת על** יצירה ואין בה קישור,
    תיוג או קריאה לפעולה, הפסק נדחה אלא אם המודל בטוח כמעט לחלוטין.

    זה לא מרכך פסק על הונאה, נשק או תוכן של קטינים — רק על שתי
    הקטגוריות שבהן "מילה" ו"מודעה" נראות אותו דבר.

    **‎media=True‎ מבטל את הבלם לגמרי**, וזו הנקודה שבה הוא נשבר
    בשטח: הבלם נבנה סביב הרעיון ש"שם של יצירה נשמע כמו מודעה", וזה
    נכון על **טקסט**. פסק על תמונה אינו על שם — הוא על מה שרואים
    בתמונה. מודעת פורנו עם הכיתוב "סרט מלא" קיבלה חסינות מלאה רק
    מפני שבכיתוב הייתה המילה "סרט", והתמונה עצמה כלל לא נשקלה.
    שם של סדרה לעולם אינו תמונה של פורנו."""
    if media:
        return True
    if getattr(v, "category", "") not in AI_SOFT:
        return True
    if db.get(chat_id, "ai_titles_ok", "1") != "1":
        return True
    # ── על טקסט, רק מודעה ──────────────────────────────────────────
    #
    # בקטגוריות האלה — ספאם, פרסומת, תוכן מיני, הימורים — הפסק של
    # המודל על **טקסט** הוא דעה על מילים. בקבוצת תוכן זה הפיל אנשים
    # שתיארו סרט, שאלו שאלה או ביקשו פרק.
    #
    # מה שהופך מילים למודעה הוא מה שמסביבן: קישור, קריאה לפעולה,
    # שער גיל. בלי אלה אין פעולה, אלא אם המודל כמעט ודאי. תמונה
    # היא עניין אחר לגמרי, והיא יצאה מכאן למעלה.
    if not spamguard.solicits(text) \
            and not spamguard.ADULT_GATE.search(text or ""):
        return getattr(v, "confidence", 0.0) >= 0.9
    if not spamguard.talks_not_sells(text):
        return True
    if getattr(v, "confidence", 0.0) >= 0.9:
        return True
    log.info("AI %s בקבוצה %s נדחה: שיחה על תוכן ולא מודעה (%r)",
             v.category, chat_id, (text or "")[:60])
    return False


def _button_text(msg: Message) -> str:
    """הטקסט שבכפתורים של ההודעה, והקישורים שמאחוריהם.

    זה היה החור שדרכו עברה מודעת הפורנו שהגיעה מהשטח: בגוף ההודעה
    היה משפט תמים, וכל התוכן ישב בעשרים כפתורים — "Great videos for
    18+", "Try watching" — שאף מנגנון לא קרא. כפתור הוא טקסט לכל
    דבר, והוא גם זה שמוביל ללחיצה."""
    markup = getattr(msg, "reply_markup", None)
    rows = getattr(markup, "inline_keyboard", None) if markup else None
    if not rows:
        return ""
    bits = []
    for row in rows:
        for btn in row:
            bits.append(getattr(btn, "text", "") or "")
            bits.append(getattr(btn, "url", "") or "")
    return " ".join(b for b in bits if b)[:1000]


def _media_uid(msg: Message) -> str:
    """‎file_unique_id‎ של המדיה בהודעה, או ריק.

    זה המזהה שטלגרם נותן לאותו קובץ בכל קבוצה ולכל שולח, ולכן הוא
    מה שמאפשר לזהות שאותה תמונה בדיוק מופצת שוב ושוב — גם כשהכיתוב
    מתחלף בכל פעם."""
    ph = msg.photo
    if ph:
        s = vision.pick_size(ph)
        return s.file_unique_id if s is not None else ""
    for attr in ("video", "animation", "sticker", "document", "audio",
                 "voice", "video_note"):
        v = getattr(msg, attr, None)
        if v is not None:
            return getattr(v, "file_unique_id", "") or ""
    return ""


async def _notify_admins(chat_id: int, text: str) -> int:
    """הודעה לכל מנהל **בפרטי**. מחזיר לכמה הגיעה.

    זה המקום שבו "ניהול בפרטי" הוא לא נוחות אלא נכונות: דיווח על
    תוכן אסור בקבוצה לא אמור להישלח לקבוצה עצמה, שבה הוא הופך
    להודעה נוספת שכולם רואים ושמפנה תשומת לב למה שנמחק."""
    got = 0
    for uid in (await sync_admins(chat_id)):
        if uid == _me_id:
            continue
        if await send(uid, text, is_group=False) is not None:
            got += 1
    return got


async def _ban_sender_chat(msg: Message) -> bool:
    """ספאם שנשלח **בשם ערוץ** ולא בשם אדם.

    ‎ban_chat_member‎ על ‎from_user‎ כאן חוסם את הבוט האנונימי של
    טלגרם ולא את מי ששלח. הערוץ נחסם בקריאה אחרת לגמרי, ובלעדיה
    אותו ערוץ ממשיך לשלוח אחרי כל מחיקה."""
    sc = msg.sender_chat
    if sc is None or sc.id == msg.chat.id:
        return False
    try:
        await bot.ban_chat_sender_chat(msg.chat.id, sc.id)
    except TelegramAPIError as e:
        log.warning("חסימת ערוץ %s ב-%s נכשלה: %s", sc.id, msg.chat.id, e)
        return False
    audit.log(msg.chat.id, "channel.ban", target_id=sc.id, actor_kind="bot",
              reason="spam", source="policy", severity="high")
    return True


async def _ban_spammer(msg: Message, why: str, lg: str, *,
                       staff: bool = False) -> None:
    """המסלול הנפרד: מחיקה, חסימה, יומן, ודיווח למנהלים בפרטי.

    לא עובר דרך ‎policy‎ ולא מחכה לצבירת אותות. פרסום תוכן מיני של
    קטינים אינו "סיכון 0.98" שצריך להצטבר עם משהו — הוא הודעה אחת
    שדי בה."""
    # המחיקה אינה מותנית בכלום — תוכן אסור יורד גם מחשבון מנהל
    # שנפרץ. **החסימה כן**: לחסום מנהל אמיתי בגלל זיהוי שגוי הוא
    # נזק שאי אפשר לתקן מהבוט. ‎staff‎ מגיע מדרגה במסד, ולכן הוא
    # נבדק כאן שוב מול טלגרם — אותה רשת ביטחון כמו בכל ענישה.
    if not staff and msg.from_user is not None \
            and await _is_staff_now(msg.chat.id, msg.from_user.id):
        staff = True
    _keep_proof(msg, "ban" if not staff else "delete", why, 1.0)
    with contextlib.suppress(TelegramAPIError):
        await bot.delete_message(msg.chat.id, msg.message_id)
    audit.log(msg.chat.id, "spam.illegal", target_id=msg.from_user.id,
              actor_kind="bot", reason=why,
              after="delete" if staff else "ban", source="policy",
              severity="critical")
    if not await _ban_sender_chat(msg) and not staff:
        await apply_action(msg.chat.id, msg.from_user.id, "ban", None, why,
                           None)
    if not staff:
        rep.penalize(msg.chat.id, msg.from_user.id, 5.0)
    repeats.forget(spamguard.fingerprint(
        text=(msg.text or msg.caption or ""), media_id=_media_uid(msg)))
    await _notify_admins(
        msg.chat.id,
        i18n.t("spam.report", lg, chat=tpl.esc(msg.chat.title or ""),
               who=tpl.esc(_name(msg)), why=tpl.esc(why)))
    if db.get(msg.chat.id, "silent", "1") != "1":
        await send(msg.chat.id, i18n.t("spam.illegal", lg),
                   clean_after=clean_delay(msg.chat.id) or None,
                   thread_id=_thread_of(msg))


async def _spam_check(msg: Message, text: str, lg: str, *,
                      staff: bool = False) -> bool:
    """תוכן חריג: מודעה אסורה, או אותו תוכן שוב ושוב. ‎True‎ = טופל.

    שני הפערים שהתגלו בשטח מטופלים כאן יחד: הכיתוב של תמונה נבדק
    כמו טקסט, והחזרתיות נמדדת על **התוכן** (כולל המדיה) ולא על
    המחרוזת. בלי השני, אותה תמונה עם כיתוב מתחלף הייתה נראית למערכת
    כעשר הודעות שונות."""
    # הכפתורים הם חלק מההודעה: שם הכפתור והקישור שמאחוריו נבדקים
    # כמו טקסט, ולא נשארים אזור מת.
    btns = _button_text(msg)
    verdict = spamguard.classify((text + " " + btns).strip() if btns else text)
    # ‎illegal‎ אינו מרוכך בשום מקרה. ‎adult‎ ו-‎bait‎ כן: בקבוצת סרטים
    # הם בדיוק מה שנראה כמו שם של סרט.
    if verdict is not None and verdict.kind in ("adult", "bait") \
            and db.get(msg.chat.id, "ai_titles_ok", "1") == "1" \
            and spamguard.talks_not_sells(text):
        verdict = None
    if verdict is not None and verdict.escalate:
        await _ban_spammer(msg, f"{verdict.kind}:{verdict.detail}", lg,
                           staff=staff)
        return True
    if staff:
        # מנהל: רק המסלול המיידי. אין אזהרות, אין ציונים, אין השתקה
        # של מי שמנהל את הקבוצה בגלל שתי הודעות דומות.
        return False
    uid = _media_uid(msg)
    dup = None
    # מדבקה שנשלחה פעמיים ו"חחח" אינם הפצה. סף החזרתיות ירד לשתיים
    # כדי לתפוס את גל הספאם, ובדיוק לכן הוא חייב לא לחול על מה
    # שאנשים חוזרים עליו בשיחה רגילה.
    chatty = (msg.sticker is not None or msg.video_note is not None
              or (not uid and len(text.strip()) < 12))
    if (text.strip() or uid) and not chatty:
        rp = repeats.note(spamguard.fingerprint(text=text, media_id=uid),
                          msg.chat.id, msg.from_user.id)
        dup = spamguard.repeat_verdict(
            rp, count=_int(db.get(msg.chat.id, "dup_count", ""),
                           spamguard.DUP_COUNT),
            chats=_int(db.get(msg.chat.id, "dup_chats", ""),
                       spamguard.DUP_CHATS))
    if verdict is None and dup is None:
        return False
    sigs = collect_signals(msg, text)
    for v in (verdict, dup):
        if v is not None:
            sigs.append(policy.Signal("content", v.kind, v.weight, v.detail))
    # הודעה **מועברת** שכבר נראית כמו ספאם היא הצורה שבה הגל הזה
    # מתפשט: אף אחד לא מקליד אותה מחדש, מעבירים אותה הלאה.
    if msg.forward_origin is not None and (verdict or dup):
        sigs.append(policy.Signal("behavior", "forwarded", 0.3))
    # עשרים כפתורים שמובילים החוצה אינם ממשק, הם מודעה.
    rows = getattr(getattr(msg, "reply_markup", None), "inline_keyboard", None)
    links = sum(1 for row in (rows or []) for b in row
                if getattr(b, "url", None))
    if links >= 4:
        sigs.append(policy.Signal("content", "link_buttons",
                                  min(0.3 + 0.05 * links, 0.7), f"x{links}"))
    d = policy.decide(sigs, policy.rules_for(db, msg.chat.id))
    if not d:
        return False
    await _enforce(msg, d.action, d.duration, d.explain(),
                   "spam." + (verdict.kind if verdict else "dup"),
                   severity="high" if d.action in ("ban", "kick") else "medium",
                   notice="spam.dup" if dup is not None and verdict is None
                   else None)
    return True


def _flood_check(msg: Message, text: str):
    if db.get(msg.chat.id, "flood", "1") != "1":
        return None
    # ותיק אינו מציף, הוא משתמש.
    #
    # מי שנמצא בקבוצה מזמן, כתב בה הרבה ומעולם לא נענש — ההסבר
    # הסביר לרצף הודעות שלו הוא שהוא עושה את עבודתו, לא שהוא תקף
    # את הקבוצה. ספירת הנפח היא אות טוב נגד חשבון שנכנס עכשיו,
    # והיא אות גרוע נגד מי שבונה את הקבוצה כבר חודשים.
    #
    # חזרתיות ותיוגים **כן** ממשיכים לחול עליו: אלה דפוסים של
    # חשבון שנפרץ, וותק אינו צריך לכסות עליהם.
    if rep.trusted_regular(msg.chat.id, msg.from_user.id):
        ents = (msg.entities or []) + (msg.caption_entities or [])
        ment = sum(1 for e in ents if e.type in ("mention", "text_mention"))
        hit = flood.note(
            msg.chat.id, msg.from_user.id, text, ment,
            rate=0,                 # ‎0‎ = אל תספור נפח בכלל
            window=float(_int(db.get(msg.chat.id, "flood_window", ""),
                              AF_WINDOW)),
            repeat=_int(db.get(msg.chat.id, "flood_repeat", ""), AF_REPEAT),
            mention_max=_int(db.get(msg.chat.id, "flood_mentions", ""),
                             AF_MENTIONS))
        return hit
    ents = (msg.entities or []) + (msg.caption_entities or [])
    mentions = sum(1 for e in ents if e.type in ("mention", "text_mention"))
    has_media = bool(msg.photo or msg.video or msg.document or msg.animation
                     or msg.audio or msg.voice or msg.video_note)
    return flood.note(
        msg.chat.id, msg.from_user.id, text, mentions, media=has_media,
        rate=_int(db.get(msg.chat.id, "flood_rate", ""), AF_RATE),
        window=float(_int(db.get(msg.chat.id, "flood_window", ""), AF_WINDOW)),
        repeat=_int(db.get(msg.chat.id, "flood_repeat", ""), AF_REPEAT),
        mention_max=_int(db.get(msg.chat.id, "flood_mentions", ""), AF_MENTIONS))


def _keep_proof(msg: Message, action: str, reason: str,
                risk: float = 0.0) -> None:
    """צילום ההודעה לפני שהיא נמחקת.

    נקרא **לפני** ‎delete_message‎ בכוונה: אחרי המחיקה אין ממה לצלם,
    וזו בדיוק הסיבה שעד כה המנהל לא יכול היה לראות על מה הבוט העיף
    מישהו. ‎file_id‎ נשמר ולא הקובץ."""
    if msg.from_user is None or db.get(msg.chat.id, "keepproof", "1") != "1":
        return
    kind, fid = "", ""
    ph = msg.photo
    if ph:
        s = vision.pick_size(ph)
        kind, fid = "photo", (s.file_id if s is not None else "")
    else:
        for attr in ("video", "animation", "sticker", "document", "audio",
                     "voice", "video_note"):
            got = getattr(msg, attr, None)
            if got is not None:
                kind, fid = attr, getattr(got, "file_id", "") or ""
                break
    body = (msg.text or msg.caption or "")
    btns = _button_text(msg)
    if btns:
        body = (body + "\n\n[כפתורים] " + btns).strip()
    proof.add(msg.chat.id, msg.from_user.id, action=action, reason=reason,
              risk=risk, text=body,
              media_kind=kind, media_id=fid, name=_name(msg),
              message_id=msg.message_id)


def _risk_of(label: str) -> float:
    """הציון שמופיע בתוך ‎explain()‎ ("83% — ..."), או אפס."""
    m = re.match(r"^(\d{1,3})%", label or "")
    return (int(m.group(1)) / 100.0) if m else 0.0


_staff_now: dict[tuple[int, int], tuple[float, bool]] = {}


async def _is_staff_now(chat_id: int, user_id: int) -> bool:
    """האם האדם הזה מנהל **כרגע**, לפי טלגרם ולא לפי המסד.

    ‎GroupAnonymousBot‎ נחשב מנהל תמיד: רק מנהל יכול לשלוח בשמו,
    וזו בדיוק הדרך שבה מנהלת אנונימית נראית לנו כזרה."""
    if user_id == ANON_BOT_ID:
        return True
    if perms.rank_of(chat_id, user_id) >= RANK["moderator"]:
        return True
    # מטמון קצר. בפשיטה הענישה קורית על כל הודעה, ובלי המטמון כל
    # אחת מהן הייתה קריאת רשת נוספת — בדיוק ברגע שבו הבוט הכי עמוס.
    key = (chat_id, user_id)
    hit = _staff_now.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    try:
        m = await bot.get_chat_member(chat_id, user_id)
    except TelegramAPIError:
        return False        # לא יודעים — ממשיכים כרגיל
    val = m.status in (ChatMemberStatus.ADMINISTRATOR,
                       ChatMemberStatus.CREATOR)
    _staff_now[key] = (time.time(), val)
    if len(_staff_now) > 2000:
        _staff_now.clear()
    return val


async def _enforce(msg: Message, action: str, duration: Optional[int],
                   label: str, log_action: str, *, severity: str = "low",
                   notice: Optional[str] = None) -> None:
    """מחיקה, רישום, ענישה והודעה — במקום אחד.

    לפני זה כל מנגנון אכיפה חזר על ארבעת השלבים בעצמו, וזה בדיוק איך
    שמנגנון שלישי נולד בלי רישום ביומן."""
    # ‎none‎ ולא רק ‎off‎: ‎Decision‎ מחזיר ‎none‎ כשאין מה לעשות, וקורא
    # שיעביר אותו לכאן בטעות היה מוחק הודעה בלי שאף כלל נדרס.
    if action in ("off", "none"):
        return
    # ── רשת הביטחון האחרונה: לא נוגעים במנהל ─────────────────────────
    #
    # "הוא השתיק לי את המנהלת הכי טובה שלי."
    #
    # הפטור למנהלים נבדק מול **המסד**, והמסד יכול להיות לא מעודכן:
    # מנהלת שמונתה לפני דקה, מנהלת אנונימית שההודעה שלה מגיעה בשם
    # ‎GroupAnonymousBot‎, או סנכרון שנכשל. בכל אחד מהמקרים האלה
    # הענישה יצאה לדרך על מי שאסור לגעת בה.
    #
    # כאן נשאלת טלגרם עצמה, ברגע האחרון שלפני הפעולה. זו קריאה
    # ממוטמעת ולא רשת לכל הודעה — היא רצה רק כשעומדים להעניש, וזה
    # נדיר. עדיף לשלם עליה מאשר להשתיק מנהלת.
    if msg.from_user is not None and await _is_staff_now(msg.chat.id,
                                                         msg.from_user.id):
        log.info("ענישה בוטלה ב-%s: %s הוא מנהל", msg.chat.id,
                 msg.from_user.id)
        audit.log(msg.chat.id, "enforce.skipped_admin",
                  target_id=msg.from_user.id, actor_kind="bot",
                  reason=label, source="policy", severity="info")
        return
    _keep_proof(msg, action, f"{log_action} · {label}", _risk_of(label))
    with contextlib.suppress(TelegramAPIError):
        await bot.delete_message(msg.chat.id, msg.message_id)
    await _tell_why(msg, action, label, log_action)
    audit.log(msg.chat.id, log_action, target_id=msg.from_user.id,
              actor_kind="bot", reason=label, after=action,
              source="policy", severity=severity)
    await _to_log(msg.chat.id,
                  i18n.t("log.line", lang.for_chat(msg.chat.id),
                         what=i18n.t(f"act.{action}",
                                     lang.for_chat(msg.chat.id)),
                         who=tpl.esc(_name(msg)),
                         why=tpl.esc(label or log_action)), severity)
    # **קצב אינו עבירה.**
    #
    # עונש על קצב נרשם באמון, האמון הנמוך חזר כאות חשד על ההודעה
    # הבאה, וההודעה הבאה נענשה ביתר קלות. כלומר אדם שדיבר מהר פעם
    # אחת נעשה חשוד לצמיתות. דפוסים שהם באמת התקפה — אותו טקסט שוב
    # ושוב, הצפת תיוגים, תוכן אסור — כן נרשמים.
    if log_action != "flood.rate":
        rep.penalize(msg.chat.id, msg.from_user.id,
                     0.5 if action == "delete" else 1.0)
    if action == "delete":
        return
    if action == "warn":
        out = mod.warn(msg.chat.id, msg.from_user.id, None, label, "policy")
        if out.threshold_hit:
            await apply_action(msg.chat.id, msg.from_user.id, out.kind,
                               out.duration, out.reason, None)
        if db.get(msg.chat.id, "silent", "1") != "1":
            await send(msg.chat.id,
                       T(msg, notice or "lock.violation", name=_name(msg),
                         label=label, n=out.warns),
                       clean_after=clean_delay(msg.chat.id) or None,
                       thread_id=_thread_of(msg),
                       to_user=msg.from_user.id)
        return
    if action in ("mute", "ban", "kick", "tmute", "tban"):
        kind = {"tmute": "mute", "tban": "ban"}.get(action, action)
        await apply_action(msg.chat.id, msg.from_user.id, kind, duration,
                           label, None)
        if notice and db.get(msg.chat.id, "silent", "1") != "1":
            await send(msg.chat.id,
                       T(msg, notice, name=_name(msg), label=label),
                       clean_after=clean_delay(msg.chat.id) or None,
                       thread_id=_thread_of(msg),
                       to_user=msg.from_user.id)


# הסיבה במילים של אדם. המפתח הוא מה שנרשם ביומן, והערך הוא מה
# שמסבירים לאדם שההודעה שלו נעלמה.
WHY_KEYS = {
    "lock.triggered": "del.lock",
    "blocklist.hit": "del.blocked",
    "blocklist.evaded": "del.blocked",
    "filter.triggered": "del.filter",
    "flood.rate": "del.flood",
    "flood.repeat": "del.repeat",
    "flood.mention": "del.mentions",
    "ai.action": "del.ai",
    "vision.action": "del.ai",
    "voice.action": "del.ai",
    "spam.dup": "del.repeat",
    "spam.adult": "del.ai",
    "spam.adult_ad": "del.ai",
    "spam.bait": "del.ai",
}


async def _tell_why(msg: Message, action: str, label: str,
                    log_action: str) -> None:
    """אומר לשולח למה ההודעה שלו נמחקה — ורק לו.

    הודעה שנעלמת בלי מילה היא הדבר שגורם לאנשים לחשוב שהבוט שבור,
    ולמנהל לקבל שאלות. ההסבר נשלח כהודעה אישית בתוך הקבוצה (רק
    הוא רואה) ונמחק מעצמו, ולכן הוא אינו מוסיף רעש לאיש אחר.

    זה אינו "המתג השקט": ‎silent‎ קובע אם מכריזים לקבוצה על הענישה,
    וכאן מדובר במי שההודעה שלו נגעה — והוא היחיד שצריך לדעת."""
    if db.get(msg.chat.id, "tellwhy", "1") != "1" or msg.from_user is None:
        return
    lg = lang_of(msg)
    key = WHY_KEYS.get(log_action, "del.general")
    # שם הנעילה מגיע כבר מתורגם מ-‎_enforce‎; פסק של מודל מגיע כמחרוזת
    # הסבר ארוכה, ואותה לא מציגים לאדם.
    what = label if log_action.startswith(("lock.", "blocklist.",
                                           "filter.")) else ""
    text = i18n.t(key, lg, what=what)
    extra = i18n.t(f"del.act.{action}", lg)
    if extra != f"del.act.{action}":
        text += "\n" + extra
    await send(msg.chat.id, text, thread_id=_thread_of(msg),
               to_user=msg.from_user.id, clean_after=60)


async def _content_reply(msg: Message, text: str,
                         staff: bool = False) -> bool:
    """הערה שמורה או תגובת הדק. ‎True‎ = נענה.

    מופרד מהנתיב החם כדי שאפשר יהיה להריץ אותו גם למנהל: אלה
    **תשובות**, לא אכיפה. למנהל רצות רק תגובות, ולא פעולות
    (אזהרה, השתקה) — אותן ממילא לא מפעילים עליו."""
    if not text:
        return False
    # ‎#שם‎ — קיצור להערה שמורה
    if text.startswith("#") and len(text) > 1:
        n = notes.get(msg.chat.id, text[1:].split()[0])
        if n is not None and n.visibility == "public":
            await send_content(msg.chat.id,
                               tpl.render_pick(n.content, _ctx(msg)),
                               n.media_id, n.media_kind, n.buttons,
                               thread_id=_thread_of(msg))
            return True
    # מתג ראשי אחד לכל התגובות. "תעצור את הפילטר שלו" בשעה שהקבוצה
    # מוצפת הוא בקשה לכיבוי מיידי, לא למסע בין הדקים — ואחר כך
    # מדליקים בחזרה בלי שאבד כלום.
    if db.get(msg.chat.id, "replies", "1") != "1":
        return False
    fh = filters.check(msg.chat.id, text,
                       db.get(msg.chat.id, "askonly", "1") == "1")
    if fh is None:
        return False
    if staff and fh.action not in ("reply", "delete_reply"):
        return False
    await _run_filter(msg, fh, staff=staff)
    return True


async def _run_filter(msg: Message, fh, staff: bool = False) -> None:
    # **אותה רשת ביטחון כמו בכל ענישה אחרת.**
    #
    # ‎staff‎ מגיע מדרגה **במסד**, והמסד לא תמיד יודע. מנהל עם תואר
    # מותאם ("עוזר מנהלים") הוא מנהל לכל דבר בטלגרם, אצלנו הוא היה
    # רשום נמוך יותר — ולכן הדק מחיקה מחק לו הודעה. ‎_enforce‎ כבר
    # שואל את טלגרם לפני שהוא נוגע במישהו; כאן זה נשכח, וזו הייתה
    # הדרך היחידה שנשארה פתוחה למחוק הודעה של מנהל.
    if (fh.action in ("delete", "delete_reply") and not staff
            and msg.from_user is not None
            and await _is_staff_now(msg.chat.id, msg.from_user.id)):
        staff = True
    if fh.action in ("delete", "delete_reply") and not staff:
        # מחיקה של הדק נרשמת ביומן כמו כל מחיקה אחרת, ונשמרת ראיה.
        # עד כאן היא הייתה המחיקה היחידה שלא הותירה שום עקבות: מנהל
        # שראה הודעה נעלמת לא מצא אותה ביומן, ולכן חשב שהבוט שבור —
        # ולא שמילת הדק שהוא עצמו הגדיר תפסה אותה.
        _keep_proof(msg, "delete", f"filter:{fh.trigger}")
        audit.log(msg.chat.id, "filter.deleted", target_id=msg.from_user.id
                  if msg.from_user else None, after=fh.trigger,
                  severity="low")
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id, msg.message_id)
        await _tell_why(msg, "delete", fh.trigger, "filter.triggered")
    if fh.action in ("reply", "delete_reply"):
        # שתי שאלות לפני ששולחים משהו, וכל אחת נשאלת רק כשיש בה טעם.
        #
        # 1. כמה דברים נקראים כך? "אווטאר" הוא גם המצויר וגם האמיתי.
        # 2. כמה עונות יש? מי שביקש סדרה רוצה עונה, לא מאתיים הודעות.
        lg = lang_of(msg)
        same = filters.variants(msg.chat.id, fh.vargroup or fh.trigger)
        if len(same) > 1:
            text, rows = panel.variant_buttons(
                msg.chat.id, fh.vargroup or fh.trigger,
                [(v["id"], v["variant"]) for v in same], lg)
            await send(msg.chat.id, text, markup=kb(panel.Screen(text, rows)),
                       thread_id=_thread_of(msg))
            return
        await _deliver(msg.chat.id, msg, fh.trigger,
                       filters.id_of(msg.chat.id, fh.trigger), fh, lg)
        return
    if fh.action in ("warn", "mute", "kick", "ban"):
        await _enforce(msg, fh.action, None, fh.trigger, "filter.triggered")


async def _deliver(chat_id: int, msg: Message, trigger: str, fid: int, fh,
                   lg: str, season: Optional[int] = None) -> None:
    """שולח תגובה — או שואל קודם איזו עונה.

    ‎season=None‎ = עוד לא נבחרה; ‎0‎ = "הכול"; מספר = עונה אחת.

    ‎chat_id‎ מפורש ולא ‎msg.chat.id‎: הלחיצה על הכפתור מגיעה עם
    ההודעה שנושאת אותו, והקבוצה שהתגובה שייכת לה היא זו שבמזהה
    הכפתור — לא בהכרח הצ'אט שבו ההודעה יושבת."""
    items = filters.items(chat_id, trigger)[:FILTER_ITEMS_MAX]
    if season is None and seasons.multi_season(items):
        text, rows = panel.season_buttons(
            chat_id, fid, seasons.seasons_of(items), lg)
        await send(msg.chat.id, text, markup=kb(panel.Screen(text, rows)),
                   thread_id=_thread_of(msg))
        return
    if season:
        items = seasons.pick(items, season)
    # **התשובה הראשונה עונה להודעה ששאלה.**
    #
    # בלי זה היא נוחתת כהודעה נפרדת בתוך הזרם, ומי ששאל לא יודע
    # שזו התשובה שלו — ובקבוצה פעילה היא כבר נדחקה מעלה. רק
    # הראשונה עונה: שרשור של ארבעים פרקים, כל אחד מהם "בתשובה",
    # היה הופך את הצ'אט לבלתי קריא.
    first = msg.message_id if msg.chat.type in GROUP_TYPES else None
    if fh is not None and (fh.content.strip() or fh.media_id):
        await send_content(msg.chat.id,
                           tpl.render_pick(fh.content, _ctx(msg)),
                           fh.media_id or None, fh.media_kind or None,
                           fh.buttons or "", thread_id=_thread_of(msg),
                           reply_to=first)
        first = None
    for extra in items:
        await send_content(msg.chat.id,
                           tpl.render_pick(extra["content"], _ctx(msg)),
                           extra["media_id"] or None,
                           extra["media_kind"] or None,
                           extra["buttons"] or "",
                           thread_id=_thread_of(msg), reply_to=first)
        first = None


def _name(msg: Message) -> str:
    u = msg.from_user
    return f"@{u.username}" if u and u.username else (u.first_name if u else "משתמש")


# ── הצטרפות ושינויי מנהלים ─────────────────────────────────────────────────
@dp.my_chat_member()
async def on_my_status(ev: ChatMemberUpdated):
    """הרגע שבו הבוט נוסף לקבוצה או קודם למנהל.

    בלי זה הקבוצה נרשמת רק כשמישהו שולח בה הודעה — וכל עוד הבוט אינו
    מנהל, טלגרם לא מוסרת לו הודעות רגילות כלל. כך נוצר מצב שבו הבוט
    בקבוצה, המשתמש מנהל בה, והפאנל הפרטי מציג "לא ראיתי אותך מנהל
    באף קבוצה". זה בדיוק מה שקרה."""
    if ev.chat.type not in GROUP_TYPES:
        return
    new = ev.new_chat_member.status
    if new in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        forget_chat(ev.chat.id, f"status={new}")
        return
    register_chat(ev.chat)
    # הודח לחבר רגיל: הקבוצה נשארת רשומה, אבל היא כבר לא ברשימת
    # הניהול — הבוט לא יכול לעשות בה כלום, והצגתה שם היא הבטחה
    # שלא תתקיים. המטמון מתעדכן מיד ולא עוד חמש דקות.
    _me_in_chat[ev.chat.id] = (time.time(), new in ADMIN_STATUSES)
    admins = await sync_admins(ev.chat.id, force=True)
    audit.log(ev.chat.id, "bot.status", actor_kind="bot", source="system",
              before=ev.old_chat_member.status, after=new, severity="info")
    log.info("מצבי ב-%s: %s · %d מנהלים", ev.chat.id, new, len(admins))
    if new == ChatMemberStatus.ADMINISTRATOR:
        lg = lang.for_chat(ev.chat.id)
        await send(ev.chat.id, await group_status(ev.chat.id, lg),
                   clean_after=clean_delay(ev.chat.id) or None)


ADMIN_STATUSES = (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
JOINED = (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR,
          ChatMemberStatus.CREATOR, ChatMemberStatus.RESTRICTED)


async def _greet(chat_id: int, user, key: str, joined: bool) -> None:
    """ברכת כניסה או פרידה. ריק = כבוי, וזו ברירת המחדל.

    בוט שמכריז על כל נכנס בקבוצה של אלף איש הוא רעש, ולכן הוא לא
    מדבר עד שמנהל ביקש."""
    on_key = "welcome_on" if key == WELCOME_KEY else "goodbye_on"
    if db.get(chat_id, on_key, "1") != "1":
        return
    raw = db.get(chat_id, key, "") or ""
    if not raw.strip():
        return
    lg = lang.for_chat(chat_id)
    row = db.one("SELECT title FROM chats WHERE chat_id=?", (chat_id,))
    n = db.one("SELECT COUNT(*) c FROM members WHERE chat_id=?", (chat_id,))
    ctx = tpl.context(user_id=user.id, first=user.first_name or "",
                      last=user.last_name or "", username=user.username or "",
                      chat_title=(row["title"] if row else "") or "",
                      chat_id=chat_id, count=(n["c"] if n else 0),
                      language=lg, rules=db.get(chat_id, RULES_KEY, "") or "")
    secs = _int(db.get(chat_id, "greet_clean", "0"), 0)
    # ברכה היא הודעה לאדם אחד. הודעת פרידה — לא: מי שעזב כבר אינו
    # שם כדי לראות אותה, ולכן היא נשארת גלויה.
    # ‎welcome_private‎ ולא המתג הגלובלי: יש מנהלים שרוצים דווקא
    # שכל הקבוצה תראה מי נכנס, וזו בחירה ולא תופעת לוואי של הגדרה
    # אחרת. כשהברכה גלויה לכולם, ‎greet_clean‎ קובע כמה זמן היא
    # נשארת — הכרזה על כל נכנס בקבוצה פעילה היא בדיוק הרעש שהבוט
    # הזה נועד למנוע.
    private = joined and db.get(chat_id, "welcome_private", "1") == "1"
    await send_content(chat_id, tpl.render_pick(raw, ctx), None, None,
                       db.get(chat_id, key + "_buttons", "") or "",
                       clean_after=secs or None,
                       to_user=user.id if private else None)


# הצטרפות מגיעה משני מקומות, ולא מאחד. עד כה טופל רק הראשון:
#
#   1. הודעת שירות ‎new_chat_members‎ — מה שרואים בקבוצה קטנה
#   2. עדכון ‎chat_member‎ — המקור **היחיד** כשהקבוצה דורשת אישור
#      הצטרפות, וכשחברים מוסתרים
#
# בקבוצה מהסוג השני לא קרה שום דבר לנכנס: לא ברכה, לא קאפצ'ה, לא
# הגנת פשיטה, ולא אכיפת חסימת פדרציה — כי כל אלה תלו בהודעת השירות
# שטלגרם פשוט אינה שולחת שם. זה מה שנראה כמו "הפעלתי הודעת כניסה
# ולא קורה כלום".
JOIN_DEDUP = 45.0
_join_seen: dict = {}


def _join_once(chat_id: int, user_id: int) -> bool:
    """‎True‎ אם ההצטרפות הזאת כבר טופלה עכשיו.

    שני המקורות יכולים להגיע שניהם, ואז בלי זה הנכנס היה מקבל שתי
    ברכות ושתי קאפצ'ות."""
    now = time.time()
    for k, t in list(_join_seen.items()):
        if now - t > JOIN_DEDUP:
            _join_seen.pop(k, None)
    key = (chat_id, user_id)
    if key in _join_seen:
        return True
    _join_seen[key] = now
    return False


async def _handle_join(chat, user) -> None:
    """כל מה שקורה לנכנס. נקרא משני המקורות, פעם אחת בלבד."""
    if user is None or user.is_bot or _join_once(chat.id, user.id):
        return
    db.run("""INSERT INTO members (chat_id,user_id,joined_at,last_msg)
              VALUES (?,?,?,0)
              ON CONFLICT (chat_id,user_id) DO UPDATE SET
                joined_at=COALESCE(members.joined_at,excluded.joined_at)""",
           (chat.id, user.id, time.time()))
    # חסימת פדרציה נאכפת לפני הכול: מי שנחסם ברשת לא אמור לראות
    # ברכה ואז להיזרק
    fb = feds.banned_here(chat.id, user.id)
    if fb:
        if await apply_action(chat.id, user.id, "ban", None,
                              f"fed:{fb['fed_id']}", None, "automation"):
            if db.get(chat.id, "silent", "1") != "1":
                await send(chat.id,
                           i18n.t("fed.hit", lang.for_chat(chat.id),
                                  name=tpl.esc(user.first_name or user.id),
                                  reason=tpl.esc(fb["reason"] or "—")),
                           clean_after=clean_delay(chat.id) or None)
            return
    raid = flood.join(chat.id)
    if raid and db.get(chat.id, "antiraid", "1") == "1":
        await _on_raid(chat.id, raid)
    if db.get(chat.id, "captcha", "0") == "1":
        # האימות קודם לברכה: אין טעם לברך מי שעוד לא הוכח כאדם
        if await _start_captcha(chat.id, user):
            return
    await _greet(chat.id, user, WELCOME_KEY, True)


async def _handle_leave(chat, user) -> None:
    if user is None or user.is_bot:
        return
    await _greet(chat.id, user, GOODBYE_KEY, False)


@dp.message(F.new_chat_members)
async def on_join(msg: Message):
    """כניסה לקבוצה. גם מונה פשיטה — הצטרפות המונית מתחילה כאן."""
    register_chat(msg.chat)
    for u in msg.new_chat_members or []:
        await _handle_join(msg.chat, u)
    _clean_service(msg)


@dp.message(F.left_chat_member)
async def on_leave(msg: Message):
    await _handle_leave(msg.chat, msg.left_chat_member)
    _clean_service(msg)


# הודעות השירות של טלגרם, לפי קטגוריה. השם משמאל הוא השדה שטלגרם
# מאכלסת, והקטגוריה מימין היא מה שהמנהל מדליק או מכבה.
#
# "הצטרפת לקבוצה זו" שמופיע בתחתית המסך **אינו** הודעה — זה סימון
# של האפליקציה אצל מי שהצטרף, ואין לבוט מה למחוק שם. כל השאר כן.
SERVICE_FIELDS: tuple[tuple[str, str], ...] = (
    ("new_chat_members", "join"),
    ("left_chat_member", "join"),
    ("new_chat_title", "about"),
    ("new_chat_photo", "about"),
    ("delete_chat_photo", "about"),
    ("pinned_message", "pin"),
    ("video_chat_started", "call"),
    ("video_chat_ended", "call"),
    ("video_chat_scheduled", "call"),
    ("video_chat_participants_invited", "call"),
    ("message_auto_delete_timer_changed", "other"),
    ("group_chat_created", "other"),
    ("supergroup_chat_created", "other"),
    ("channel_chat_created", "other"),
    ("migrate_to_chat_id", "other"),
    ("migrate_from_chat_id", "other"),
    ("boost_added", "other"),
    ("forum_topic_created", "topic"),
    ("forum_topic_edited", "topic"),
    ("forum_topic_closed", "topic"),
    ("forum_topic_reopened", "topic"),
    ("general_forum_topic_hidden", "topic"),
    ("general_forum_topic_unhidden", "topic"),
    ("write_access_allowed", "other"),
    ("users_shared", "other"),
    ("chat_shared", "other"),
    ("proximity_alert_triggered", "other"),
    ("giveaway_created", "other"),
    ("giveaway_completed", "other"),
)

SERVICE_CATEGORIES = ("join", "about", "pin", "call", "topic", "other")


def _service_kind(msg: Message) -> str:
    """לאיזו קטגוריית שירות ההודעה שייכת, או ריק אם היא אינה כזאת."""
    for field, kind in SERVICE_FIELDS:
        if getattr(msg, field, None):
            return kind
    return ""


def _service_on(chat_id: int, kind: str) -> bool:
    """האם מנקים את הקטגוריה הזאת. המתג הראשי קודם לכול.

    כבוי כברירת מחדל: יש קבוצות שרוצות לראות מי נכנס, ומחיקה שקטה
    של זה הייתה מפתיעה. מי שהדליק את המתג הראשי מקבל את כל
    הקטגוריות, ויכול לכבות בנפרד את מה שהוא רוצה לראות."""
    if db.get(chat_id, "cleanservice", "0") != "1":
        return False
    return db.get(chat_id, f"clean_{kind}", "1") == "1"


def _clean_service(msg: Message) -> None:
    """מוחק הודעת שירות, אם הקטגוריה שלה מופעלת.

    ‎3‎ שניות ולא מיד: מחיקה מיידית של הודעת הצטרפות עלולה להקדים את
    הברכה שנשלחת בעקבותיה, והקבוצה רואה ברכה בלי שאיש הצטרף."""
    kind = _service_kind(msg) or "join"
    if _service_on(msg.chat.id, kind):
        _schedule_delete(msg.chat.id, msg.message_id, 3)





async def _start_captcha(chat_id: int, user) -> bool:
    """משתיק את הנכנס ושולח אתגר. מחזיר האם האתגר נשלח.

    ההשתקה **קודמת** להודעה. אם השליחה תיכשל ברשת, עדיף משתמש מושתק
    שמנהל ישחרר מאשר ספאמר שנכנס בלי שנבדק."""
    try:
        await bot.restrict_chat_member(chat_id, user.id, MUTED)
    except TelegramAPIError as e:
        log.warning("השתקת נכנס ב-%s נכשלה: %s", chat_id, e)
        return False
    ch = cap.build(chat_id, user.id,
                   db.get(chat_id, "captcha_kind", "button"),
                   timeout=_int(db.get(chat_id, "captcha_time", ""), 120),
                   tries=_int(db.get(chat_id, "captcha_tries", ""), 3))
    lg = lang.for_chat(chat_id)
    sc = panel.captcha_screen(ch, lg)
    text = sc.text.replace("{mention}",
                           tpl.mention(user.id, user.first_name or "?"))
    m = await send(chat_id, text, markup=kb(sc))
    ch.message_id = m.message_id if m else None
    pending.add(ch)
    audit.log(chat_id, "captcha.sent", target_id=user.id, actor_kind="bot",
              source="policy", after=ch.kind, severity="info")
    return True


async def _captcha_done(ch, passed: bool) -> None:
    """סוגר אתגר: משחרר או מעניש, ומנקה את ההודעה."""
    lg = lang.for_chat(ch.chat_id)
    if ch.message_id:
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(ch.chat_id, ch.message_id)
    if passed:
        with contextlib.suppress(TelegramAPIError):
            await bot.restrict_chat_member(ch.chat_id, ch.user_id, UNMUTED)
        audit.log(ch.chat_id, "captcha.passed", target_id=ch.user_id,
                  actor_kind="bot", source="policy", severity="info")
        row = db.one("SELECT first_name,username FROM users WHERE user_id=?",
                     (ch.user_id,))
        u = type("U", (), {"id": ch.user_id,
                           "first_name": (row["first_name"] if row else ""),
                           "last_name": "",
                           "username": (row["username"] if row else "")})
        await _greet(ch.chat_id, u, WELCOME_KEY, True)
        return
    action = db.get(ch.chat_id, "captcha_fail", "kick")
    audit.log(ch.chat_id, "captcha.failed", target_id=ch.user_id,
              actor_kind="bot", source="policy", after=action, severity="medium")
    if action in ("kick", "ban", "mute"):
        await apply_action(ch.chat_id, ch.user_id, action, None,
                           "captcha", None, "policy")


@dp.callback_query(F.data.startswith("c:"))
async def on_captcha(q: CallbackQuery):
    """‎c:<user_id>:<תשובה>‎. רק בעל האתגר יכול לענות עליו."""
    parts = (q.data or "").split(":", 2)
    if len(parts) < 3:
        return
    try:
        owner = int(parts[1])
    except ValueError:
        return
    lg = lang.for_chat(q.message.chat.id)
    if q.from_user.id != owner:
        await q.answer(i18n.t("captcha.not_yours", lg), show_alert=True)
        return
    ch = pending.get(q.message.chat.id, owner)
    res = pending.answer(q.message.chat.id, owner, parts[2])
    if res == "gone":
        await q.answer()
        return
    if res == "ok":
        await q.answer(i18n.t("captcha.ok", lg))
        await _captcha_done(ch, True)
        return
    if res == "retry":
        await q.answer(i18n.t("captcha.retry", lg, n=ch.tries), show_alert=True)
        return
    await q.answer(i18n.t("captcha.fail", lg), show_alert=True)
    await _captcha_done(ch, False)


async def _on_raid(chat_id: int, raid) -> None:
    """הצטרפות המונית. משביתים ומודיעים — פעם אחת, לא בכל הצטרפות."""
    if db.get(chat_id, "lockdown", "0") == "1":
        return
    lg = lang.for_chat(chat_id)
    okay = await set_lockdown(chat_id, True, None)
    audit.log(chat_id, "raid.detected", actor_kind="bot", source="policy",
              after=f"{raid.count}/{raid.limit}", severity="critical")
    if okay:
        await send(chat_id, i18n.t("raid.detected", lg, n=raid.count))
    for uid in list((await sync_admins(chat_id)))[:10]:
        await send(uid, i18n.t("raid.alert", lg, n=raid.count,
                               chat=_title(chat_id)), is_group=False)


@dp.chat_member()
async def on_member_change(ev: ChatMemberUpdated):
    """הצטרפות, עזיבה, קידום והורדה — כפי שטלגרם מדווחת עליהם.

    זה **המקור היחיד** להצטרפות בקבוצה שדורשת אישור או שחבריה מוסתרים:
    שם אין הודעת שירות ‎new_chat_members‎ בכלל. עד כה הפונקציה הזאת רק
    רעננה את מטמון המנהלים, ולכן בקבוצות כאלה לא קרה לנכנס שום דבר."""
    if ev.chat.type not in GROUP_TYPES:
        return
    old = ev.old_chat_member.status
    new = ev.new_chat_member.status
    user = ev.new_chat_member.user

    # ‎restricted‎ הוא חבר מוגבל, כלומר בפנים. ולכן מעבר בין שני מצבים
    # שנחשבים "בפנים" אינו הצטרפות — השתקה אינה כניסה.
    inside = {ChatMemberStatus.MEMBER, ChatMemberStatus.RESTRICTED,
              ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}
    outside = {ChatMemberStatus.LEFT, ChatMemberStatus.KICKED}
    if old in outside and new in inside:
        register_chat(ev.chat)
        await _handle_join(ev.chat, user)
    elif old in inside and new in outside:
        await _handle_leave(ev.chat, user)

    touched = {old, new}
    if not touched & set(ADMIN_STATUSES):
        return
    _admin_cache.pop(ev.chat.id, None)
    await sync_admins(ev.chat.id, force=True)


# ── פקודות בקבוצה ──────────────────────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(msg: Message):
    touch(msg)
    if msg.chat.type == ChatType.PRIVATE:
        # מי שטרם בחר שפה רואה קודם את הבורר. הבוט לא מיועד לישראל
        # בלבד, ולהניח שהפונה קורא עברית זה לאבד אותו במסך הראשון.
        if lang.chosen(msg.chat.id) is None:
            sc = panel.welcome_screen()
        else:
            sc = panel.home(await my_groups_live(msg.from_user.id),
                           lang_of(msg), _bot_username,
                           owner=is_owner(msg.from_user.id))
        # ‎/start help‎ — כך מגיע מי שלחץ על הכפתור בקבוצה. הוא ביקש
        # עזרה, ולכן הוא יקבל עזרה ולא את מסך הבית.
        payload = ((msg.text or "").split(maxsplit=1) + [""])[1].strip()
        if payload == "help" and lang.chosen(msg.chat.id) is not None:
            sc = panel.help_menu(lang_of(msg), _help_for(msg))
        # ‎/start g-100123‎ — כך מגיע מי שלחץ "נהל בפרטי" בקבוצה.
        # הוא כבר יודע באיזו קבוצה מדובר, ולכן הוא נוחת ישר בתפריט
        # שלה ולא ברשימת הקבוצות.
        elif payload.startswith("g") and payload[1:].lstrip("-").isdigit():
            cid = int(payload[1:])
            if perms.rank_of(cid, msg.from_user.id) >= RANK["helper"]:
                sc = _screen_for(cid, "main", "") or sc
        await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))
        # התפריט ✏️ של השיחה הזאת, לפי מה שהאדם הזה יכול בקבוצות שלו.
        # ברירת המחדל היא רשימת החברים, ובעל קבוצה שמנהל מכאן צריך
        # לראות את מה שיש לו.
        await publish_personal_commands(msg.from_user.id, lang_of(msg))
    else:
        await reply(msg, await group_status(msg.chat.id, lang_of(msg)))


def _allowed_cmds(chat_id: int, user_id: int) -> set:
    """שמות הפקודות שהאדם הזה יכול להריץ בקבוצה הזאת.

    ‎list_for‎ ולא ‎check‎ פר-פקודה: ‎check‎ עושה שתי שאילתות לכל קריאה,
    ו-132 פקודות היו 264 שאילתות על כל ‎/help‎. כאן זו שאילתה אחת
    לתפקיד ואחת לדריסות, והתוצאה נגזרת ממנה."""
    role = perms.role_of(chat_id, user_id)
    granted = perms.list_for(chat_id, role)
    return {n for n, perm in panel.COMMANDS if not perm or granted.get(perm)}


def _help_for(msg: Message) -> set:
    """מה להציג לפונה. בקבוצה — לפי ההרשאות שלו שם.

    בפרטי אין קבוצה להסתמך עליה, ולכן נלקח האיחוד של מה שהוא יכול
    בקבוצות שהוא מנהל. מי שאינו מנהל אף קבוצה מקבל את רשימת החברים,
    ולא 132 פקודות שרובן ייענו לו ב"אין לך הרשאה"."""
    uid = msg.from_user.id if msg.from_user else 0
    if msg.chat.type in GROUP_TYPES:
        return _allowed_cmds(msg.chat.id, uid)
    out: set = set(panel.member_commands())
    for chat_id, _title in my_groups(uid):
        out |= _allowed_cmds(chat_id, uid)
    return out


@dp.message(Command("help"))
async def cmd_help(msg: Message):
    """עזרה שאפשר לקרוא, ולא מפרט של 134 שורות.

    בקבוצה: הודעה קצרה וכפתור שפותח את העזרה בשיחה הפרטית — כך
    הקבוצה לא מתמלאת, ואף אחד לא צריך לחפש איפה הבוט גר. בפרטי:
    תפריט נושאים, ובכל נושא רק הפקודות שלו ורק אלה שאתה יכול להריץ.
    """
    touch(msg)
    lg = lang_of(msg)
    allowed = _help_for(msg)
    if msg.chat.type in GROUP_TYPES:
        await sync_admins(msg.chat.id)
        markup = None
        if _bot_username:
            markup = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text=i18n.t("help.open", lg),
                    url=f"https://t.me/{_bot_username}?start=help")]])
        await reply(msg, T(msg, "help.in_private"), markup=markup)
        return
    sc = panel.help_menu(lg, allowed)
    await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))


# ── תוכן: הערות, פילטרים, חוקים, ברכות ─────────────────────────────────────
def _ctx(msg: Message, **extra) -> dict:
    u = msg.from_user
    return tpl.context(
        user_id=u.id if u else 0, first=u.first_name if u else "",
        last=(u.last_name or "") if u else "", username=(u.username or "") if u else "",
        chat_title=msg.chat.title or "", chat_id=msg.chat.id,
        language=lang_of(msg), rules=db.get(msg.chat.id, RULES_KEY, "") or "",
        **extra)


def _content_of(msg: Message, args: str) -> tuple[str, Optional[str], Optional[str]]:
    """‎(טקסט, media_id, media_kind)‎ — מהארגומנטים או מההודעה שהשבת עליה."""
    src = msg.reply_to_message
    if src is None:
        return args, None, None
    text = args or (src.text or src.caption or "")
    for attr, kind in (("photo", "photo"), ("video", "video"),
                       ("animation", "animation"), ("sticker", "sticker"),
                       ("document", "document"), ("audio", "audio"),
                       ("voice", "voice")):
        got = getattr(src, attr, None)
        if got:
            fid = got[-1].file_id if attr == "photo" else got.file_id
            return text, fid, kind
    return text, None, None


async def send_content(chat_id: int, text: str, media_id: Optional[str],
                       media_kind: Optional[str], buttons: str,
                       *, clean_after: Optional[int] = None,
                       thread_id: Optional[int] = None,
                       to_user: Optional[int] = None,
                       reply_to: Optional[int] = None):
    """שולח הערה/ברכה/תגובת פילטר — טקסט, מדיה וכפתורים כאחד."""
    rows = parse_buttons(buttons)
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, url=u) for t, u in row] for row in rows
    ]) if rows else None
    await guard.acquire(chat_id, True)
    try:
        if media_id and media_kind:
            fn = {"photo": bot.send_photo, "video": bot.send_video,
                  "animation": bot.send_animation, "sticker": bot.send_sticker,
                  "document": bot.send_document, "audio": bot.send_audio,
                  "voice": bot.send_voice}[media_kind]
            kw = {"reply_markup": markup, "message_thread_id": thread_id,
                  "reply_to_message_id": reply_to,
                  "ephemeral_message_parameters": _ephemeral(chat_id, to_user)}
            if media_kind != "sticker":
                kw["caption"] = text[:1024] or None
            m = await fn(chat_id, media_id, **kw)
        else:
            m = await bot.send_message(
                chat_id, text, reply_markup=markup,
                message_thread_id=thread_id,
                reply_to_message_id=reply_to,
                ephemeral_message_parameters=_ephemeral(chat_id, to_user))
    except TelegramAPIError as e:
        if to_user is not None:
            log.info("תוכן אישי בצ'אט %s נדחה (%s) — שולח לכולם", chat_id, e)
            return await send_content(chat_id, text, media_id, media_kind,
                                      buttons, clean_after=clean_after,
                                      thread_id=thread_id, reply_to=reply_to)
        # ההודעה שאליה עונים נמחקה בינתיים — שולחים בלי קישור אליה,
        # ולא מוותרים על התשובה.
        if reply_to is not None:
            log.info("תשובה להודעה %s נכשלה (%s) — שולח בלעדיה",
                     reply_to, e)
            return await send_content(chat_id, text, media_id, media_kind,
                                      buttons, clean_after=clean_after,
                                      thread_id=thread_id)
        if thread_id is not None:
            log.info("שליחת תוכן לנושא %s נכשלה (%s) — שולח בכללי",
                     thread_id, e)
            return await send_content(chat_id, text, media_id, media_kind,
                                      buttons, clean_after=clean_after)
        log.warning("שליחת תוכן ל-%s נכשלה: %s", chat_id, e)
        _last_send_error[chat_id] = str(e)[:200]
        return None
    if clean_after:
        _schedule_delete(chat_id, m.message_id, clean_after)
    return m


@dp.message(Command("save"))
@needs("notes.write")
async def cmd_save(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "note.usage"))
        return
    name = parts[1]
    text, mid, kind = _content_of(msg, parts[2] if len(parts) > 2 else "")
    if await _bad_html(msg, text):
        return
    if not notes.save(msg.chat.id, name, text, media_id=mid, media_kind=kind,
                      by=msg.from_user.id):
        await reply(msg, T(msg, "note.usage"))
        return
    audit.log(msg.chat.id, "note.save", actor_id=msg.from_user.id,
              after=name, severity="info")
    await reply(msg, T(msg, "note.saved", name=name))


@dp.message(Command("get"))
@needs("notes.read")
async def cmd_get(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "note.name_usage", cmd=typed(msg)))
        return
    await _send_note(msg, parts[1])


async def _send_note(msg: Message, name: str) -> bool:
    n = notes.get(msg.chat.id, name)
    if n is None:
        await reply(msg, T(msg, "note.missing", name=name))
        return False
    if n.visibility == "admin" and not perms.check(
            msg.chat.id, msg.from_user.id, "settings.read"):
        return False
    # ‎privatenotes‎: ההערה נשלחת בפרטי והקבוצה נשארת נקייה
    if (db.get(msg.chat.id, "privatenotes", "0") == "1"
            and msg.chat.type in GROUP_TYPES):
        got = await send_content(msg.from_user.id,
                                 tpl.render_pick(n.content, _ctx(msg)),
                                 n.media_id, n.media_kind, n.buttons)
        await reply(msg, T(msg, "notes.private_sent" if got
                           else "notes.private_fail"))
        return True
    await send_content(msg.chat.id, tpl.render_pick(n.content, _ctx(msg)),
                       n.media_id, n.media_kind, n.buttons,
                       thread_id=_thread_of(msg))
    return True


@dp.message(Command("notes"))
@needs("notes.read")
async def cmd_notes(msg: Message):
    touch(msg)
    admin = bool(perms.check(msg.chat.id, msg.from_user.id, "settings.read"))
    names = notes.names(msg.chat.id, include_admin=admin)
    if not names:
        await reply(msg, T(msg, "note.none"))
        return
    await reply(msg, T(msg, "note.list",
                       list="\n".join(f"• <code>#{n}</code>" for n in names)))


@dp.message(Command("clear"))
@needs("notes.write")
async def cmd_clear_note(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "note.name_usage", cmd=typed(msg)))
        return
    n = notes.delete(msg.chat.id, parts[1])
    await reply(msg, T(msg, "note.deleted") if n
                else T(msg, "note.missing", name=parts[1]))


@dp.message(Command("filter"))
@needs("filters.write")
async def cmd_filter(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "filter.usage"))
        return
    trigger = parts[1]
    # ‎/filter יוטיוב‎ בתשובה לקובץ שומר את הקובץ עצמו — כלומר את
    # ‎file_id‎ שלו. הקובץ נשאר אצל טלגרם, ולכן ארבעה ג'יגה אינם שונים
    # מתמונה: אנחנו לא מאחסנים בייט אחד ואין מגבלת גודל בשליחה חוזרת.
    content, media_id, media_kind = _content_of(
        msg, parts[2] if len(parts) > 2 else "")
    if content.strip() and await _bad_html(msg, content):
        return
    if (not content.strip() and not media_id) or not filters.add(
            msg.chat.id, trigger, content, media_id=media_id or "",
            media_kind=media_kind or ""):
        await reply(msg, T(msg, "filter.usage"))
        return
    audit.log(msg.chat.id, "filter.add", actor_id=msg.from_user.id,
              after=trigger, severity="info")
    await reply(msg, T(msg, "filter.saved", trigger=trigger))


def _bulk_get(chat_id: int, user_id: int) -> Optional[tuple[str, str]]:
    got = _bulk.get((chat_id, user_id))
    if got is None:
        return None
    kind, trigger, since = got
    if time.time() - since > BULK_TTL:
        _bulk.pop((chat_id, user_id), None)
        return None
    return kind, trigger


async def _bulk_start(msg: Message, kind: str, trigger: str) -> None:
    _bulk[(msg.chat.id, msg.from_user.id)] = (kind, trigger, time.time())
    await reply(msg, T(msg, "bulk.started", trigger=trigger,
                       n=FILTER_ITEMS_MAX))


async def _bulk_take(msg: Message) -> bool:
    """הודעה שנאספת להדק. ‎True‎ = נבלעה ואין להמשיך בנתיב הרגיל.

    "אין לי כוח כל פעם לשלוח את הפקודה": במצב איסוף המנהל פשוט
    שולח או מעביר הודעות, והן מצטרפות לפי הסדר. ההודעה נמחקת
    מהקבוצה כדי שהבנייה לא תישאר שם כרעש."""
    if msg.from_user is None:
        return False
    got = _bulk_get(msg.chat.id, msg.from_user.id)
    if got is None:
        return False
    kind, trigger = got
    text, mid, mkind = _content_of(msg, "") if msg.reply_to_message \
        else ((msg.text or msg.caption or ""), None, None)
    if mid is None:
        text, mid, mkind = _collect_media(msg)
    n = filters.item_count(msg.chat.id, trigger, kind)
    if n >= FILTER_ITEMS_MAX:
        _bulk.pop((msg.chat.id, msg.from_user.id), None)
        await send(msg.chat.id, T(msg, "filter.too_many", n=FILTER_ITEMS_MAX),
                   thread_id=_thread_of(msg),
                   clean_after=clean_delay(msg.chat.id) or 30)
        return True
    if filters.add_item(msg.chat.id, trigger, text, media_id=mid or "",
                        media_kind=mkind or "", kind=kind):
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id, msg.message_id)
    return True


def _collect_media(msg: Message) -> tuple[str, Optional[str], Optional[str]]:
    """המדיה של ההודעה עצמה (ולא של מה שהיא עונה לו)."""
    ph = msg.photo
    if ph:
        return (msg.caption or ""), ph[-1].file_id, "photo"
    for attr, kind in (("video", "video"), ("animation", "animation"),
                       ("sticker", "sticker"), ("document", "document"),
                       ("audio", "audio"), ("voice", "voice")):
        got = getattr(msg, attr, None)
        if got is not None:
            return (msg.caption or ""), got.file_id, kind
    return (msg.text or msg.caption or ""), None, None


@dp.message(Command("filterbulk"))
@needs("filters.write")
async def cmd_filterbulk(msg: Message):
    """‎/filterbulk <מילה>‎ — ואז פשוט שולחים את כל ההודעות ברצף."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "bulk.usage", cmd="/filterbulk"))
        return
    trigger = parts[1].strip().lower()
    if trigger not in filters.triggers(msg.chat.id):
        # הדק חדש נוצר כאן ועכשיו, ריק, כדי שאפשר יהיה למלא אותו
        filters.add(msg.chat.id, trigger, "", allow_empty=True)
    await _bulk_start(msg, "filter", trigger)


@dp.message(Command("cmdbulk"))
@needs("customcmd.write")
async def cmd_cmdbulk(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "bulk.usage", cmd="/cmdbulk"))
        return
    name = customcmd.normalize(parts[1])
    if cmds.get(msg.chat.id, name) is None:
        c, err = cmds.set(msg.chat.id, name, "", by=msg.from_user.id,
                          allow_empty=True)
        if err:
            await reply(msg, T(msg, err, name=tpl.esc(name),
                               max=customcmd.MAX_PER_CHAT))
            return
    await _bulk_start(msg, "cmd", name)


@dp.message(Command("done"))
async def cmd_done(msg: Message):
    """סיום האיסוף. מראה כמה הודעות ההדק מחזיר עכשיו."""
    touch(msg)
    if msg.from_user is None:
        return
    got = _bulk_get(msg.chat.id, msg.from_user.id)
    _bulk.pop((msg.chat.id, msg.from_user.id), None)
    if got is None:
        await reply(msg, T(msg, "bulk.none"))
        return
    kind, trigger = got
    # ההודעה "הראשונה" קיימת רק אם להדק יש תוכן משלו. הדק שנבנה
    # כולו במצב איסוף נוצר ריק, וספירה שמוסיפה לו אחת משקרת למנהל.
    n = filters.item_count(msg.chat.id, trigger, kind)
    if kind == "cmd":
        c = cmds.get(msg.chat.id, trigger)
        own = bool(c and ((c.content or "").strip() or c.media_id))
    else:
        fh = filters.check(msg.chat.id, trigger)
        own = bool(fh and ((fh.content or "").strip() or fh.media_id))
    await reply(msg, T(msg, "bulk.done", trigger=trigger, n=n + int(own)))


@dp.message(Command("cancel"))
async def cmd_cancel(msg: Message):
    touch(msg)
    if msg.from_user is None:
        return
    await reply(msg, T(msg, "bulk.canceled"
                       if _bulk.pop((msg.chat.id, msg.from_user.id), None)
                       else "bulk.none"))


@dp.message(Command("filteradd"))
@needs("filters.write")
async def cmd_filteradd(msg: Message):
    """‎/filteradd יוטיוב‎ בתשובה להודעה — מצרף אותה לתשובה של ההדק.

    כך "יוטיוב" יכול להחזיר קובץ, הסבר ותמונה — שלוש הודעות, בסדר
    שבו המנהל שמר אותן."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "filter.add_usage"))
        return
    trigger = parts[1].lower()
    if trigger not in filters.triggers(msg.chat.id):
        await reply(msg, T(msg, "filter.missing", trigger=trigger))
        return
    content, media_id, media_kind = _content_of(
        msg, parts[2] if len(parts) > 2 else "")
    if content.strip() and await _bad_html(msg, content):
        return
    if filters.item_count(msg.chat.id, trigger) >= FILTER_ITEMS_MAX:
        await reply(msg, T(msg, "filter.too_many", n=FILTER_ITEMS_MAX))
        return
    if not filters.add_item(msg.chat.id, trigger, content,
                            media_id=media_id or "",
                            media_kind=media_kind or ""):
        await reply(msg, T(msg, "filter.add_usage"))
        return
    audit.log(msg.chat.id, "filter.add", actor_id=msg.from_user.id,
              after=f"{trigger}+", severity="info")
    await reply(msg, T(msg, "filter.added_item", trigger=trigger,
                       n=filters.item_count(msg.chat.id, trigger) + 1))


@dp.message(Command("filteritems"))
@needs("filters.write")
async def cmd_filteritems(msg: Message):
    """כמה הודעות ההדק מחזיר, ואיך לאפס את הנוספות."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "filter.items_usage"))
        return
    trigger = parts[1].lower()
    if len(parts) > 2 and parts[2].strip().lower() in ("clear", "נקה"):
        n = filters.clear_items(msg.chat.id, trigger)
        await reply(msg, T(msg, "filter.items_cleared", n=n))
        return
    await reply(msg, T(msg, "filter.items", trigger=trigger,
                       n=filters.item_count(msg.chat.id, trigger) + 1))


@dp.message(Command("stop"))
@needs("filters.write")
async def cmd_stop(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "filter.stop_usage", cmd=typed(msg)))
        return
    n = filters.remove(msg.chat.id, parts[1])
    await reply(msg, T(msg, "filter.removed") if n else T(msg, "filter.none"))


@dp.message(Command("filters"))
@needs("settings.read")
async def cmd_filters(msg: Message):
    touch(msg)
    trg = filters.triggers(msg.chat.id)
    await reply(msg, T(msg, "filter.list",
                       list="\n".join(f"• <code>{t}</code>" for t in trg))
                if trg else T(msg, "filter.none"))


@dp.message(Command("addblock", "addblocklist"))
@needs("blocklist.write")
async def cmd_addblock(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "block.usage"))
        return
    # "/addblock regex: ^..." — קידומת בוחרת סוג התאמה
    raw, kind = parts[1], "word"
    for pre in ("regex:", "domain:", "substring:"):
        if raw.lower().startswith(pre):
            kind, raw = pre[:-1], raw[len(pre):].strip()
            break
    if not blocks.add(msg.chat.id, raw, kind):
        await reply(msg, T(msg, "block.bad_regex" if kind == "regex"
                           else "block.usage"))
        return
    audit.log(msg.chat.id, "blocklist.add", actor_id=msg.from_user.id,
              after=f"{kind}:{raw}", severity="medium")
    await reply(msg, T(msg, "block.added", pattern=raw))


@dp.message(Command("rmblock", "rmblocklist"))
@needs("blocklist.write")
async def cmd_rmblock(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "block.rm_usage", cmd=typed(msg)))
        return
    n = blocks.remove(msg.chat.id, parts[1])
    await reply(msg, T(msg, "block.removed") if n else T(msg, "block.none"))


@dp.message(Command("blocklist"))
@needs("settings.read")
async def cmd_blocklist(msg: Message):
    touch(msg)
    rows = blocks.all(msg.chat.id)
    if not rows:
        await reply(msg, T(msg, "block.none"))
        return
    await reply(msg, T(msg, "block.list", list="\n".join(
        f"• <code>{r['pattern']}</code> ({r['kind']})" for r in rows)))


@dp.message(Command("here"))
@needs("settings.write")
async def cmd_here(msg: Message):
    """"שלח את זה בנושא שאתה רוצה" — ומשם יוצאות ההכרזות.

    זה הפתרון לקבוצה שמחולקת לנושאים: במקום שננחש לאן שייכת הודעת
    סגירה, המנהל אומר לנו. פקודה אחת, במקום שבו הוא רוצה אותה,
    ואנחנו עונים שקלטנו — כך הוא גם רואה מיד שזה נתפס."""
    touch(msg)
    lg = lang_of(msg)
    thread = _thread_of(msg)
    if thread is None and not await _is_forum(msg.chat.id):
        # קבוצה רגילה: אין נושאים, ואין מה לבחור.
        await reply(msg, T(msg, "topic.plain"))
        return
    db.set(msg.chat.id, TOPIC_KEY, str(thread or GENERAL_THREAD),
           msg.from_user.id)
    audit.log(msg.chat.id, "topic.set", actor_id=msg.from_user.id,
              after=str(thread or GENERAL_THREAD), severity="info")
    # התשובה יוצאת **כאן**, בנושא שנבחר: זו ההוכחה שזה עבד.
    await send(msg.chat.id, i18n.t("topic.saved", lg),
               thread_id=thread)


@dp.message(Command("announce"))
async def cmd_announce(msg: Message):
    """שידור לכל מי שאי פעם פתח את הבוט. בעל הבוט בלבד.

    בצ'אט הפרטי ולא בקבוצה: זו פעולה על **כל** המשתמשים, ואין לה
    שום קשר לקבוצה מסוימת. שתי מדרגות בכוונה — ‎/announce טקסט‎
    מראה תצוגה מקדימה וכמה יקבלו, ו-‎/announce send‎ שולח. שידור
    לאלף אנשים אינו פעולה שעושים בטעות בלחיצה אחת."""
    touch(msg)
    if msg.from_user is None or not is_owner(msg.from_user.id):
        return                      # לא בעלים — אין פקודה כזאת
    if msg.chat.type != ChatType.PRIVATE:
        await reply(msg, T(msg, "ann.private_only"))
        return
    lg = lang_of(msg)
    body = (msg.text or "").split(maxsplit=1)
    rest = body[1].strip() if len(body) > 1 else ""
    total = db.one("SELECT COUNT(*) c FROM users WHERE is_bot=0")
    n = total["c"] if total else 0

    if rest.lower() == "send":
        draft = db.get(0, "announce_draft", "") or ""
        if not draft:
            await send(msg.chat.id, i18n.t("ann.nothing", lg), is_group=False)
            return
        await send(msg.chat.id, i18n.t("ann.started", lg, n=n),
                   is_group=False)
        got, bad = await _owner_broadcast(draft)
        db.set(0, "announce_draft", "")
        audit.log(0, "owner.announce", actor_id=msg.from_user.id,
                  after=f"{got}/{n}", severity="high")
        await send(msg.chat.id, i18n.t("ann.done", lg, got=got, bad=bad),
                   is_group=False)
        return

    if not rest:
        await send(msg.chat.id, i18n.t("ann.usage", lg, n=n), is_group=False)
        return

    db.set(0, "announce_draft", rest)
    await send(msg.chat.id, i18n.t("ann.preview", lg, n=n), is_group=False)
    await send(msg.chat.id, rest, is_group=False)


# ── ערוץ יומן ─────────────────────────────────────────────────────────────
#
# לרוז יש את זה ולנו לא היה: ערוץ שבו רואים כל פעולה שנעשתה
# בקבוצה, בזמן אמת. היומן אצלנו נשמר במסד ונצפה דרך הפאנל —
# וזה טוב לחקירה, אבל חסר למי שרוצה לראות דברים קורים.
#
# **מה לא נשלח לשם:** הודעות של אנשים. היומן אומר *מה נעשה*,
# לא *מה נכתב*. ערוץ שמשכפל את הקבוצה הוא ציתות, לא יומן.
LOG_KEY = "log_channel"
LOG_MIN = "log_min"              # רמת חומרה מינימלית


async def _to_log(chat_id: int, text: str, severity: str = "info") -> None:
    """שולח שורת יומן לערוץ של הקבוצה, אם הוגדר אחד.

    כישלון אינו מפיל כלום: ערוץ שנמחק או שהבוט הוסר ממנו לא אמור
    לשבור אכיפה. הוא נרשם, וההגדרה נשארת — כדי שלא נאבד אותה על
    תקלה חולפת."""
    target = _int(db.get(chat_id, LOG_KEY, "0"), 0)
    if not target:
        return
    order = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
    floor = db.get(chat_id, LOG_MIN, "low")
    if order.get(severity, 0) < order.get(floor, 1):
        return
    try:
        await bot.send_message(target, text, message_thread_id=None)
    except TelegramAPIError as e:
        log.info("ערוץ היומן של %s דחה הודעה: %s", chat_id, e)


# קוד חד-פעמי שממתין להיות מודבק בערוץ. ‎{קוד: (קבוצה, מתי)}‎.
_log_codes: dict[str, tuple[int, float]] = {}
LOG_CODE_TTL = 600.0


@dp.message(Command("setlog"))
@needs("settings.write")
async def cmd_setlog(msg: Message):
    """מחבר ערוץ יומן בשני צעדים, ושניהם מוכיחים משהו.

    הפקודה כאן נותנת קוד; הדבקתו **בערוץ** היא מה שמקשר. כך אנחנו
    יודעים שני דברים שאי אפשר לדעת אחרת: שלאדם יש גישה גם לקבוצה
    וגם לערוץ, ושהבוט באמת יכול לכתוב שם. הגדרה שמתקבלת בקבוצה
    ונכשלת בערוץ היא בדיוק סוג התקלה שמתגלה שבוע אחר כך, כשמישהו
    שואל למה היומן ריק."""
    touch(msg)
    code = f"RK-{secrets.token_hex(3).upper()}"
    now = time.time()
    for k, (_c, when) in list(_log_codes.items()):
        if now - when > LOG_CODE_TTL:
            _log_codes.pop(k, None)
    _log_codes[code] = (msg.chat.id, now)
    await reply(msg, T(msg, "log.code", code=code))


@dp.channel_post()
async def on_channel_post(post: Message):
    """קוד שהודבק בערוץ — מחבר אותו לקבוצה שביקשה.

    הודעת ערוץ אינה נושאת שולח, ולכן אי אפשר לבדוק כאן הרשאות.
    מה שמחליף אותן הוא הקוד עצמו: הוא נוצר רק בתוך הקבוצה, על
    ידי מי שמורשה לשנות הגדרות, והוא פג אחרי עשר דקות."""
    code = (post.text or "").strip().upper()
    got = _log_codes.pop(code, None)
    if got is None:
        return
    chat_id, when = got
    if time.time() - when > LOG_CODE_TTL:
        return
    db.set(chat_id, LOG_KEY, str(post.chat.id))
    audit.log(chat_id, "log.set", actor_kind="system",
              after=str(post.chat.id), severity="medium")
    lg = lang.for_chat(chat_id)
    with contextlib.suppress(TelegramAPIError):
        await bot.send_message(post.chat.id, i18n.t("log.linked", lg))
    with contextlib.suppress(TelegramAPIError):
        await bot.send_message(chat_id, i18n.t("log.linked_group", lg))


@dp.message(Command("unsetlog"))
@needs("settings.write")
async def cmd_unsetlog(msg: Message):
    touch(msg)
    db.set(msg.chat.id, LOG_KEY, "0", msg.from_user.id)
    audit.log(msg.chat.id, "log.unset", actor_id=msg.from_user.id,
              severity="medium")
    await reply(msg, T(msg, "log.off"))


@dp.message(Command("log"))
@needs("settings.read")
async def cmd_log(msg: Message):
    """מצב ערוץ היומן, ומה הסף שלו."""
    touch(msg)
    target = _int(db.get(msg.chat.id, LOG_KEY, "0"), 0)
    if not target:
        await reply(msg, T(msg, "log.none"))
        return
    await reply(msg, T(msg, "log.state", chat=str(target),
                       level=db.get(msg.chat.id, LOG_MIN, "low")))


@dp.message(Command("rules"))
async def cmd_rules(msg: Message):
    touch(msg)
    txt = db.get(msg.chat.id, RULES_KEY, "") or ""
    await reply(msg, tpl.render(txt, _ctx(msg)) if txt.strip()
                else T(msg, "rules.none"))


@dp.message(Command("setrules"))
@needs("rules.write")
async def cmd_setrules(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    body, _, _ = _content_of(msg, parts[1] if len(parts) > 1 else "")
    if not body.strip():
        await reply(msg, T(msg, "rules.usage"))
        return
    if await _bad_html(msg, body):
        return
    db.set(msg.chat.id, RULES_KEY, body, msg.from_user.id)
    audit.log(msg.chat.id, "rules.write", actor_id=msg.from_user.id,
              severity="medium")
    await reply(msg, T(msg, "rules.set"))


async def _greet_cmd(msg: Message, key: str, cmd: str):
    parts = (msg.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if arg.lower() in ("off", "0", "no"):
        db.set(msg.chat.id, key, "", msg.from_user.id)
        await reply(msg, T(msg, "greet.off"))
        return
    if not arg and not msg.reply_to_message:
        cur = db.get(msg.chat.id, key, "") or ""
        # כפתור אחד שמגדיר נוסח מוכן. אדם שרוצה ברכה לא צריך ללמוד
        # תחביר של מציינֵי מקום כדי לקבל אחת — הוא צריך ברכה.
        which = "welcome" if key == WELCOME_KEY else "goodbye"
        rows = [[(T(msg, "greet.use_default"), panel.cb(msg.chat.id, "gset",
                                                        which))]]
        if cur:
            rows[0].append((T(msg, "greet.turn_off"),
                            panel.cb(msg.chat.id, "goff", which)))
        sc = panel.Screen("", rows)
        await reply(msg, (tpl.render(cur, _ctx(msg)) if cur else "")
                    + ("\n\n" if cur else "")
                    + T(msg, "greet.usage", cmd=cmd,
                        vars=", ".join("{" + v + "}" for v in tpl.VARIABLES)),
                    markup=kb(sc))
        return
    body, _, _ = _content_of(msg, arg)
    if await _bad_html(msg, body):
        return
    db.set(msg.chat.id, key, body, msg.from_user.id)
    await reply(msg, T(msg, "greet.set"))


@dp.message(Command("welcome"))
@needs("welcome.write")
async def cmd_welcome(msg: Message):
    touch(msg); await _greet_cmd(msg, WELCOME_KEY, "/welcome")


@dp.message(Command("goodbye"))
@needs("welcome.write")
async def cmd_goodbye(msg: Message):
    touch(msg); await _greet_cmd(msg, GOODBYE_KEY, "/goodbye")


@dp.message(Command("report"))
async def cmd_report(msg: Message):
    """דיווח מחבר הקבוצה. לא דורש הרשאה — זו כל הנקודה."""
    touch(msg)
    if msg.chat.type not in GROUP_TYPES:
        await reply(msg, T(msg, "err.group_only"))
        return
    if db.get(msg.chat.id, "reports", "1") != "1":
        await reply(msg, T(msg, "report.off"))
        return
    src = msg.reply_to_message
    if src is None or src.from_user is None:
        await reply(msg, T(msg, "report.need_reply"))
        return
    reason = " ".join((msg.text or "").split()[1:])
    audit.log(msg.chat.id, "user.report", actor_id=msg.from_user.id,
              target_id=src.from_user.id, reason=reason, severity="medium")
    r, is_new = rpt.add(msg.chat.id, msg.from_user.id, src.from_user.id,
                        msg_id=src.message_id, reason=reason)
    if not is_new:
        # דיווח שמצטרף לדיווח פתוח אינו התראה נוספת. חמש התראות זהות
        # בפרטי מסתירות את כל השאר, והמונה ממילא נראה ב-/reportlist.
        await reply(msg, T(msg, "report.merged", n=r.count))
        return
    admins = await sync_admins(msg.chat.id)
    alert = T(msg, "report.alert",
              reporter=tpl.mention(msg.from_user.id, _name(msg)),
              target=tpl.mention(src.from_user.id,
                                 src.from_user.first_name or "?"),
              reason=tpl.esc(reason))
    markup = _report_buttons(msg.chat.id, r.id, lang_of(msg))
    for uid in list(admins)[:10]:
        await send(uid, alert, is_group=False, markup=markup)
    await reply(msg, T(msg, "report.sent"))


def _report_buttons(chat_id: int, rid: int, lg: str) -> InlineKeyboardMarkup:
    """שני כפתורים על ההתראה בפרטי — טיפול בלחיצה אחת.

    מנהל שקיבל התראה בשלוש בלילה לא יחזור לקבוצה כדי להקליד ‎/resolve‎.
    ‎callback_data‎ נושא את מזהה הקבוצה, כי ההתראה נשלחת בפרטי ואין דרך
    אחרת לדעת על איזו קבוצה מדובר."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=i18n.t("report.btn_close", lg),
                             callback_data=f"r:{chat_id}:{rid}:ok"),
        InlineKeyboardButton(text=i18n.t("report.btn_drop", lg),
                             callback_data=f"r:{chat_id}:{rid}:no"),
    ]])


@dp.message(Command("reportlist"))
@needs("reports.handle")
async def cmd_reportlist(msg: Message):
    touch(msg)
    open_ = rpt.list(msg.chat.id, limit=20)
    if not open_:
        await reply(msg, T(msg, "report.none"))
        return
    rows = []
    for r in open_:
        row = T(msg, "report.row", id=r.id, target=_named(msg, r.target_id),
                n=r.count,
                reason=tpl.esc(r.reason) or T(msg, "report.nothing"))
        # מדווח שכל דיווחיו הסגורים נדחו הוא עצמו בעיה, ומנהל שרואה
        # דיווח חדש ממנו צריך לדעת את זה לפני שהוא פועל. ‎0.5‎ פירושו
        # "אין די נתונים" ולכן אינו מסומן.
        vs = rpt.voters(r.id)
        if vs and all(rpt.reporter_credibility(msg.chat.id, v) == 0.0
                      for v in vs):
            row += "\n" + T(msg, "report.weak_reporter")
        rows.append(row)
    c = rpt.counts(msg.chat.id)
    await reply(msg, T(msg, "report.list", n=c["open"],
                       list="\n\n".join(rows))
                + "\n\n" + T(msg, "report.tally", open=c["open"],
                             handled=c["handled"], dismissed=c["dismissed"]))


async def _close_report(msg: Message, cmd: str, drop: bool):
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
        await reply(msg, T(msg, "report.usage", cmd=cmd))
        return
    rid = int(parts[1].lstrip("#"))
    note = parts[2] if len(parts) > 2 else ""
    fn = rpt.dismiss if drop else rpt.resolve
    r = fn(msg.chat.id, rid, msg.from_user.id, note)
    if r is None:
        # או שאין דיווח כזה, או שמנהל אחר הספיק לסגור אותו. בשני
        # המקרים אין מה לעשות, ובשניהם חשוב לא לדרוס את מי שטיפל.
        await reply(msg, T(msg, "report.notfound"))
        return
    audit.log(msg.chat.id, "report.dismissed" if drop else "report.resolved",
              actor_id=msg.from_user.id, target_id=r.target_id,
              reason=note or None, after=str(rid), severity="low")
    await reply(msg, T(msg, "report.dropped" if drop else "report.closed",
                       id=rid))


@dp.message(Command("resolve"))
@needs("reports.handle")
async def cmd_resolve(msg: Message):
    touch(msg); await _close_report(msg, "/resolve", drop=False)


@dp.message(Command("dismiss"))
@needs("reports.handle")
async def cmd_dismiss(msg: Message):
    touch(msg); await _close_report(msg, "/dismiss", drop=True)


@dp.message(Command("reopen"))
@needs("reports.handle")
async def cmd_reopen(msg: Message):
    """פתיחה מחדש של דיווח שנסגר.

    בלי זה סגירה היא בלתי הפיכה: מנהל שלחץ "דיווח שווא" בטעות — או
    שגילה אחר כך שהדיווח היה נכון — נשאר בלי שום דרך להחזיר אותו,
    והדיווח נעלם מהרשימה לתמיד."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].lstrip("#").split()[0].isdigit():
        await reply(msg, T(msg, "report.usage", cmd="/reopen"))
        return
    rid = int(parts[1].lstrip("#").split()[0])
    r = rpt.reopen(msg.chat.id, rid)
    if r is None:
        # או שאין דיווח כזה, או שהוא **כבר** פתוח. בשני המקרים אין מה
        # לעשות, ושתיהן אותה תשובה מבחינת המנהל.
        await reply(msg, T(msg, "report.notfound"))
        return
    audit.log(msg.chat.id, "report.reopened", actor_id=msg.from_user.id,
              target_id=r.target_id, after=str(rid), severity="low")
    await reply(msg, T(msg, "report.reopened", id=rid))


@dp.callback_query(F.data.startswith("r:"))
async def on_report_button(q: CallbackQuery):
    parts = (q.data or "").split(":")
    if len(parts) != 4:
        return
    _, cid, rid, what = parts
    try:
        chat_id, rid = int(cid), int(rid)
    except ValueError:
        return
    lg = lang.for_chat(chat_id)
    # ההרשאה נבדקת בלחיצה ולא בשליחה: מי שהודח מהניהול לא יטפל
    # בדיווחים דרך התראה שנשארה פתוחה אצלו בפרטי.
    if not perms.check(chat_id, q.from_user.id, "reports.handle"):
        await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
        return
    drop = what == "no"
    fn = rpt.dismiss if drop else rpt.resolve
    r = fn(chat_id, rid, q.from_user.id)
    if r is None:
        await q.answer(i18n.t("report.notfound", lg), show_alert=True)
        return
    audit.log(chat_id, "report.dismissed" if drop else "report.resolved",
              actor_id=q.from_user.id, target_id=r.target_id,
              after=str(rid), source="button", severity="low")
    done = i18n.t("report.dropped" if drop else "report.closed", lg, id=rid)
    body = getattr(q.message, "html_text", None) or (q.message.text or "")
    with contextlib.suppress(TelegramAPIError):
        await q.message.edit_text(body + "\n\n" + done)
    await q.answer(i18n.t("saved", lg))


# ── פקודות שהקבוצה מגדירה ──────────────────────────────────────────────────
@dp.message(Command("addcmd"))
@needs("customcmd.write")
async def cmd_addcmd(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "cc.usage"))
        return
    body, mid, kind = _content_of(msg, parts[2] if len(parts) > 2 else "")
    if await _bad_html(msg, body):
        return
    c, err = cmds.set(msg.chat.id, parts[1], body, by=msg.from_user.id,
                      media_id=mid, media_kind=kind)
    if err:
        await reply(msg, T(msg, err,
                           name=tpl.esc(customcmd.normalize(parts[1])),
                           max=(customcmd.CONTENT_MAX if err == "cc.too_long"
                                else customcmd.MAX_PER_CHAT)))
        return
    audit.log(msg.chat.id, "customcmd.set", actor_id=msg.from_user.id,
              after=c.name, severity="low")
    await reply(msg, T(msg, "cc.saved", name=c.name))


@dp.message(Command("cmdadd"))
@needs("customcmd.write")
async def cmd_cmdadd(msg: Message):
    """‎/cmdadd <שם>‎ בתשובה להודעה — מצרף אותה לתשובת הפקודה.

    אותו דבר בדיוק כמו ‎/filteradd‎, רק שההדק הוא פקודה ולא מילה.
    מנהל שהגדיר ‎/סרטים‎ שיחזיר קובץ, תמונה והסבר מקבל שלוש הודעות."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "cc.add_usage"))
        return
    name = customcmd.normalize(parts[1])
    if cmds.get(msg.chat.id, name) is None:
        await reply(msg, T(msg, "cc.missing", name=tpl.esc(name)))
        return
    body, mid, kind = _content_of(msg, parts[2] if len(parts) > 2 else "")
    if body.strip() and await _bad_html(msg, body):
        return
    if filters.item_count(msg.chat.id, name, "cmd") >= FILTER_ITEMS_MAX:
        await reply(msg, T(msg, "filter.too_many", n=FILTER_ITEMS_MAX))
        return
    if not filters.add_item(msg.chat.id, name, body, media_id=mid or "",
                            media_kind=kind or "", kind="cmd"):
        await reply(msg, T(msg, "cc.add_usage"))
        return
    audit.log(msg.chat.id, "customcmd.set", actor_id=msg.from_user.id,
              after=f"{name}+", severity="low")
    await reply(msg, T(msg, "cc.added_item", name=name,
                       n=filters.item_count(msg.chat.id, name, "cmd") + 1))


@dp.message(Command("cmditems"))
@needs("customcmd.write")
async def cmd_cmditems(msg: Message):
    """כמה הודעות הפקודה מחזירה, ואיפוס הנוספות."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await reply(msg, T(msg, "cc.items_usage"))
        return
    name = customcmd.normalize(parts[1])
    if len(parts) > 2 and parts[2].strip().lower() in ("clear", "נקה"):
        n = filters.clear_items(msg.chat.id, name, "cmd")
        await reply(msg, T(msg, "filter.items_cleared", n=n))
        return
    await reply(msg, T(msg, "cc.items", name=name,
                       n=filters.item_count(msg.chat.id, name, "cmd") + 1))


@dp.message(Command("delcmd"))
@needs("customcmd.write")
async def cmd_delcmd(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "cc.del_usage", cmd=typed(msg)))
        return
    name = customcmd.normalize(parts[1])
    if not cmds.delete(msg.chat.id, name):
        await reply(msg, T(msg, "cc.missing", name=tpl.esc(name)))
        return
    audit.log(msg.chat.id, "customcmd.delete", actor_id=msg.from_user.id,
              before=name, severity="low")
    filters.clear_items(msg.chat.id, name, "cmd")
    await reply(msg, T(msg, "cc.deleted", name=tpl.esc(name)))


@dp.message(Command("cmds"))
async def cmd_cmds(msg: Message):
    """רשימת הפקודות של הקבוצה. פתוחה לכולם — פקודה שאף אחד לא יודע
    שקיימת אינה פקודה."""
    touch(msg)
    if msg.chat.type not in GROUP_TYPES:
        await reply(msg, T(msg, "err.group_only"))
        return
    await sync_admins(msg.chat.id)
    admin = bool(perms.check(msg.chat.id, msg.from_user.id, "settings.read"))
    rows = [c for c in cmds.list(msg.chat.id) if admin or not c.admin_only]
    if not rows:
        await reply(msg, T(msg, "cc.none"))
        return
    mark = T(msg, "cc.admin_only")
    await reply(msg, T(msg, "cc.list", list="\n".join(
        f"• <code>/{c.name}</code>"
        + (f" <i>{mark}</i>" if c.admin_only else "")
        for c in rows)))


@dp.message(Command("info"))
@needs("settings.read")
async def cmd_info(msg: Message):
    touch(msg)
    t = _target_of(msg) or msg.from_user.id
    r = db.one("""SELECT m.role, m.msg_count, m.joined_at, u.first_name,
                         u.username
                  FROM members m LEFT JOIN users u ON u.user_id=m.user_id
                  WHERE m.chat_id=? AND m.user_id=?""", (msg.chat.id, t))
    joined = (time.strftime("%d/%m/%Y", time.localtime(r["joined_at"]))
              if r and r["joined_at"] else "—")
    await reply(msg, T(msg, "info.card",
                       name=tpl.esc((r["first_name"] if r else "") or t),
                       id=t, role=(r["role"] if r else "member"),
                       msgs=(r["msg_count"] if r else 0),
                       warns=mod.warn_count(msg.chat.id, t), joined=joined))


# ── אותות: מה שכל מזהה אומר על הודעה, בלי להחליט בעצמו ────────────────
def collect_signals(msg: Message, text: str) -> list[policy.Signal]:
    """כל המזהים מדווחים. אף אחד מהם לא מחליט — זה תפקיד ה-Policy.

    המשקלים כאן הם ברירת מחדל שמרנית: נעילה שהמנהל הגדיר במפורש
    שוקלת יותר מחשד התנהגותי, כי היא **כלל** ולא ניחוש."""
    out: list[policy.Signal] = []
    hit = locks.check(msg.chat.id, _describe(msg))
    if hit:
        out.append(policy.Signal("lock", hit.lock, 0.8))
    m = blocks.check(msg.chat.id, text) if text else None
    if m:
        # ניסיון עקיפה שוקל יותר מהפרה ישירה: מי שפיזר אותיות ידע
        out.append(policy.Signal("blocklist", m.kind,
                                 0.95 if m.evaded else 0.75,
                                 "עקיפה" if m.evaded else m.pattern[:24]))
    fh = filters.check(msg.chat.id, text) if text else None
    if fh and fh.action not in ("reply", "delete_reply"):
        out.append(policy.Signal("filter", fh.trigger[:24], 0.5))
    u = msg.from_user
    if u:
        w = mod.warn_count(msg.chat.id, u.id)
        if w:
            out.append(policy.Signal("reputation", "warnings",
                                     min(0.15 * w, 0.6), str(w)))
        r = db.one("SELECT joined_at FROM members WHERE chat_id=? AND user_id=?",
                   (msg.chat.id, u.id))
        if r and r["joined_at"] and time.time() - r["joined_at"] < 300:
            out.append(policy.Signal("account", "just_joined", 0.35))
        rs = rep.signal(msg.chat.id, u.id)
        if rs and rs.weight > 0:
            out.append(rs)
    if text:
        out.extend(linksec.inspect(
            text, allowed=allow.values(msg.chat.id, "domain")))
    return out


@dp.message(Command("policy"))
@needs("settings.write")
async def cmd_policy(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "policy.current",
                           rules=policy.format_rules(
                               policy.rules_for(db, msg.chat.id))))
        return
    arg = parts[1].strip()
    if arg.lower() in ("reset", "default"):
        db.unset(msg.chat.id, "policy_rules")
        await reply(msg, T(msg, "policy.reset"))
        return
    rules = policy.parse_rules(arg)
    if not rules:
        await reply(msg, T(msg, "policy.bad"))
        return
    db.set(msg.chat.id, "policy_rules", policy.format_rules(rules),
           msg.from_user.id)
    audit.log(msg.chat.id, "policy.write", actor_id=msg.from_user.id,
              after=policy.format_rules(rules), severity="high")
    await reply(msg, T(msg, "policy.set", rules=policy.format_rules(rules)))


@dp.message(Command("simulate"))
@needs("settings.read")
async def cmd_simulate(msg: Message):
    """מה היה קורה להודעה הזאת. בלי לעשות לה כלום.

    מדיניות אבטחה שמופעלת בלי לראות מה היא עושה היא הדרך המהירה
    ביותר לחסום חצי קבוצה בטעות."""
    touch(msg)
    src = msg.reply_to_message
    if src is None:
        await reply(msg, T(msg, "sim.usage"))
        return
    text = src.text or src.caption or ""
    sigs = collect_signals(src, text)
    res = policy.simulate(sigs, policy.rules_for(db, msg.chat.id))
    if not sigs:
        await reply(msg, T(msg, "sim.none"))
        return
    lines = "\n".join(T(msg, "sim.signal", source=s["source"], kind=s["kind"],
                        weight=int(s["weight"] * 100),
                        detail=f" · {tpl.esc(s['detail'])}" if s["detail"] else "")
                      for s in res["signals"])
    dur = f" ({res['duration']}s)" if res["duration"] else ""
    await reply(msg, T(msg, "sim.result", risk=int(res["risk"] * 100),
                       action=res["action"], dur=dur, signals=lines))


@dp.message(Command("ai"))
@needs("settings.write")
async def cmd_ai(msg: Message):
    """הדלקה וכיבוי של ניתוח התוכן, עם אמירה מפורשת מה נשלח החוצה."""
    touch(msg)
    arg = ((msg.text or "").split() + [""])[1].lower()
    cur = db.get(msg.chat.id, "ai", "1") == "1"
    if arg == "on":
        if not ai.pools:
            await reply(msg, T(msg, "ai.no_keys"))
            return
        db.set(msg.chat.id, "ai", "1", msg.from_user.id)
        audit.log(msg.chat.id, "settings.write", actor_id=msg.from_user.id,
                  after="ai=1", severity="high")
        await reply(msg, T(msg, "ai.on_set", state=T(msg, "on"))
                    + "\n\n" + T(msg, "ai.privacy"))
        return
    if arg == "off":
        db.set(msg.chat.id, "ai", "0", msg.from_user.id)
        await reply(msg, T(msg, "ai.on_set", state=T(msg, "off")))
        return
    st = brain.stats()
    await reply(msg, T(msg, "ai.on_set", state=T(msg, "on" if cur else "off"))
                + "\n" + T(msg, "ai.stats", calls=st["calls"],
                           failures=st["failures"], size=st["cache"]["size"],
                           hit_rate=st["cache"]["hit_rate"])
                + "\n\n" + T(msg, "ai.privacy"))


@dp.message(Command("aivision"))
@needs("settings.write")
async def cmd_aivision(msg: Message):
    """בדיקת תמונות. מתג נפרד מ-‎/ai‎ בכוונה: מה שיוצא החוצה שונה.

    ניתוח טקסט שולח טקסט; בדיקת תמונות שולחת **תמונה שמישהו העלה**.
    מתג אחד לשניהם היה גורר החוצה תמונות של אנשים בלי שמישהו הסכים
    לזה במפורש."""
    touch(msg)
    arg = ((msg.text or "").split() + [""])[1].lower()
    cur = db.get(msg.chat.id, "aivision", "1") == "1"
    if arg == "on":
        if not brain.can_see:
            await reply(msg, T(msg, "vision.no_keys"))
            return
        db.set(msg.chat.id, "aivision", "1", msg.from_user.id)
        audit.log(msg.chat.id, "settings.write", actor_id=msg.from_user.id,
                  after="aivision=1", severity="high")
        await reply(msg, T(msg, "vision.state", state=T(msg, "on"))
                    + "\n\n" + T(msg, "vision.privacy"))
        return
    if arg == "off":
        db.set(msg.chat.id, "aivision", "0", msg.from_user.id)
        audit.log(msg.chat.id, "settings.write", actor_id=msg.from_user.id,
                  after="aivision=0", severity="low")
        await reply(msg, T(msg, "vision.state", state=T(msg, "off")))
        return
    await reply(msg, T(msg, "vision.state", state=T(msg, "on" if cur else "off"))
                + "\n\n" + T(msg, "vision.privacy"))


@dp.message(Command("aivoice"))
@needs("settings.write")
async def cmd_aivoice(msg: Message):
    """בדיקת הקלטות. מתג שלישי, ולא נגרר משני האחרים.

    הקלטה היא הקול של אדם. זה הדבר הרגיש ביותר שהבוט הזה שולח לספק
    חיצוני, ולכן ההסכמה עליו נפרדת גם מזו של התמונות."""
    touch(msg)
    arg = ((msg.text or "").split() + [""])[1].lower()
    cur = db.get(msg.chat.id, "aivoice", "0") == "1"
    if arg == "on":
        if not brain.can_hear:
            await reply(msg, T(msg, "voice.no_keys"))
            return
        db.set(msg.chat.id, "aivoice", "1", msg.from_user.id)
        audit.log(msg.chat.id, "settings.write", actor_id=msg.from_user.id,
                  after="aivoice=1", severity="high")
        await reply(msg, T(msg, "voice.state", state=T(msg, "on"))
                    + "\n\n" + T(msg, "voice.privacy"))
        return
    if arg == "off":
        db.set(msg.chat.id, "aivoice", "0", msg.from_user.id)
        audit.log(msg.chat.id, "settings.write", actor_id=msg.from_user.id,
                  after="aivoice=0", severity="low")
        await reply(msg, T(msg, "voice.state", state=T(msg, "off")))
        return
    await reply(msg, T(msg, "voice.state", state=T(msg, "on" if cur else "off"))
                + "\n\n" + T(msg, "voice.privacy"))


@dp.message(Command("aikeys"))
@needs("settings.read")
async def cmd_aikeys(msg: Message):
    """מצב הבריכה. בלי לחשוף מפתח — רק ארבעה תווים מכל קצה."""
    touch(msg)
    pools = ai.stats()
    if not pools:
        await reply(msg, T(msg, "ai.none"))
        return
    lg = lang_of(msg)
    parts = []
    for p in pools:
        lines = [T(msg, "ai.pool", provider=p["provider"], keys=p["keys"],
                   available=p["available"], cooling=p["cooling"],
                   dead=p["dead"], used=p["used_today"])]
        for k in p["detail"]:
            state = (i18n.t("ai.state_dead", lg) if k["dead"]
                     else i18n.t("ai.state_cool", lg, n=k["cooling_for"])
                     if k["cooling_for"] else i18n.t("ai.state_ok", lg))
            lines.append(T(msg, "ai.key", key=k["key"], used=k["used"],
                           state=state))
        parts.append("\n".join(lines))
    await reply(msg, "\n\n".join(parts)
                + T(msg, "ai.budget", n=ai.budget()))


@dp.message(Command("emergency"))
@needs("emergency.toggle")
async def cmd_emergency(msg: Message):
    touch(msg)
    arg = ((msg.text or "").split() + [""])[1].lower()
    if arg not in ("on", "off"):
        sc = panel.switch_screen(msg.chat.id, "emergency",
                                 emerg.is_on(db, msg.chat.id), lang_of(msg))
        await reply(msg, sc.text, markup=kb(sc))
        return
    want = arg == "on"
    if want:
        if not emerg.enable(db, msg.chat.id, msg.from_user.id):
            await reply(msg, T(msg, "emergency.already"))
            return
        audit.log(msg.chat.id, "emergency.on", actor_id=msg.from_user.id,
                  severity="critical")
        await reply(msg, T(msg, "emergency.on"))
        return
    if not emerg.disable(db, msg.chat.id, msg.from_user.id):
        await reply(msg, T(msg, "emergency.not_on"))
        return
    audit.log(msg.chat.id, "emergency.off", actor_id=msg.from_user.id,
              severity="high")
    await reply(msg, T(msg, "emergency.off"))


@dp.message(Command("captcha"))
@needs("settings.write")
async def cmd_captcha(msg: Message):
    """‎/captcha on|off|button|math|emoji‎."""
    touch(msg)
    arg = ((msg.text or "").split() + [""])[1].lower()
    if arg in ("on", "off"):
        db.set(msg.chat.id, "captcha", "1" if arg == "on" else "0",
               msg.from_user.id)
    elif arg in cap.KINDS:
        db.set(msg.chat.id, "captcha_kind", arg, msg.from_user.id)
        db.set(msg.chat.id, "captcha", "1", msg.from_user.id)
    elif arg:
        await reply(msg, T(msg, "captcha.settings",
                           kind=db.get(msg.chat.id, "captcha_kind", "button"),
                           secs=db.get(msg.chat.id, "captcha_time", "120"),
                           tries=db.get(msg.chat.id, "captcha_tries", "3"),
                           action=db.get(msg.chat.id, "captcha_fail", "kick")))
        return
    await reply(msg, T(msg, "captcha.settings",
                       kind=db.get(msg.chat.id, "captcha_kind", "button"),
                       secs=db.get(msg.chat.id, "captcha_time", "120"),
                       tries=db.get(msg.chat.id, "captcha_tries", "3"),
                       action=db.get(msg.chat.id, "captcha_fail", "kick")))


@dp.message(Command("security"))
@needs("settings.read")
async def cmd_security(msg: Message):
    touch(msg)
    sc = panel.security_screen(msg.chat.id, emerg.status(db, msg.chat.id),
                               _sec_numbers(msg.chat.id), lang_of(msg))
    await reply(msg, sc.text)


@dp.message(Command("delall"))
@needs("chat.purge")
async def cmd_delall(msg: Message):
    """מוחק את ההודעות האחרונות של מי שהשבת עליו.

    טלגרם אינה נותנת "מחק הכול ממשתמש". מה שאפשר הוא לעבור על טווח
    מזהים אחורה ולמחוק את שלו — ולכן הטווח חסום, אחרת זו לולאה של
    אלפי קריאות API על קבוצה אחת."""
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "err.need_reply"))
        return
    start = msg.reply_to_message.message_id
    n = 0
    for mid in range(start, max(start - PURGE_MAX, 0), -1):
        try:
            await bot.delete_message(msg.chat.id, mid)
            n += 1
        except TelegramAPIError:
            continue
    audit.log(msg.chat.id, "chat.purge_user", actor_id=msg.from_user.id,
              target_id=t, after=n, severity="high")
    await send(msg.chat.id, T(msg, "purge.by_user", n=n,
                              name=tpl.esc(_name(msg))), clean_after=10,
               thread_id=_thread_of(msg))



# ── וריאנטים שקטים ומוחקים ────────────────────────────────────────────────
# Rose נותנת לכל פעולה שלוש צורות, וזה לא קישוט: בקבוצה גדולה הודעת
# "X נחסם" היא רעש, ולפעמים ההודעה שבגללה חסמו צריכה להיעלם איתו.
async def _mod_variant(msg: Message, kind: str, *, silent: bool = False,
                       purge: bool = False):
    if purge and msg.reply_to_message:
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id,
                                     msg.reply_to_message.message_id)
    target = _target_of(msg)
    if target is None:
        await reply(msg, T(msg, "target.usage"))
        return
    args = [a for a in (msg.text or "").split()[1:]
            if not a.startswith("@") and not a.lstrip("-").isdigit()]
    dur = _parse_duration(args[0]) if args else None
    reason = " ".join(args[1:] if dur else args) or ""
    okay = await apply_action(msg.chat.id, target, kind, dur, reason,
                              msg.from_user.id, "command")
    _schedule_delete(msg.chat.id, msg.message_id, 1)
    if silent:
        return
    if not okay:
        await reply(msg, T(msg, "err.failed"))
        return
    lbl = T(msg, {"mute": "act.muted", "ban": "act.banned",
                  "kick": "act.kicked"}[kind])
    await reply(msg, f"{_named(msg, target)} — {lbl}."
                + (T(msg, "act.reason", reason=tpl.esc(reason)) if reason else ""))


def _variant(name: str, kind: str, perm: str, **kw):
    @dp.message(Command(name))
    @needs(perm)
    async def handler(msg: Message, _k=kind, _kw=kw):
        touch(msg)
        await _mod_variant(msg, _k, **_kw)
    handler.__name__ = f"cmd_{name}"
    return handler


# שש וריאציות שנבדלות בשני דגלים. כתיבתן ידנית הייתה 120 שורות שבהן
# ההבדל היחיד הוא מילה אחת — וזה בדיוק המקום שבו אחת מהן נשכחת.
MOD_VARIANTS = (
    ("sban", "ban", "user.ban", {"silent": True}),
    ("dban", "ban", "user.ban", {"purge": True}),
    ("smute", "mute", "user.mute", {"silent": True}),
    ("dmute", "mute", "user.mute", {"purge": True}),
    ("skick", "kick", "user.kick", {"silent": True}),
    ("dkick", "kick", "user.kick", {"purge": True}),
)
for _n, _k, _p, _o in MOD_VARIANTS:
    _variant(_n, _k, _p, **_o)


# ── אזהרות ────────────────────────────────────────────────────────────────
@dp.message(Command("resetwarns"))
@needs("user.unwarn")
async def cmd_resetwarns(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    n = mod.reset_warns(msg.chat.id, t, msg.from_user.id)
    await reply(msg, T(msg, "warns.reset", name=_named(msg, t), n=n))


@dp.message(Command("warnings"))
@needs("user.warn")
async def cmd_warnings(msg: Message):
    touch(msg)
    t = _target_of(msg) or msg.from_user.id
    rows = db.q("""SELECT reason, ts, by_id FROM warnings
                   WHERE chat_id=? AND user_id=? AND revoked_at IS NULL
                   ORDER BY ts DESC LIMIT 10""", (msg.chat.id, t))
    if not rows:
        await reply(msg, T(msg, "warns.history_none", name=_named(msg, t)))
        return
    lines = "\n".join(
        f"• <code>{time.strftime('%d/%m %H:%M', time.localtime(r['ts']))}</code> "
        f"{tpl.esc(r['reason'] or '—')}" for r in rows)
    await reply(msg, T(msg, "warns.history", name=_named(msg, t), list=lines))


@dp.message(Command("warnlimit", "setwarnlimit"))
@needs("settings.write")
async def cmd_warnlimit(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "warns.limit_usage"))
        return
    raw = "" if parts[1].strip().lower() in ("off", "none") else parts[1].strip()
    if raw and not parse_policy(raw):
        await reply(msg, T(msg, "warns.limit_usage"))
        return
    db.set(msg.chat.id, "warn_policy", raw, msg.from_user.id)
    await reply(msg, T(msg, "warns.limit_set"))


# ── מנהלים ────────────────────────────────────────────────────────────────
@dp.message(Command("promote"))
@needs("roles.assign")
async def cmd_promote(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    try:
        await bot.promote_chat_member(
            msg.chat.id, t, can_delete_messages=True,
            can_restrict_members=True, can_pin_messages=True,
            can_invite_users=True, can_manage_video_chats=True)
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    perms.set_role(msg.chat.id, t, "admin")
    _admin_cache.pop(msg.chat.id, None)
    audit.log(msg.chat.id, "admin.promote", actor_id=msg.from_user.id,
              target_id=t, severity="high")
    await reply(msg, T(msg, "admin.promoted", name=_named(msg, t)))


@dp.message(Command("demote"))
@needs("roles.assign")
async def cmd_demote(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    try:
        await bot.promote_chat_member(
            msg.chat.id, t, can_delete_messages=False,
            can_restrict_members=False, can_pin_messages=False,
            can_invite_users=False, can_manage_video_chats=False,
            can_promote_members=False, can_change_info=False)
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    perms.set_role(msg.chat.id, t, "member")
    _admin_cache.pop(msg.chat.id, None)
    audit.log(msg.chat.id, "admin.demote", actor_id=msg.from_user.id,
              target_id=t, severity="high")
    await reply(msg, T(msg, "admin.demoted", name=_named(msg, t)))


@dp.message(Command("adminlist"))
async def cmd_adminlist(msg: Message):
    touch(msg)
    if msg.chat.type not in GROUP_TYPES:
        await reply(msg, T(msg, "err.group_only"))
        return
    admins = await sync_admins(msg.chat.id, force=True)
    lines = "\n".join(f"• {_named(msg, u)}"
                      + (" 👑" if r == "owner" else "")
                      for u, r in admins.items())
    await reply(msg, T(msg, "admin.list", list=lines or "—"))


@dp.message(Command("roles"))
@needs("settings.read")
async def cmd_roles(msg: Message):
    touch(msg)
    rows = db.q("""SELECT user_id, role FROM members
                   WHERE chat_id=? AND role!='member' ORDER BY role""",
                (msg.chat.id,))
    lines = "\n".join(f"• {_named(msg, r['user_id'])} — {r['role']}"
                      for r in rows)
    await reply(msg, T(msg, "roles.list", list=lines or "—"))


# ── הקבוצה עצמה ───────────────────────────────────────────────────────────
@dp.message(Command("link"))
@needs("settings.read")
async def cmd_link(msg: Message):
    touch(msg)
    try:
        link = await bot.export_chat_invite_link(msg.chat.id)
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    await reply(msg, T(msg, "chat.link", link=link))


@dp.message(Command("settitle"))
@needs("settings.write")
async def cmd_settitle(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "set.usage", cmd="/settitle",
                           cur=tpl.esc(msg.chat.title or "")))
        return
    try:
        await bot.set_chat_title(msg.chat.id, parts[1][:128])
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    audit.log(msg.chat.id, "chat.title", actor_id=msg.from_user.id,
              before=msg.chat.title, after=parts[1][:128], severity="medium")
    await reply(msg, T(msg, "chat.title_set"))


@dp.message(Command("setdesc"))
@needs("settings.write")
async def cmd_setdesc(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    try:
        await bot.set_chat_description(msg.chat.id,
                                       parts[1][:255] if len(parts) > 1 else "")
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    await reply(msg, T(msg, "chat.desc_set"))


@dp.message(Command("pinned"))
async def cmd_pinned(msg: Message):
    touch(msg)
    try:
        chat = await bot.get_chat(msg.chat.id)
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    pin = getattr(chat, "pinned_message", None)
    if pin is None:
        await reply(msg, T(msg, "chat.no_pinned"))
        return
    with contextlib.suppress(TelegramAPIError):
        await bot.forward_message(msg.chat.id, msg.chat.id, pin.message_id)


# ── מתגי הגדרות ───────────────────────────────────────────────────────────
async def _toggle(msg: Message, key: str, cmd: str, default: str = "1"):
    """‎on‎/‎off‎ מפורש — או מסך עם שני כפתורים.

    **הפקודה לעולם אינה מחליפה מצב בעיוורון.** קודם ‎/lockdown‎ ריק
    החליף, ומנהל שלא זכר איפה הוא עומד לחץ פעמיים וחזר לאותו מקום —
    ונראה היה ש"פקודת הכיבוי לא נלחצה". עכשיו: רואים מצב, לוחצים."""
    arg = ((msg.text or "").split() + [""])[1].lower()
    cur = db.get(msg.chat.id, key, default) == "1"
    if arg in ("on", "off"):
        lg = lang_of(msg)
        await _set_switch(msg.chat.id, key, arg == "on", msg.from_user.id)
        gap = _switch_gap(msg.chat.id, key, lg) if arg == "on" else ""
        state = i18n.t("settings.on" if arg == "on" else "settings.off", lg)
        await reply(msg, T(msg, "sw.set", what=_switch_label(key, lg),
                           state=state)
                    + (("\n\n" + gap) if gap else ""))
        return
    sc = panel.switch_screen(msg.chat.id, key, cur, lang_of(msg))
    await reply(msg, sc.text, markup=kb(sc))


def _switch_label(key: str, lg: str) -> str:
    """השם שהאדם רואה למתג, ולא המפתח שבמסד.

    ‎"autoclean = 45"‎ אינו משפט שמישהו אומר. הפאנל ממילא מחזיק תווית
    לכל מתג, ולכן אין סיבה שהאישור ידבר בשפת הטבלה."""
    return panel.switch_label(key, lg)


def _switch_gap(chat_id: int, key: str, lg: str) -> str:
    """מתג שדלוק אבל אין לו תוכן — ולכן לא יקרה כלום.

    זה הפגם שגרם ל"הפעלתי הודעת כניסה ולא קרה כלום": המתג אומר "דלוק",
    אין נוסח, והבוט שותק בצדק. מתג שאין לו מה להפעיל חייב לומר את זה
    ברגע ההפעלה — לא ב-‎/diag‎ שבוע אחר כך."""
    pairs = {"welcome_on": (WELCOME_KEY, "/welcome"),
             "goodbye_on": (GOODBYE_KEY, "/goodbye")}
    if key not in pairs:
        return ""
    content_key, cmd = pairs[key]
    if (db.get(chat_id, content_key, "") or "").strip():
        return ""
    return i18n.t("sw.no_content", lg, cmd=cmd)


async def _set_switch(chat_id: int, key: str, on: bool,
                      by: Optional[int]) -> bool:
    """הנקודה היחידה שמשנה מתג. גם הפקודה וגם הכפתור עוברים דרכה.

    מתגים שיש להם תופעת לוואי מול טלגרם — השבתת קבוצה — מבוצעים כאן
    ולא רק נשמרים, אחרת ההגדרה והמציאות מתפצלות."""
    before = db.get(chat_id, key, panel.SWITCH_DEFAULT.get(key, "0")) == "1"
    if key == "lockdown":
        if not await set_lockdown(chat_id, on, by):
            return False
    elif key == "emergency":
        (emerg.enable if on else emerg.disable)(db, chat_id, by)
    else:
        db.set(chat_id, key, "1" if on else "0", by)
    audit.log(chat_id, "settings.write", actor_id=by,
              before=f"{key}={int(before)}", after=f"{key}={int(on)}",
              source="command", severity="medium")
    return True


async def _number(msg: Message, key: str, cmd: str, default: str,
                  lo: int, hi: int):
    parts = (msg.text or "").split()
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        await reply(msg, T(msg, "set.usage", cmd=cmd,
                           cur=db.get(msg.chat.id, key, default)))
        return
    val = max(lo, min(hi, int(parts[1])))
    db.set(msg.chat.id, key, str(val), msg.from_user.id)
    await reply(msg, T(msg, "sw.set", what=_switch_label(key, lang_of(msg)),
                       state=val))


@dp.message(Command("settings"))
@needs("settings.read")
async def cmd_settings(msg: Message):
    """כל המתגים במסך אחד. זה מה שפותר את "מה דלוק ומה כבוי"."""
    touch(msg)
    sc = panel.switches_screen(msg.chat.id, _switch_values(msg.chat.id),
                               lang_of(msg))
    await reply(msg, sc.text, markup=kb(sc))


def _switch_values(chat_id: int) -> dict:
    return {k: db.get(chat_id, k, d) for k, d, _ in panel.SWITCHES}


@dp.message(Command("antiraid"))
@needs("settings.write")
async def cmd_antiraid(msg: Message):
    touch(msg); await _toggle(msg, "antiraid", "/antiraid")


@dp.message(Command("reports"))
@needs("settings.write")
async def cmd_reports(msg: Message):
    touch(msg); await _toggle(msg, "reports", "/reports")


@dp.message(Command("adminpriv"))
@needs("settings.write")
async def cmd_adminpriv(msg: Message):
    """תשובות ניהול בפרטי או בקבוצה.

    דלוק כברירת מחדל. מי שמעדיף לראות את התשובות בקבוצה — למשל כדי
    שכל צוות הניהול יראה מה נעשה — מכבה, והתשובות חוזרות לקבוצה עם
    הניקוי האוטומטי."""
    touch(msg); await _toggle(msg, "adminpriv", "/adminpriv")


@dp.message(Command("silent"))
@needs("settings.write")
async def cmd_silent(msg: Message):
    touch(msg); await _toggle(msg, "silent", "/silent")


@dp.message(Command("cleanservice"))
@needs("settings.write")
async def cmd_cleanservice(msg: Message):
    touch(msg); await _toggle(msg, "cleanservice", "/cleanservice", "0")


@dp.message(Command("setflood"))
@needs("settings.write")
async def cmd_setflood(msg: Message):
    """‎/setflood 0‎ מכבה. אין פקודה נפרדת לכיבוי, כי סף אפס **הוא** כיבוי."""
    touch(msg)
    parts = (msg.text or "").split()
    if len(parts) > 1 and parts[1].lower() == "off":
        db.set(msg.chat.id, "flood", "0", msg.from_user.id)
        await reply(msg, T(msg, "flood.off"))
        return
    if len(parts) > 1 and parts[1].isdigit():
        db.set(msg.chat.id, "flood", "1", msg.from_user.id)
    await _number(msg, "flood_rate", "/setflood", str(AF_RATE), 0, 100)


@dp.message(Command("floodaction"))
@needs("settings.write")
async def cmd_floodaction(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    valid = ("delete", "warn", "mute", "kick", "ban")
    if len(parts) < 2 or parts[1].lower() not in valid:
        await reply(msg, T(msg, "set.usage", cmd="/floodaction " + "|".join(valid),
                           cur=db.get(msg.chat.id, "flood_action", "warn")))
        return
    db.set(msg.chat.id, "flood_action", parts[1].lower(), msg.from_user.id)
    await reply(msg, T(msg, "set.done", key="flood_action", value=parts[1].lower()))


@dp.message(Command("setclean"))
@needs("settings.write")
async def cmd_setclean(msg: Message):
    touch(msg); await _number(msg, "autoclean", "/setclean", "30", 0, 3600)


# ── החרגות ────────────────────────────────────────────────────────────────
def _allow_arg(msg: Message) -> tuple[Optional[str], str]:
    t = _target_of(msg)
    if t is not None:
        return "user", str(t)
    for tok in (msg.text or "").split()[1:]:
        if "." in tok:
            return "domain", tok
    return None, ""


@dp.message(Command("allow"))
@needs("settings.write")
async def cmd_allow(msg: Message):
    touch(msg)
    scope, value = _allow_arg(msg)
    if scope is None or not allow.add(msg.chat.id, scope, value):
        await reply(msg, T(msg, "allow.usage", cmd=typed(msg)))
        return
    audit.log(msg.chat.id, "allowlist.add", actor_id=msg.from_user.id,
              after=f"{scope}:{value}", severity="medium")
    await reply(msg, T(msg, "allow.added", value=tpl.esc(value)))


@dp.message(Command("unallow", "rmallowlist"))
@needs("settings.write")
async def cmd_unallow(msg: Message):
    touch(msg)
    scope, value = _allow_arg(msg)
    n = allow.remove(msg.chat.id, scope, value) if scope else 0
    await reply(msg, T(msg, "allow.removed") if n else T(msg, "allow.none"))


@dp.message(Command("allowlist"))
@needs("settings.read")
async def cmd_allowlist(msg: Message):
    touch(msg)
    rows = allow.all(msg.chat.id)
    if not rows:
        await reply(msg, T(msg, "allow.none"))
        return
    await reply(msg, T(msg, "allow.list", list="\n".join(
        f"• {sc}: <code>{tpl.esc(v)}</code>" for sc, v in rows)))


# ── מידע ──────────────────────────────────────────────────────────────────
@dp.message(Command("stats"))
@needs("settings.read")
async def cmd_stats(msg: Message):
    touch(msg)
    c = msg.chat.id
    day, week = time.time() - 86400, time.time() - 7 * 86400

    def n(sql, args):
        return (db.one(sql, args) or {"c": 0})["c"]
    await reply(msg, T(msg, "stats.card", chat=tpl.esc(msg.chat.title or ""),
        members=n("SELECT COUNT(*) c FROM members WHERE chat_id=?", (c,)),
        msgs=n("SELECT COALESCE(SUM(msg_count),0) c FROM members WHERE chat_id=?", (c,)),
        active=n("SELECT COUNT(*) c FROM members WHERE chat_id=? AND last_msg>?", (c, day)),
        today=n("SELECT COUNT(*) c FROM audit_log WHERE chat_id=? AND ts>?", (c, day)),
        week=n("SELECT COUNT(*) c FROM audit_log WHERE chat_id=? AND ts>?", (c, week)),
        warns=n("""SELECT COUNT(*) c FROM warnings WHERE chat_id=?
                   AND revoked_at IS NULL""", (c,)),
        locks=len(locks.get_all(c))))


@dp.message(Command("actions"))
@needs("audit.read")
async def cmd_actions(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    rows = audit.for_user(msg.chat.id, t)[:10]
    if not rows:
        await reply(msg, T(msg, "actions.none", name=_named(msg, t)))
        return
    await reply(msg, T(msg, "actions.title", name=_named(msg, t), list="\n".join(
        f"<code>{time.strftime('%d/%m %H:%M', time.localtime(r['ts']))}</code> "
        f"{r['action']}" for r in rows)))


@dp.message(Command("locktypes"))
async def cmd_locktypes(msg: Message):
    touch(msg)
    lg = lang_of(msg)
    by: dict[str, list[str]] = {}
    for key, grp in LOCK_TYPES.items():
        by.setdefault(grp, []).append(f"<code>{key}</code>")
    await reply(msg, T(msg, "locktypes.list", list="\n".join(
        f"<b>{i18n.t('group.' + g, lg)}</b>\n" + ", ".join(v)
        for g, v in by.items())))


@dp.message(Command("vars"))
async def cmd_vars(msg: Message):
    touch(msg)
    await reply(msg, T(msg, "vars.help",
                       list=" ".join("<code>{" + v + "}</code>"
                                     for v in tpl.VARIABLES)))


# ── ייצוא וייבוא ──────────────────────────────────────────────────────────
IMPORT_MAX = 256 * 1024


@dp.message(Command("export"))
@needs("chat.export")
async def cmd_export(msg: Message):
    touch(msg)
    data = backup.export(db, msg.chat.id)
    raw = backup.dumps(db, msg.chat.id).encode()
    audit.log(msg.chat.id, "chat.export", actor_id=msg.from_user.id,
              severity="high")
    counts = T(msg, "export.counts", **backup.counts(data))
    sent = await _dm_document(
        msg.from_user.id,
        BufferedInputFile(raw, filename=f"groupos-{msg.chat.id}.json"),
        T(msg, "export.done", n=counts))
    await reply(msg, T(msg, "export.done", n=counts) if sent
                else T(msg, "err.dm_blocked"))


@dp.message(Command("import"))
@needs("chat.import")
async def cmd_import(msg: Message):
    touch(msg)
    doc = msg.reply_to_message.document if msg.reply_to_message else None
    if doc is None:
        await reply(msg, T(msg, "import.usage"))
        return
    if (doc.file_size or 0) > IMPORT_MAX:
        await reply(msg, T(msg, "import.too_big"))
        return
    try:
        buf = await bot.download(doc)
        data = backup.parse(buf.read().decode("utf-8", "replace"))
    except backup.ImportError_ as e:
        await reply(msg, T(msg, "import." + str(e)))
        return
    except (TelegramAPIError, UnicodeError, AttributeError):
        await reply(msg, T(msg, "err.failed"))
        return
    replace = "replace" in (msg.text or "").lower()
    got = backup.apply(db, msg.chat.id, data, msg.from_user.id, replace=replace)
    audit.log(msg.chat.id, "chat.import", actor_id=msg.from_user.id,
              after=str(got), severity="critical")
    await reply(msg, T(msg, "import.done", n=T(msg, "export.counts", **got)))



# ── תזמון ─────────────────────────────────────────────────────────────────
def _when(ts: float) -> str:
    return time.strftime("%d/%m %H:%M", time.localtime(ts))


@dp.message(Command("schedule"))
@needs("schedule.write")
async def cmd_schedule(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "sched.usage"))
        return
    # הניסוח הוא 1–3 מילים; מה שאחריהן הוא ההודעה
    words = parts[1].split()
    spec = body = None
    for take in (3, 2, 1):
        if len(words) > take and schedmod.parse_spec(" ".join(words[:take])):
            spec, body = " ".join(words[:take]), " ".join(words[take:])
            break
    if spec is None:
        await reply(msg, T(msg, "sched.usage"))
        return
    if len(sched.all(msg.chat.id)) >= schedmod.MAX_PER_CHAT:
        await reply(msg, T(msg, "sched.full", n=schedmod.MAX_PER_CHAT))
        return
    if await _bad_html(msg, body):
        return
    sid = sched.add(msg.chat.id, spec, body, by=msg.from_user.id)
    if sid is None:
        await reply(msg, T(msg, "sched.usage"))
        return
    row = next(r for r in sched.all(msg.chat.id) if r["id"] == sid)
    audit.log(msg.chat.id, "schedule.add", actor_id=msg.from_user.id,
              after=spec, severity="medium")
    await reply(msg, T(msg, "sched.added", spec=row["spec"],
                       when=_when(row["next_run"])))


@dp.message(Command("scheduled"))
@needs("settings.read")
async def cmd_scheduled(msg: Message):
    touch(msg)
    rows = sched.all(msg.chat.id)
    if not rows:
        await reply(msg, T(msg, "sched.none"))
        return
    await reply(msg, T(msg, "sched.list", list="\n".join(
        T(msg, "sched.row", id=r["id"], spec=r["spec"],
          when=_when(r["next_run"]),
          preview=tpl.esc(r["content"][:60])) for r in rows)))


@dp.message(Command("unschedule"))
@needs("schedule.write")
async def cmd_unschedule(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
        await reply(msg, T(msg, "sched.un_usage", cmd=typed(msg)))
        return
    n = sched.remove(msg.chat.id, int(parts[1].lstrip("#")))
    await reply(msg, T(msg, "sched.removed") if n else T(msg, "sched.missing"))


# ── שבת, חגים ושעות פתיחה ─────────────────────────────────────────────────
# שתי תכונות, מנגנון אחד: משהו מחליט שהקבוצה צריכה להיות סגורה, ושכבה
# אחת מבצעת. הפרדה כזו היא מה שמונע את המצב שבו נעילת שבת ולוח השעות
# נלחמים זה בזה — אחד נועל בשמונה בערב והשני פותח בשמונה וחצי.
AUTOLOCK_KEY = "autolock_by"        # מי נעל: ‎shab‎ · ‎hours‎ · ריק


def _tz_of(chat_id: int, now: Optional[float] = None) -> int:
    """ההיסט של הקבוצה בדקות, לפי אזור הזמן שלה.

    זה היה באג שקט ומכוער: ברירת המחדל הייתה ‎tz_offset=0‎, כלומר
    UTC, ואיש מעולם לא מילא אותה. קבוצה בישראל שקבעה סגירה באחת
    בלילה נסגרה בשלוש — ובדיקה בשעה אחת פשוט "לא עשתה כלום".

    ‎tz‎ הוא שם IANA ולא מספר, כי מספר שובר שעון קיץ פעמיים בשנה."""
    name = (db.get(chat_id, "tz", "") or "").strip()
    off = grouphours.zone_offset(name, now) if name else None
    if off is not None:
        return off
    return _int(db.get(chat_id, "tz_offset", "0"), 0)


def _guess_zone(chat_id: int, lang_code: str, by: Optional[int]) -> str:
    """ניחוש אזור זמן לפי השפה שנבחרה, אם עוד לא נקבע אחד.

    קבוצה שלא קבעה אזור זמן עובדת ב-UTC, וזה נכשל בשקט: הלוח
    פשוט לא סוגר בשעה שנבחרה. ניחוש לפי השפה נכון ברוב המקרים,
    הוא לא דורס בחירה קיימת, ואפשר להחליף אותו בכפתור."""
    if (db.get(chat_id, "tz", "") or "").strip():
        return ""
    zone = grouphours.LANG_TZ.get(i18n.normalize(lang_code), "")
    if not zone:
        return ""
    db.set(chat_id, "tz", zone, by)
    return zone


def _local_now(chat_id: int) -> str:
    """השעה אצל הקבוצה, כפי שהבוט רואה אותה. זה מה שהופך תקלת אזור
    זמן מ"לא עובד" ל"רגע, השעון שלו מראה משהו אחר"."""
    off = _tz_of(chat_id)
    lt = time.gmtime(time.time() + off * 60)
    sign = "+" if off >= 0 else "−"
    return (f"{lt.tm_hour:02d}:{lt.tm_min:02d} (UTC{sign}"
            f"{abs(off) // 60}{':%02d' % (abs(off) % 60) if off % 60 else ''})")


# הערים שמופיעות בלוח שבהודעה. ברירת מחדל: ארבע הגדולות, כי זה מה
# שרוב הקבוצות רוצות לראות — ולא רק העיר שלפיה הקבוצה ננעלת.
DEFAULT_SHAB_CITIES = ("jerusalem", "haifa", "telaviv", "beersheva")


def _shab_cities(chat_id: int, main: str = "") -> list[str]:
    """הערים ללוח, לפי ההגדרה. העיר שלפיה נועלים תמיד ראשונה.

    הגדרה ריקה אינה "בלי ערים" אלא "ברירת המחדל": קבוצה שמעולם לא
    נגעה בזה צריכה לקבל לוח שימושי ולא הודעה בלי שעות."""
    raw = (db.get(chat_id, "shabbat_cities", "") or "").strip()
    keys = [k.strip() for k in raw.split(",") if k.strip() in zmanim.CITIES]
    if not keys:
        keys = list(DEFAULT_SHAB_CITIES)
    if main and main in zmanim.CITIES:
        keys = [main] + [k for k in keys if k != main]
    return keys[:8]


def _shab_cfg(chat_id: int) -> dict:
    lg = lang.for_chat(chat_id)
    city = db.get(chat_id, "shabbat_city", zmanim.DEFAULT_CITY)
    if city not in zmanim.CITIES:
        city = zmanim.DEFAULT_CITY
    return {
        "on": db.get(chat_id, "shabbat", "0") == "1",
        "city": city,
        "cities": _shab_cities(chat_id, city),
        "city_name": zmanim.city_name(city, lg),
        "before": _int(db.get(chat_id, "shabbat_before", ""),
                       zmanim.DEFAULT_BEFORE),
        "after": _int(db.get(chat_id, "shabbat_after", ""),
                      zmanim.DEFAULT_AFTER),
        "notice": _int(db.get(chat_id, "shabbat_notice", ""),
                       zmanim.DEFAULT_NOTICE),
    }


async def _shab_windows(chat_id: int, cfg: Optional[dict] = None) -> list:
    c = cfg or _shab_cfg(chat_id)
    return await zman.windows(c["city"], before=c["before"], after=c["after"])


async def _shab_text(chat_id: int, which: str, w, lg: str,
                     cfg: Optional[dict] = None) -> str:
    """ההודעה כפי שתישלח. תבנית של הקבוצה אם יש, אחרת המתורגמת.

    זה מה שמאפשר "תצוגה מקדימה": אותה פונקציה בדיוק מרכיבה את מה
    שיישלח ביום שישי ואת מה שהמנהל רואה עכשיו."""
    c = cfg or _shab_cfg(chat_id)
    raw = (db.get(chat_id, f"shabbat_msg_{which}", "") or "").strip()
    if not raw:
        raw = i18n.t(f"shab.msg_{which}", lg)
    rows = []
    if "{times}" in raw:
        rows = await zman.city_rows(c.get("cities") or [], lang=lg)
    return zmanim.fill(raw, w, city=c["city_name"], lang=lg, rows=rows)


async def _shab_panel(chat_id: int, *, force: bool = False) -> dict:
    """ההגדרות עם השבת הקרובה, לתצוגה. כישלון רשת מחזיר בלי ה'קרובה'.

    כשהתכונה כבויה אין משיכה מהרשת אלא אם ביקשו במפורש (תצוגה
    מקדימה). אחרת ‎/shabbat‎ בקבוצה שלא מעוניינת בכלל הייתה יוצאת
    החוצה ומחכה לתשובה — פקודה שנתקעת, בלי שאיש ביקש דבר."""
    cfg = _shab_cfg(chat_id)
    if not (cfg["on"] or force):
        return cfg
    wins = await _shab_windows(chat_id, cfg)
    nxt = zmanim.next_window(wins, time.time()) or zmanim.current(wins, time.time())
    if nxt is not None:
        lg = lang.for_chat(chat_id)
        cfg["next"] = (zmanim.date(nxt.candles, nxt.tz) + " "
                       + zmanim.clock(nxt.candles, nxt.tz) + " – "
                       + zmanim.clock(nxt.havdalah, nxt.tz))
        cfg["window"] = nxt
    return cfg


async def _auto_lock(chat_id: int, close: bool, owner: str, text: str,
                     field: str = "") -> None:
    """נועל או פותח — ורושם מי עשה זאת.

    הבעלות היא העיקר: קבוצה שמנהל השבית ידנית לא תיפתח ביום ראשון
    בבוקר רק מפני שלוח השעות חושב שהגיע הזמן. אוטומט פותח רק מה
    שאוטומט סגר."""
    if not await set_lockdown(chat_id, close, None):
        # **לא בשקט.** נעילה שנכשלה היא בדיוק המקרה שבו אין לאיש
        # שום רמז: בקבוצה לא נכתב דבר, ביומן יש שורה שאיש לא קורא,
        # והמנהל רואה רק קבוצה שלא נסגרה. פעם ב-6 שעות, כדי שסבב
        # של כל דקה לא יהפוך להצפה.
        now_ts = time.time()
        if now_ts - _lock_warned.get(chat_id, 0.0) > LOCK_WARN_EVERY:
            _lock_warned[chat_id] = now_ts
            await _report_lock_failure(chat_id, close)
        return
    _lock_warned.pop(chat_id, None)
    db.set(chat_id, AUTOLOCK_KEY, owner if close else "")
    audit.log(chat_id, "autolock." + ("on" if close else "off"),
              actor_kind="bot", after=owner, source="automation",
              severity="medium")
    await _ask_for_topic(chat_id)
    if field:
        await _state_message(chat_id, field,
                             dict(panel.STATE_DEFAULTS).get(field, ""),
                             lang.for_chat(chat_id))
    elif text:
        # גם הודעת השבת הולכת לנושא שנבחר: היא על הקבוצה, לא על
        # נושא מסוים.
        _last_send_error.pop(chat_id, None)
        got = await send(chat_id, text, thread_id=await _general_of(chat_id))
        if got is None:
            # **לא נעלם.** הקבוצה ננעלה וההודעה לא יצאה — בלי
            # הדיווח הזה אין שום דרך לדעת שזה קרה, ובוודאי לא למה.
            await _report_send_failure(chat_id)


async def _report_lock_failure(chat_id: int, closing: bool) -> None:
    """אומר למנהלים למה הקבוצה לא נסגרה, במילים ולא בקוד שגיאה.

    ‎setChatPermissions‎ דורש הרשאת הגבלת משתמשים. הסיבה השכיחה
    ביותר אינה תקלה אלא הרשאה שלא ניתנה — ואותה אפשר לנסח בדיוק,
    במקום להשאיר ‎Bad Request‎ באנגלית שאיש לא יודע לקרוא."""
    lg = lang.for_chat(chat_id)
    is_adm, missing = await bot_rights(chat_id)
    why = _last_lock_error.get(chat_id, "")
    if not is_adm:
        text = i18n.t("lockfail.not_admin", lg)
    elif "right.restrict" in missing:
        text = i18n.t("lockfail.no_right", lg)
    else:
        text = i18n.t("lockfail.other", lg, why=tpl.esc(why or "—"))
    head = i18n.t("lockfail.head_close" if closing else "lockfail.head_open",
                  lg, chat=tpl.esc(_title_of(chat_id)))
    await _notify_admins(chat_id, head + "\n\n" + text)


def _title_of(chat_id: int) -> str:
    r = db.one("SELECT title FROM chats WHERE chat_id=?", (chat_id,))
    return (r["title"] if r else "") or str(chat_id)


async def _tick_shabbat(chat_id: int, now: float) -> bool:
    """‎True‎ = השבת מחזיקה את הקבוצה סגורה עכשיו."""
    cfg = _shab_cfg(chat_id)
    if not cfg["on"]:
        return False
    wins = await _shab_windows(chat_id, cfg)
    if not wins:
        # לא הצלחנו להביא זמנים (רשת, שירות הזמנים). אם אנחנו
        # מחזיקים נעילת שבת — ממשיכים להחזיק, אבל **לא לנצח**:
        # שבת ארוכה מ-26 שעות אינה שבת, היא תקלה. בלי הגבול הזה
        # כשל רשת אחד השאיר קבוצה סגורה עד שמישהו שם לב.
        if db.get(chat_id, AUTOLOCK_KEY, "") != "shab":
            return False
        since = _float(db.get(chat_id, "shabbat_locked_at", "0"), 0.0)
        if since and now - since > 26 * 3600:
            log.warning("נעילת שבת ב-%s נתקעה %.0f שעות בלי זמנים — משחרר",
                        chat_id, (now - since) / 3600)
            await _auto_lock(chat_id, False, "", "")
            return False
        return True
    lg = lang.for_chat(chat_id)
    cur = zmanim.current(wins, now)
    owner = db.get(chat_id, AUTOLOCK_KEY, "")
    if cur is not None:
        locked_now = db.get(chat_id, "lockdown", "0") == "1"
        # גם כאן מיישרים מול המצב בפועל ולא רק מול הדגל: קבוצה
        # שנפתחה ידנית באמצע שבת נשארה פתוחה עד צאת השבת.
        if owner != "shab" or not locked_now:
            db.set(chat_id, "shabbat_locked_at", str(int(now)))
            await _auto_lock(chat_id, True, "shab",
                             await _shab_text(chat_id, "lock", cur, lg, cfg))
        return True
    if owner == "shab":
        last = zmanim.next_window(wins, now) or wins[0]
        done = next((w for w in wins if w.open_at <= now), last)
        await _auto_lock(chat_id, False, "shab",
                         await _shab_text(chat_id, "open", done, lg, cfg))
        return False
    # הודעת ההקדמה — פעם אחת לכל שבת, לפי חותם הנעילה עצמו
    nxt = zmanim.next_window(wins, now)
    if nxt is not None and cfg["notice"] > 0:
        due = nxt.lock_at - cfg["notice"] * 60
        mark = str(int(nxt.lock_at))
        if due <= now < nxt.lock_at and db.get(chat_id, "shabbat_noticed", "") != mark:
            db.set(chat_id, "shabbat_noticed", mark)
            await send(chat_id, await _shab_text(chat_id, "notice", nxt, lg, cfg))
    return False


async def _tick_hours(chat_id: int, now: float, shabbat_holds: bool) -> None:
    """מיישר בין מה שהלוח אומר לבין מה שהקבוצה **באמת**.

    קודם לכן זה פעל רק על מעבר: "אם אין בעלים — נעל". זה נשבר בכל
    פעם שהמצב בפועל נפרד מהדגל, וזה קורה הרבה — מנהל פתח את הקבוצה
    ידנית באמצע חלון סגור, השירות אותחל באמצע, או קריאה לטלגרם
    נכשלה. הדגל נשאר ‎hours‎, התנאי ‎owner == ""‎ לא התקיים יותר, והלוח
    **לא סגר שוב עד הבוקר**. זה "פתאום הוא לא סוגר".

    עכשיו כל דקה נשאלת שאלה אחת: מה הלוח רוצה, ומה המצב בפועל. אם
    הם נפרדו — מיישרים. כך זה מתאושש מעצמו מכל סטייה, ולא רק מזו
    שחשבנו עליה מראש."""
    raw = db.get(chat_id, "hours", "") or ""
    owner = db.get(chat_id, AUTOLOCK_KEY, "")
    locked_now = db.get(chat_id, "lockdown", "0") == "1"
    if not raw:
        if owner == "hours" and not shabbat_holds:
            await _auto_lock(chat_id, False, "", "")
        return
    # שבת גוברת על הלוח: היא הבעלים, והיא גם זו שתפתח.
    if shabbat_holds:
        return
    want_closed = not grouphours.is_open(raw, now=now,
                                         tz_offset=_tz_of(chat_id))
    if want_closed:
        # נועלים כשאנחנו הבעלים או שאין בעלים — **וגם** כשהדגל כבר
        # שלנו אבל הקבוצה בפועל פתוחה. נעילה ידנית של מנהל אינה
        # שלנו, ואותה לא נוגעים.
        if owner in ("", "hours") and not locked_now:
            await _auto_lock(chat_id, True, "hours", "", field="hclose")
        return
    if owner != "hours":
        return
    if locked_now:
        await _auto_lock(chat_id, False, "", "", field="hopen")
    else:
        # דגל יתום: הקבוצה כבר פתוחה ואנחנו עדיין רשומים כבעלים.
        # ניקוי שקט, בלי הודעת פתיחה על משהו שלא נסגר.
        db.set(chat_id, AUTOLOCK_KEY, "")


async def _keep_running(loop_fn) -> None:
    """מריץ לולאת רקע, ומחזיר אותה לחיים אם היא נפלה.

    לולאה שזרקה חריגה שלא נתפסה פשוט נגמרת. התהליך ממשיך לחיות,
    הבוט עונה להודעות — ורק הנעילה האוטומטית מפסיקה לעבוד, בלי
    שום סימן. זו התקלה הגרועה ביותר כאן, כי היא לא נראית כמו
    תקלה: הכול עובד חוץ מדבר אחד.

    המתנה קצרה בין הניסיונות, שתקלה קבועה לא תהפוך ללולאה חמה."""
    name = getattr(loop_fn, "__name__", "loop")
    while True:
        try:
            await loop_fn()
            log.warning("לולאת %s הסתיימה מעצמה — מפעיל מחדש", name)
        except asyncio.CancelledError:
            raise
        except Exception as e:                               # noqa: BLE001
            log.exception("לולאת %s נפלה (%s) — מפעיל מחדש", name, e)
        await asyncio.sleep(5)


async def autolock_loop():
    """לולאת הסגירה האוטומטית. דקה היא הרזולוציה — ושעה היא המדידה.

    למה לא תזמון מראש לכל קבוצה: זמני השבת זזים בכל שבוע, מנהל משנה
    עיר באמצע, והשירות מתאתחל. סריקה של דקה היא כמה שאילתות מקומיות,
    והיא **מתאוששת מעצמה** מכל אחד מהמקרים האלה בלי מצב שמור."""
    # **סבב ראשון מיד, לפני השינה.**
    #
    # השרת נפל ב-01:00 וחזר ב-03:00. בזמן הזה שבת נכנסה, לוח השעות
    # התחלף, ואולי שניהם. הלולאה ישנה דקה לפני הסבב הראשון, ולכן
    # הקבוצה נשארה במצב הלא נכון עוד דקה — ואם הנפילה קרתה בדיוק
    # ברגע המעבר, היא נשארה כך עד המעבר הבא.
    #
    # הסבב מיישר מול המצב בפועל ולא מול דגל, ולכן "מה פספסנו
    # בזמן שהיינו כבויים" נענה מעצמו: מה שאמור להיות סגור ייסגר,
    # ומה שאמור להיות פתוח ייפתח.
    first = True
    while True:
        if not first:
            await asyncio.sleep(60)
        first = False
        now = time.time()
        try:
            rows = db.q("SELECT chat_id FROM chats WHERE active=1")
        except Exception as e:
            log.warning("שליפת קבוצות לנעילה אוטומטית נכשלה: %s", e)
            continue
        ids = [r["chat_id"] for r in rows if r["chat_id"] < 0]
        await _sweep(ids, now)


# כמה קבוצות נבדקות במקביל, וכמה זמן מותר לכל אחת.
#
# הסריקה רצה קבוצה-אחרי-קבוצה, ולכן **קבוצה אחת איטית עיכבה את
# כולן**: המתנת קצב מטלגרם, בקשת רשת שנתקעה, נעילה שלוקחת זמן.
# זה בדיוק "אתמול נעל שעה אחרי, היום חצי שעה" — עיכוב משתנה, כי
# הוא תלוי במה שקרה לקבוצות שלפניה בתור.
#
# הסף על קבוצה בודדת חשוב לא פחות מהמקביליות: בלעדיו קבוצה אחת
# שתלויה לנצח מקפיאה את הסבב גם כשהוא מקבילי.
SWEEP_PARALLEL = 8
SWEEP_TIMEOUT = 20.0
SWEEP_SLOW = 30.0            # סבב ארוך מזה נרשם, כדי שלא יישאר סמוי


async def _sweep(ids: list[int], now: float) -> None:
    """סבב אחד על כל הקבוצות, במקביל ובזמן חסום."""
    sem = asyncio.Semaphore(SWEEP_PARALLEL)
    started = time.monotonic()

    async def tick(cid: int) -> None:
        holds = await _tick_shabbat(cid, now)
        await _tick_hours(cid, now, holds)

    async def one(cid: int) -> None:
        async with sem:
            try:
                # ‎wait_for‎ ולא ‎asyncio.timeout‎: האחרון קיים רק
                # מפייתון 3.11, והשרת מריץ ישן יותר. שם הוא נזרק
                # כ-‎AttributeError‎ לכל קבוצה, נבלע ב-‎except‎
                # שמתחתיו — ו**שום קבוצה לא הייתה ננעלת**, בלי
                # שום שגיאה גלויה.
                await asyncio.wait_for(tick(cid), SWEEP_TIMEOUT)
            except asyncio.TimeoutError:
                log.warning("נעילה אוטומטית בקבוצה %s עברה %.0f שניות — "
                            "מדלג על הסבב הזה", cid, SWEEP_TIMEOUT)
            except Exception as e:                           # noqa: BLE001
                log.warning("נעילה אוטומטית בקבוצה %s נכשלה: %s", cid, e)

    await asyncio.gather(*(one(c) for c in ids))
    took = time.monotonic() - started
    if took > SWEEP_SLOW:
        log.warning("סבב הנעילה על %d קבוצות ארך %.0f שניות — "
                    "סגירות עלולות לאחר", len(ids), took)


def _group_clock(chat_id: int, ts: float, lg: str) -> str:
    """יום ושעה **אצל הקבוצה**, ולא אצל השרת.

    שעון השרת הוא UTC. הצגת מעבר לפיו נתנה "נסגר ב-23:00" לקבוצה
    שבאמת נסגרת בשתיים בלילה — וזה בדיוק הסוג של פער שגורם למנהל
    לחשוב שהלוח לא נשמר."""
    lt = time.gmtime(ts + _tz_of(chat_id) * 60)
    day = i18n.t(f"day.{grouphours.DAYS[lt.tm_wday]}", lg)
    return f"{day} {lt.tm_hour:02d}:{lt.tm_min:02d}"


async def _resync_all(msg: Message) -> None:
    """סבב על כל הקבוצות, ודיווח על מה שהשתנה בפועל.

    מדווחים על **שינויים** ולא על כולן: רשימה של עשרים שורות "כבר
    תקין" אינה תשובה, היא רעש שמסתיר את השורה האחת שחשובה."""
    back = db.change(
        """UPDATE chats SET active=1 WHERE active=0 AND chat_id<0
           AND chat_id IN (SELECT chat_id FROM settings
                           WHERE key IN ('hours','shabbat')
                             AND value NOT IN ('', '0'))""", ())
    rows = db.q("SELECT chat_id, title FROM chats WHERE active=1 AND chat_id<0")
    titles = {r["chat_id"]: r["title"] or str(r["chat_id"]) for r in rows}
    ids = list(titles)
    was = {c: db.get(c, "lockdown", "0") == "1" for c in ids}
    await _sweep(ids, time.time())
    closed = [titles[c] for c in ids
              if not was[c] and db.get(c, "lockdown", "0") == "1"]
    opened = [titles[c] for c in ids
              if was[c] and db.get(c, "lockdown", "0") != "1"]
    out = [T(msg, "resync.all_head", n=len(ids))]
    if back:
        out.append(T(msg, "resync.all_back", n=back))
    for key, names in (("resync.all_closed", closed),
                       ("resync.all_opened", opened)):
        if names:
            out.append("")
            out.append(T(msg, key, n=len(names)))
            out += [f"• {tpl.esc(t)}" for t in names[:20]]
    if not closed and not opened:
        out.append("")
        out.append(T(msg, "resync.all_same"))
    await reply(msg, "\n".join(out))


@dp.message(Command("resync", "refresh"))
@needs("settings.write", owner_pm=True)
async def cmd_resync(msg: Message):
    """מריץ עכשיו את סבב הסגירה והפתיחה, ואומר מה יצא ממנו.

    הסבב רץ ממילא כל דקה, ולכן רענון אינו נחוץ כדי שהוא יעבוד. הוא
    נחוץ כדי **לראות**: מה הלוח רוצה עכשיו, מה הקבוצה באמת, מי
    מחזיק את הנעילה, ומה השעה אצלה. כשקבוצה לא נסגרה בלילה אין שום
    דרך אחרת לדעת אם הלוח ריק, אם השעון שלה אחר, או אם הקבוצה בכלל
    ירדה מרשימת הסריקה — וזה האחרון הוא שקרה כאן בעבר.

    הוא גם מחזיר אותה לרשימה. תקלה חולפת מול טלגרם הורידה קבוצות,
    ומשם הן הפסיקו להיסגר בלי שום סימן: קבוצה שנסגרת בלילה אין בה
    מי שיכתוב ויחזיר אותה לבד."""
    # **לפני** ‎touch‎: עצם הפקודה הזאת מחזירה את הקבוצה לרשימת
    # הסריקה, ואחריה אי אפשר כבר לדעת שהיא ירדה ממנה — וזה בדיוק
    # הממצא שצריך לדווח עליו, כי הוא ההסבר למה היא לא נסגרה.
    row = db.one("SELECT active FROM chats WHERE chat_id=?", (msg.chat.id,))
    revived = bool(row) and not row["active"]
    touch(msg)
    chat_id = msg.chat.id
    lg = lang_of(msg)
    now = time.time()
    lines = []

    # בפרטי אין לוח שעות לבדוק, אבל יש שאלה אחרת לשאול: מה קרה
    # **בכל** הקבוצות. מי שמנהל רשת לא ייכנס לעשרים קבוצות אחת
    # אחת כדי לגלות איזו מהן לא נסגרה.
    arg = ((msg.text or "").split() + [""])[1].lower()
    if msg.chat.type == ChatType.PRIVATE or arg == "all":
        if not is_owner(msg.from_user.id):
            await reply(msg, T(msg, "resync.group_only"))
            return
        await _resync_all(msg)
        return

    raw = db.get(chat_id, "hours", "") or ""
    shab_on = _shab_cfg(chat_id)["on"]
    if not raw and not shab_on:
        await reply(msg, T(msg, "resync.title",
                           chat=tpl.esc(msg.chat.title or "")) + "\n\n"
                    + T(msg, "resync.none"))
        return

    # 2. המצב לפני, כדי שאפשר יהיה לומר מה השתנה ולא רק מה יש.
    before = db.get(chat_id, "lockdown", "0") == "1"
    holds = await _tick_shabbat(chat_id, now)
    await _tick_hours(chat_id, now, holds)
    after = db.get(chat_id, "lockdown", "0") == "1"
    owner = db.get(chat_id, AUTOLOCK_KEY, "")

    lines.append(T(msg, "resync.clock", now=_local_now(chat_id)))
    if raw:
        # **מה הלוח אומר על היום הזה.** זו השורה שחסרה: לוח מלא
        # שורות שאין בו את היום של עכשיו נראה בדיוק כמו בוט שלא
        # סוגר. "פתוח עכשיו" נכון, ואינו מסביר דבר; "שישי: אין
        # הגדרה" מסביר הכול בשורה אחת.
        dkey, mode, span = grouphours.day_now(raw, now=now,
                                              tz_offset=_tz_of(chat_id))
        dname = i18n.t(f"day.{dkey}", lg)
        if mode == grouphours.OFF:
            lines.append(T(msg, "resync.today_off", day=dname))
        elif mode == grouphours.CLOSED:
            lines.append(T(msg, "resync.today_closed", day=dname))
        else:
            lines.append(T(msg, "resync.today_shut" if mode == grouphours.SHUT
                           else "resync.today_open",
                           day=dname, span=span.replace("-", "–")))
        lines.append(T(msg, "resync.hours_closed" if not grouphours.is_open(
            raw, now=now, tz_offset=_tz_of(chat_id)) else "resync.hours_open"))
        nxt = grouphours.next_change(raw, now=now,
                                     tz_offset=_tz_of(chat_id))
        if nxt:
            when, opening = nxt
            lines.append(T(msg, "resync.next",
                           what=T(msg, "resync.next_open" if opening
                                  else "resync.next_close"),
                           when=_group_clock(chat_id, when, lg)))
    else:
        lines.append(T(msg, "resync.hours_off"))
    lines.append(T(msg, "resync.shab_on" if shab_on else "resync.shab_off"))

    # מה הלוח **רצה**, ולא רק מה יצא. בלי זה "כבר תקין" נאמר גם
    # כשטלגרם סירבה לנעול, וזו התשובה הכי מטעה שיש: הקבוצה פתוחה,
    # הבוט אומר שהכול בסדר, ואין שום רמז שהוא בכלל ניסה.
    wants_closed = holds or (bool(raw) and not grouphours.is_open(
        raw, now=now, tz_offset=_tz_of(chat_id)))
    if wants_closed != after:
        is_adm, missing = await bot_rights(chat_id)
        lines.append(T(msg, "resync.failed_close" if wants_closed
                       else "resync.failed_open"))
        if not is_adm:
            lines.append(T(msg, "lockfail.not_admin"))
        elif "right.restrict" in missing:
            lines.append(T(msg, "lockfail.no_right"))
        else:
            lines.append(T(msg, "lockfail.other",
                           why=tpl.esc(_last_lock_error.get(chat_id, "—"))))
    elif before != after:
        lines.append(T(msg, "resync.closed_now" if after
                       else "resync.opened_now"))
    else:
        lines.append(T(msg, "resync.same",
                       state=T(msg, "resync.is_locked" if after
                               else "resync.is_open")))
    lines.append(T(msg, "resync.owner", who=T(msg, {
        "shab": "resync.by_shab", "hours": "resync.by_hours",
    }.get(owner, "resync.by_manual" if after else "resync.by_none"))))
    if revived:
        lines.append("")
        lines.append(T(msg, "resync.revived"))
    await reply(msg, T(msg, "resync.title",
                       chat=tpl.esc(msg.chat.title or "")) + "\n\n"
                + "\n".join(lines))


# ── הפקודות ───────────────────────────────────────────────────────────────
@dp.message(Command("shabbat"))
@needs("settings.write")
async def cmd_shabbat(msg: Message):
    """‎/shabbat‎ — הכול. בלי ארגומנט: המסך, ועדיף בפרטי."""
    touch(msg)
    lg = lang_of(msg)
    parts = (msg.text or "").split(maxsplit=2)
    sub = parts[1].lower() if len(parts) > 1 else ""
    rest = parts[2].strip() if len(parts) > 2 else ""

    if sub in ("on", "off"):
        db.set(msg.chat.id, "shabbat", "1" if sub == "on" else "0",
               msg.from_user.id)
        if sub == "off" and db.get(msg.chat.id, AUTOLOCK_KEY, "") == "shab":
            await _auto_lock(msg.chat.id, False, "", "")
        await reply(msg, T(msg, "sw.set", what=i18n.t("shab.title", lg),
                           state=i18n.t("on" if sub == "on" else "off", lg)))
        return
    if sub == "city":
        key = rest.lower().replace(" ", "")
        if key not in zmanim.CITIES:
            named = {zmanim.city_name(k, "he"): k for k in zmanim.CITIES}
            key = named.get(rest.strip(), "")
        if not key:
            await reply(msg, i18n.t("shab.city_hint", lg) + "\n"
                        + ", ".join(k for k in zmanim.CITIES))
            return
        db.set(msg.chat.id, "shabbat_city", key, msg.from_user.id)
        await reply(msg, i18n.t("shab.city", lg,
                                city=zmanim.city_name(key, lg)))
        return
    if sub == "cities":
        keys = [k.strip().lower() for k in rest.replace(" ", ",").split(",")]
        keys = [k for k in keys if k in zmanim.CITIES]
        if not keys:
            await reply(msg, i18n.t("shab.cities_hint", lg) + "\n"
                        + ", ".join(zmanim.CITIES))
            return
        db.set(msg.chat.id, "shabbat_cities", ",".join(keys[:8]),
               msg.from_user.id)
        await reply(msg, i18n.t("shab.saved", lg))
        return
    if sub in ("before", "after", "notice") and rest.isdigit():
        db.set(msg.chat.id, f"shabbat_{sub}", str(min(360, int(rest))),
               msg.from_user.id)
        await reply(msg, i18n.t("shab.saved", lg))
        return
    if sub == "msg":
        which, _, body = rest.partition(" ")
        which = which.lower()
        if which not in ("lock", "open", "notice"):
            await reply(msg, i18n.t("shab.usage", lg))
            return
        if await _bad_html(msg, body):
            return
        db.set(msg.chat.id, f"shabbat_msg_{which}", body.strip(),
               msg.from_user.id)
        await reply(msg, i18n.t("shab.saved", lg) + "\n\n"
                    + i18n.t("shab.vars", lg,
                             vars=", ".join("{" + v + "}" for v in zmanim.VARS)))
        return
    if sub == "preview":
        cfg = await _shab_panel(msg.chat.id, force=True)
        w = cfg.get("window")
        if w is None:
            await reply(msg, i18n.t("shab.no_times", lg))
            return
        for which in ("notice", "lock", "open"):
            await reply(msg, await _shab_text(msg.chat.id, which, w, lg, cfg))
        return

    cfg = await _shab_panel(msg.chat.id, force=sub == "status")
    sc = panel.shabbat_screen(msg.chat.id, cfg, lg)
    await reply(msg, sc.text + "\n\n" + i18n.t("shab.usage", lg),
                markup=kb(sc))


@dp.message(Command("hours"))
@needs("settings.write")
async def cmd_hours(msg: Message):
    """‎/hours mon 08:00-23:00‎ · ‎/hours sat closed‎ · ‎/hours clear‎."""
    touch(msg)
    lg = lang_of(msg)
    parts = (msg.text or "").split()
    raw = db.get(msg.chat.id, "hours", "") or ""
    if len(parts) == 2 and parts[1].lower() == "clear":
        db.set(msg.chat.id, "hours", "", msg.from_user.id)
        if db.get(msg.chat.id, AUTOLOCK_KEY, "") == "hours":
            await _auto_lock(msg.chat.id, False, "", "")
        await reply(msg, i18n.t("hours.none", lg))
        return
    if len(parts) >= 3:
        day = parts[1].lower()[:3]
        if day not in grouphours.DAYS:
            await reply(msg, i18n.t("hours.usage", lg))
            return
        new = grouphours.set_day(raw, day, parts[2].lower())
        if new == raw and parts[2].lower() not in ("off",):
            await reply(msg, i18n.t("hours.usage", lg))
            return
        db.set(msg.chat.id, "hours", new, msg.from_user.id)
        audit.log(msg.chat.id, "settings.write", actor_id=msg.from_user.id,
                  before=f"hours={raw}", after=f"hours={new}",
                  source="command", severity="medium")
        raw = new
    sc = _screen_for(msg.chat.id, "hours", "")
    await reply(msg, sc.text + "\n\n" + i18n.t("hours.usage", lg),
                markup=kb(sc))


def _day_label(chat_id: int, day: str, lg: str) -> str:
    """איך נראה היום הזה כרגע, במילים של המשתמש ולא בתחביר הפנימי."""
    cur = grouphours.parse(db.get(chat_id, "hours", "") or "").get(day)
    if cur is None or cur.mode == grouphours.OFF:
        return ""
    if cur.mode == grouphours.CLOSED:
        return i18n.t("hours.closed", lg)
    if cur.mode == grouphours.SHUT:
        return i18n.t("hours.shut_range", lg) + " " + cur.span
    return i18n.t("hours.open_range", lg) + " " + cur.span


def _day_note(chat_id: int, day: str, lg: str) -> str:
    """מה שנבחר ליום הזה, במשפט שלם.

    "סגור בין שעות 03:00-07:00" אינו אומר **איזה** 03:00. מי שחשב
    "הלילה של יום חמישי" הגדיר בפועל את הבוקר שלפניו, וגילה את זה
    רק בלילה שבו הקבוצה לא נסגרה — שבוע אחרי שהגדיר. לכן המסך אומר
    את התוצאה במילים, ולמקרה הזה בדיוק גם מצביע על היום הנכון."""
    cur = grouphours.parse(db.get(chat_id, "hours", "") or "").get(day)
    if cur is None or cur.mode in (grouphours.OFF, grouphours.CLOSED):
        return ""
    a, b = cur.span.split("-")
    name = i18n.t(f"day.{day}", lg)
    shut = cur.mode == grouphours.SHUT
    key = ("hours.when_shut_over" if cur.wraps else "hours.when_shut") if shut \
        else ("hours.when_open_over" if cur.wraps else "hours.when_open")
    out = i18n.t(key, lg, day=name, **{"from": a, "to": b})
    # הרמז רק במקרה שבו באמת טועים: חלון סגירה שנגמר בבוקר ואינו
    # חוצה חצות. בכל שאר הצורות הוא היה הטפה מיותרת.
    if shut and not cur.wraps and cur.close_min <= 12 * 60:
        nxt = grouphours.DAYS[(grouphours.DAYS.index(day) + 1) % 7]
        out += "\n\n" + i18n.t("hours.night_hint", lg, day=name,
                                next=i18n.t(f"day.{nxt}", lg))
    return out


def _save_day_range(chat_id: int, day: str, raw_value: str,
                    by: int) -> bool:
    """טווח שהוקלד ביד. ‎True‎ אם נשמר.

    מקבל גם ‎!08:00-09:00‎ (סגירה) וגם ‎08:00-09:00‎, וגם ‎closed‎/‎off‎,
    כי מי שהגיע להקלדה חופשית כבר יודע מה הוא רוצה."""
    val = (raw_value or "").strip().replace("🔒", "!").replace(" ", "")
    if val.lower() in ("closed", "off", "סגור", "ללא"):
        val = "closed" if val.lower() in ("closed", "סגור") else "off"
    raw = db.get(chat_id, "hours", "") or ""
    new = grouphours.set_day(raw, day, val)
    parsed = grouphours.parse(new).get(day)
    if val not in ("off",) and parsed is None:
        return False
    if val == "off" and parsed is not None:
        return False
    db.set(chat_id, "hours", new, by)
    return True


def _hours_table(chat_id: int, raw: str, lg: str) -> str:
    return grouphours.describe(
        raw, {d: i18n.t(f"day.{d}", lg) for d in grouphours.DAYS},
        i18n.t("hours.closed", lg), i18n.t("hours.unset", lg))


# ── פדרציות ───────────────────────────────────────────────────────────────
def _fed_here(msg: Message):
    return feds.of_chat(msg.chat.id)


@dp.message(Command("newfed"))
@needs("fed.manage")
async def cmd_newfed(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await reply(msg, T(msg, "fed.usage"))
        return
    f = feds.create(parts[1], msg.from_user.id)
    if f is None:
        await reply(msg, T(msg, "fed.usage"))
        return
    audit.log(msg.chat.id, "fed.create", actor_id=msg.from_user.id,
              after=f.fed_id, severity="high")
    await reply(msg, T(msg, "fed.created", name=tpl.esc(f.name), id=f.fed_id))


@dp.message(Command("joinfed"))
@needs("fed.manage")
async def cmd_joinfed(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    if len(parts) < 2:
        await reply(msg, T(msg, "fed.usage"))
        return
    f = feds.get(parts[1])
    if f is None or not feds.join(f.fed_id, msg.chat.id):
        await reply(msg, T(msg, "fed.unknown"))
        return
    audit.log(msg.chat.id, "fed.join", actor_id=msg.from_user.id,
              after=f.fed_id, severity="high")
    await reply(msg, T(msg, "fed.joined", name=tpl.esc(f.name)))


@dp.message(Command("leavefed"))
@needs("fed.manage")
async def cmd_leavefed(msg: Message):
    touch(msg)
    n = feds.leave(msg.chat.id)
    await reply(msg, T(msg, "fed.left") if n else T(msg, "fed.none"))


@dp.message(Command("fedinfo"))
@needs("settings.read")
async def cmd_fedinfo(msg: Message):
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    await reply(msg, T(msg, "fed.info", name=tpl.esc(f.name), id=f.fed_id,
                       chats=len(feds.chats(f.fed_id)),
                       admins=len(feds.admins(f.fed_id)),
                       bans=feds.count_bans(f.fed_id)))


@dp.message(Command("fban"))
@needs("fed.ban")
async def cmd_fban(msg: Message):
    """חסימה בכל הקבוצות של הפדרציה, לא רק כאן."""
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    if not feds.is_admin(f.fed_id, msg.from_user.id):
        await reply(msg, T(msg, "fed.not_admin"))
        return
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    # מנהל פדרציה מחזיק את כל הקבוצות שלה. חסימה שלו היא הדרך
    # הקצרה ביותר להפיל רשת שלמה, ולכן היא דורשת הורדה קודם.
    if t == f.owner_id or feds.is_admin(f.fed_id, t):
        await reply(msg, T(msg, "fed.ban_staff"))
        return
    if t == msg.from_user.id:
        await reply(msg, T(msg, "fed.ban_self"))
        return
    reason = " ".join(a for a in (msg.text or "").split()[1:]
                      if not a.startswith("@") and not a.lstrip("-").isdigit())
    feds.ban(f.fed_id, t, reason, msg.from_user.id)
    chats = feds.chats(f.fed_id)
    done = 0
    for cid in chats:
        if await apply_action(cid, t, "ban", None, f"fed:{f.fed_id} {reason}",
                              msg.from_user.id, "automation"):
            done += 1
    audit.log(msg.chat.id, "fed.ban", actor_id=msg.from_user.id, target_id=t,
              after=f"{done}/{len(chats)}", reason=reason, severity="critical")
    await reply(msg, T(msg, "fed.banned", name=_named(msg, t),
                       fed=tpl.esc(f.name), chats=done))


@dp.message(Command("unfban"))
@needs("fed.ban")
async def cmd_unfban(msg: Message):
    """מסיר מהרשימה. **אינו** משחרר אוטומטית בכל הקבוצות — ייתכן
    שמנהל מקומי חסם את אותו אדם גם מסיבה משלו."""
    touch(msg)
    f = _fed_here(msg)
    if f is None or not feds.is_admin(f.fed_id, msg.from_user.id):
        await reply(msg, T(msg, "fed.not_admin" if f else "fed.none"))
        return
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    feds.unban(f.fed_id, t)
    with contextlib.suppress(TelegramAPIError):
        await bot.unban_chat_member(msg.chat.id, t, only_if_banned=True)
    await reply(msg, T(msg, "fed.unbanned"))


@dp.message(Command("fedadmin"))
@needs("fed.manage")
async def cmd_fedadmin(msg: Message):
    touch(msg)
    f = _fed_here(msg)
    if f is None or f.owner_id != msg.from_user.id:
        await reply(msg, T(msg, "fed.not_admin" if f else "fed.none"))
        return
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    feds.add_admin(f.fed_id, t)
    await reply(msg, T(msg, "fed.promoted", name=_named(msg, t)))


@dp.message(Command("fedbans"))
@needs("settings.read")
async def cmd_fedbans(msg: Message):
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    rows = feds.bans(f.fed_id)
    await reply(msg, T(msg, "fed.bans_list", name=tpl.esc(f.name),
                       list="\n".join(
                           f"• {_named(msg, r['user_id'])} — "
                           f"{tpl.esc(r['reason'] or '—')}" for r in rows)
                       or "—"))


@dp.message(Command("fedadmins"))
@needs("settings.read")
async def cmd_fedadmins(msg: Message):
    """מי מנהל את הפדרציה. בעלים ראשון, כי הוא היחיד שיכול למחוק."""
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    rows = [f"👑 {_named(msg, f.owner_id)}"]
    rows += [f"• {_named(msg, u)}" for u in feds.admins(f.fed_id)
             if u != f.owner_id]
    await reply(msg, T(msg, "fed.admins_list", name=tpl.esc(f.name),
                       list="\n".join(rows)))


@dp.message(Command("feddemote"))
@needs("fed.manage")
async def cmd_feddemote(msg: Message):
    """מוריד מנהל פדרציה. רק הבעלים, ולא את עצמו."""
    touch(msg)
    f = _fed_here(msg)
    if f is None or f.owner_id != msg.from_user.id:
        await reply(msg, T(msg, "fed.not_owner" if f else "fed.none"))
        return
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    if t == f.owner_id:
        await reply(msg, T(msg, "fed.not_owner_self"))
        return
    if not feds.remove_admin(f.fed_id, t):
        await reply(msg, T(msg, "fed.was_not_admin", name=_named(msg, t)))
        return
    audit.log(msg.chat.id, "fed.demote", actor_id=msg.from_user.id,
              target_id=t, after=f.fed_id, severity="medium")
    await reply(msg, T(msg, "fed.demoted", name=_named(msg, t)))


@dp.message(Command("feddemoteme"))
async def cmd_feddemoteme(msg: Message):
    """התפטרות מניהול פדרציה.

    בלי זה מנהל שרוצה לצאת תלוי בבעלים שיוריד אותו, וזה לא תמיד
    קורה. הבעלים אינו יכול להתפטר — אין למי להעביר."""
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    if f.owner_id == msg.from_user.id:
        await reply(msg, T(msg, "fed.owner_cant_leave"))
        return
    if not feds.is_admin(f.fed_id, msg.from_user.id):
        await reply(msg, T(msg, "fed.not_admin"))
        return
    feds.remove_admin(f.fed_id, msg.from_user.id)
    await reply(msg, T(msg, "fed.left_admin", name=tpl.esc(f.name)))


@dp.message(Command("myfeds"))
async def cmd_myfeds(msg: Message):
    """הפדרציות שלי — בנפרד: אלה שבבעלותי ואלה שאני עוזר בהן."""
    touch(msg)
    mine = feds.owned_by(msg.from_user.id)
    helping = feds.admin_of(msg.from_user.id)
    if not mine and not helping:
        await reply(msg, T(msg, "fed.mine_none"))
        return
    parts = []
    if mine:
        parts.append(T(msg, "fed.mine_owner") + "\n" + "\n".join(
            f"👑 <b>{tpl.esc(f.name)}</b> · <code>{f.fed_id}</code> · "
            + T(msg, "fed.mine_counts", chats=len(feds.chats(f.fed_id)),
                bans=feds.count_bans(f.fed_id)) for f in mine))
    if helping:
        parts.append(T(msg, "fed.mine_admin") + "\n" + "\n".join(
            f"• <b>{tpl.esc(f.name)}</b> · <code>{f.fed_id}</code>"
            for f in helping))
    await reply(msg, "\n\n".join(parts))


@dp.message(Command("chatfed"))
@needs("settings.read")
async def cmd_chatfed(msg: Message):
    touch(msg)
    f = _fed_here(msg)
    await reply(msg, T(msg, "fed.chat_in", name=tpl.esc(f.name),
                       fid=f.fed_id) if f else T(msg, "fed.none"))


@dp.message(Command("fedstat"))
@needs("settings.read")
async def cmd_fedstat(msg: Message):
    """כמה קבוצות, כמה מנהלים, כמה חסומים."""
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    await reply(msg, T(msg, "fed.stat", name=tpl.esc(f.name), fid=f.fed_id,
                       chats=len(feds.chats(f.fed_id)),
                       admins=len(feds.admins(f.fed_id)) + 1,
                       bans=feds.count_bans(f.fed_id)))


@dp.message(Command("fbanstat"))
@needs("settings.read")
async def cmd_fbanstat(msg: Message):
    """באילו פדרציות האדם הזה חסום.

    זה מה שעונה על "למה הוא לא מצליח להיכנס": חסימה בפדרציה אחת
    אינה נראית מתוך קבוצה ששייכת לאחרת."""
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    where = feds.banned_in(t)
    if not where:
        await reply(msg, T(msg, "fed.stat_clean", name=_named(msg, t)))
        return
    await reply(msg, T(msg, "fed.stat_banned", name=_named(msg, t),
                       list="\n".join(f"• {tpl.esc(f.name)}"
                                      for f in where)))


@dp.message(Command("renamefed"))
@needs("fed.manage")
async def cmd_renamefed(msg: Message):
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    name = (msg.text or "").split(maxsplit=1)
    if len(name) < 2 or not name[1].strip():
        await reply(msg, T(msg, "fed.rename_usage"))
        return
    if not feds.rename(f.fed_id, name[1], msg.from_user.id):
        await reply(msg, T(msg, "fed.not_owner"))
        return
    await reply(msg, T(msg, "fed.renamed", name=tpl.esc(name[1].strip())))


@dp.message(Command("delfed"))
@needs("fed.manage")
async def cmd_delfed(msg: Message):
    """מוחק פדרציה — ודורש את המזהה כאישור.

    מחיקה מוחקת גם את כל החסימות, ואין לה ביטול. הדבקת המזהה היא
    מה שמבדיל בין החלטה לבין לחיצה."""
    touch(msg)
    f = _fed_here(msg)
    if f is None:
        await reply(msg, T(msg, "fed.none"))
        return
    arg = ((msg.text or "").split() + [""])[1]
    if arg != f.fed_id:
        await reply(msg, T(msg, "fed.del_confirm", fid=f.fed_id,
                           bans=feds.count_bans(f.fed_id)))
        return
    if not feds.delete(f.fed_id, msg.from_user.id):
        await reply(msg, T(msg, "fed.not_owner"))
        return
    audit.log(msg.chat.id, "fed.delete", actor_id=msg.from_user.id,
              after=f.fed_id, severity="high")
    await reply(msg, T(msg, "fed.deleted", name=tpl.esc(f.name)))


@dp.message(Command("fbanlist"))
@needs("fed.manage")
async def cmd_fbanlist(msg: Message):
    """מייצא את כל החסימות כקובץ, לגיבוי או להעברה לפדרציה אחרת."""
    touch(msg)
    f = _fed_here(msg)
    if f is None or not feds.is_admin(f.fed_id, msg.from_user.id):
        await reply(msg, T(msg, "fed.not_admin" if f else "fed.none"))
        return
    rows = feds.ban_rows(f.fed_id)
    if not rows:
        await reply(msg, T(msg, "fed.export_empty"))
        return
    doc = BufferedInputFile(
        federation.dumps(f.name, rows).encode("utf-8"),
        filename=f"fbans-{f.fed_id}.json")
    sent = await _dm_document(msg.from_user.id, doc,
                              T(msg, "fed.export_done", n=len(rows)))
    await reply(msg, T(msg, "fed.export_sent", n=len(rows)) if sent
                else T(msg, "err.dm_blocked"))


@dp.message(Command("importfbans"))
@needs("fed.manage")
async def cmd_importfbans(msg: Message):
    """קולט קובץ חסימות שיוצא מפדרציה אחרת.

    נשלח **בתשובה לקובץ**. חסימה שכבר קיימת מדולגת, ולכן אפשר
    להריץ את זה שוב בלי לדאוג."""
    touch(msg)
    f = _fed_here(msg)
    if f is None or f.owner_id != msg.from_user.id:
        await reply(msg, T(msg, "fed.not_owner" if f else "fed.none"))
        return
    src = msg.reply_to_message
    if src is None or src.document is None:
        await reply(msg, T(msg, "fed.import_usage"))
        return
    if (src.document.file_size or 0) > IMPORT_MAX:
        await reply(msg, T(msg, "import.too_big"))
        return
    data = await _fetch_file(src.document.file_id)
    if not data:
        await reply(msg, T(msg, "err.failed"))
        return
    rows = federation.parse(data)
    if rows is None:
        await reply(msg, T(msg, "fed.import_bad"))
        return
    added = 0
    for r in rows:
        if feds.is_banned(f.fed_id, r["user_id"]):
            continue
        if feds.ban(f.fed_id, r["user_id"], r["reason"], msg.from_user.id):
            added += 1
    audit.log(msg.chat.id, "fed.import", actor_id=msg.from_user.id,
              after=f"{added}", severity="high")
    await reply(msg, T(msg, "fed.import_done", n=added,
                       total=len(rows)))


# ── מוניטין ───────────────────────────────────────────────────────────────
@dp.message(Command("rep"))
async def cmd_rep(msg: Message):
    touch(msg)
    if msg.chat.type not in GROUP_TYPES:
        await reply(msg, T(msg, "err.group_only"))
        return
    t = _target_of(msg) or msg.from_user.id
    r = rep.get(msg.chat.id, t)
    await reply(msg, T(msg, "rep.card", name=_named(msg, t), level=r.level,
                       xp=r.xp, next=r.to_next, trust=f"{r.trust:.2f}",
                       rank=rep.rank(msg.chat.id, t) or "—"))


@dp.message(Command("top"))
async def cmd_top(msg: Message):
    touch(msg)
    if msg.chat.type not in GROUP_TYPES:
        await reply(msg, T(msg, "err.group_only"))
        return
    rows = rep.top(msg.chat.id)
    if not rows:
        await reply(msg, T(msg, "rep.none"))
        return
    medals = ("🥇", "🥈", "🥉")
    await reply(msg, T(msg, "rep.top", list="\n".join(
        f"{medals[i] if i < 3 else f'{i + 1}.'} {_named(msg, u)} — "
        f"{xp} ({lv})" for i, (u, xp, lv) in enumerate(rows))))



# ── כיבוי פקודות ──────────────────────────────────────────────────────────
@dp.message(Command("disable"))
@needs("settings.write")
async def cmd_disable(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    if len(parts) < 2:
        await reply(msg, T(msg, "dis.usage"))
        return
    name = parts[1].lstrip("/").lower()
    if not disabling.disable(db, msg.chat.id, name, msg.from_user.id):
        await reply(msg, T(msg, "dis.protected", name=tpl.esc(name)))
        return
    audit.log(msg.chat.id, "command.disable", actor_id=msg.from_user.id,
              after=name, severity="medium")
    await reply(msg, T(msg, "dis.done", name=tpl.esc(name)))


@dp.message(Command("enable"))
@needs("settings.write")
async def cmd_enable(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    if len(parts) < 2:
        await reply(msg, T(msg, "dis.usage"))
        return
    name = parts[1].lstrip("/").lower()
    if not disabling.enable(db, msg.chat.id, name, msg.from_user.id):
        await reply(msg, T(msg, "dis.missing", name=tpl.esc(name)))
        return
    await reply(msg, T(msg, "dis.all") if name == "all"
                else T(msg, "dis.enabled", name=tpl.esc(name)))


@dp.message(Command("disabled"))
@needs("settings.read")
async def cmd_disabled(msg: Message):
    touch(msg)
    names = disabling.disabled(db, msg.chat.id)
    await reply(msg, T(msg, "dis.list", list="\n".join(
        f"• <code>/{n}</code>" for n in sorted(names)))
        if names else T(msg, "dis.none"))


# ── וריאציות אזהרה ────────────────────────────────────────────────────────
async def _warn_variant(msg: Message, *, silent: bool = False,
                        purge: bool = False):
    if purge and msg.reply_to_message:
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id,
                                     msg.reply_to_message.message_id)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "target.usage"))
        return
    reason = " ".join(a for a in (msg.text or "").split()[1:]
                      if not a.startswith("@") and not a.lstrip("-").isdigit())
    out = mod.warn(msg.chat.id, t, msg.from_user.id, reason, "command")
    if out.threshold_hit:
        await apply_action(msg.chat.id, t, out.kind, out.duration,
                           out.reason, msg.from_user.id, "policy")
    _schedule_delete(msg.chat.id, msg.message_id, 1)
    if silent:
        return
    await reply(msg, T(msg, "warn.triggered", n=out.warns, action=out.label)
                if out.threshold_hit else T(msg, "warn.added", n=out.warns))


@dp.message(Command("dwarn"))
@needs("user.warn")
async def cmd_dwarn(msg: Message):
    touch(msg); await _warn_variant(msg, purge=True)


@dp.message(Command("swarn"))
@needs("user.warn")
async def cmd_swarn(msg: Message):
    touch(msg); await _warn_variant(msg, silent=True)


@dp.message(Command("setwarnmode"))
@needs("settings.write")
async def cmd_setwarnmode(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    valid = ("mute", "kick", "ban")
    if len(parts) < 2 or parts[1].lower() not in valid:
        await reply(msg, T(msg, "set.usage", cmd="/setwarnmode " + "|".join(valid),
                           cur=db.get(msg.chat.id, "warn_mode", "mute")))
        return
    db.set(msg.chat.id, "warn_mode", parts[1].lower(), msg.from_user.id)
    await reply(msg, T(msg, "set.done", key="warn_mode", value=parts[1].lower()))


# ── מחיקה: שקטה, וטווח מסומן ──────────────────────────────────────────────
@dp.message(Command("spurge"))
@needs("chat.purge")
async def cmd_spurge(msg: Message):
    """כמו purge, בלי הודעת סיכום. בקבוצה גדולה גם הסיכום הוא רעש."""
    touch(msg)
    if not msg.reply_to_message:
        await reply(msg, T(msg, "purge.reply_usage", cmd=typed(msg)))
        return
    first = msg.reply_to_message.message_id
    if msg.message_id - first > PURGE_MAX:
        await reply(msg, T(msg, "purge.too_many", n=PURGE_MAX))
        return
    n = 0
    for mid in range(first, msg.message_id + 1):
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id, mid)
            n += 1
    audit.log(msg.chat.id, "chat.purge", actor_id=msg.from_user.id,
              after=n, severity="medium")


_purge_marks: dict[tuple[int, int], int] = {}


@dp.message(Command("purgefrom"))
@needs("chat.purge")
async def cmd_purgefrom(msg: Message):
    """מסמן התחלה. הסימון לכל מנהל בנפרד, כדי ששניים לא ידרסו זה את זה."""
    touch(msg)
    if not msg.reply_to_message:
        await reply(msg, T(msg, "purge.from_usage"))
        return
    _purge_marks[(msg.chat.id, msg.from_user.id)] = \
        msg.reply_to_message.message_id
    _schedule_delete(msg.chat.id, msg.message_id, 1)
    await reply(msg, T(msg, "purge.marked"))


@dp.message(Command("purgeto"))
@needs("chat.purge")
async def cmd_purgeto(msg: Message):
    touch(msg)
    start = _purge_marks.pop((msg.chat.id, msg.from_user.id), None)
    if start is None or not msg.reply_to_message:
        await reply(msg, T(msg, "purge.no_mark"))
        return
    end = msg.reply_to_message.message_id
    lo, hi = min(start, end), max(start, end)
    if hi - lo > PURGE_MAX:
        await reply(msg, T(msg, "purge.too_many", n=PURGE_MAX))
        return
    n = 0
    for mid in range(lo, hi + 1):
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id, mid)
            n += 1
    audit.log(msg.chat.id, "chat.purge", actor_id=msg.from_user.id,
              after=n, severity="medium")
    await send(msg.chat.id, T(msg, "purge.done", n=n), clean_after=10,
               thread_id=_thread_of(msg))


# ── ניקויים גורפים ────────────────────────────────────────────────────────
@dp.message(Command("stopall"))
@needs("filters.write")
async def cmd_stopall(msg: Message):
    touch(msg)
    n = db.change("DELETE FROM filters WHERE chat_id=?", (msg.chat.id,))
    audit.log(msg.chat.id, "filter.clear", actor_id=msg.from_user.id,
              after=n, severity="high")
    await reply(msg, T(msg, "filters.cleared", n=n))


@dp.message(Command("rmblockall", "rmblocklistall"))
@needs("blocklist.write")
async def cmd_rmblockall(msg: Message):
    touch(msg)
    n = blocks.clear(msg.chat.id)
    audit.log(msg.chat.id, "blocklist.clear", actor_id=msg.from_user.id,
              after=n, severity="high")
    await reply(msg, T(msg, "block.cleared", n=n))


@dp.message(Command("rmallowall", "rmallowlistall"))
@needs("settings.write")
async def cmd_rmallowall(msg: Message):
    touch(msg)
    n = db.change("DELETE FROM allowlist WHERE chat_id=?", (msg.chat.id,))
    await reply(msg, T(msg, "allow.cleared", n=n))


@dp.message(Command("admincache"))
@needs("settings.read")
async def cmd_admincache(msg: Message):
    touch(msg)
    admins = await sync_admins(msg.chat.id, force=True)
    await reply(msg, T(msg, "admin.cache", n=len(admins)))


# ── החרגות בשמות של Rose ──────────────────────────────────────────────────
@dp.message(Command("approve"))
@needs("settings.write")
async def cmd_approve(msg: Message):
    touch(msg); await cmd_allow(msg)


@dp.message(Command("unapprove"))
@needs("settings.write")
async def cmd_unapprove(msg: Message):
    touch(msg); await cmd_unallow(msg)


@dp.message(Command("approved"))
@needs("settings.read")
async def cmd_approved(msg: Message):
    touch(msg); await cmd_allowlist(msg)


@dp.message(Command("echo"))
@needs("chat.say")
async def cmd_echo(msg: Message):
    touch(msg); await cmd_say(msg)


# ── ברכות ואימות בשמות מפורשים ────────────────────────────────────────────
@dp.message(Command("setwelcome"))
@needs("welcome.write")
async def cmd_setwelcome(msg: Message):
    touch(msg); await _greet_cmd(msg, WELCOME_KEY, "/setwelcome")


@dp.message(Command("setgoodbye"))
@needs("welcome.write")
async def cmd_setgoodbye(msg: Message):
    touch(msg); await _greet_cmd(msg, GOODBYE_KEY, "/setgoodbye")


@dp.message(Command("captchatime"))
@needs("settings.write")
async def cmd_captchatime(msg: Message):
    touch(msg); await _number(msg, "captcha_time", "/captchatime", "120", 20, 900)


@dp.message(Command("captchatries"))
@needs("settings.write")
async def cmd_captchatries(msg: Message):
    touch(msg); await _number(msg, "captcha_tries", "/captchatries", "3", 1, 10)


@dp.message(Command("captchafail"))
@needs("settings.write")
async def cmd_captchafail(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    if len(parts) < 2 or parts[1].lower() not in cap.FAIL_ACTIONS:
        await reply(msg, T(msg, "set.usage",
                           cmd="/captchafail " + "|".join(cap.FAIL_ACTIONS),
                           cur=db.get(msg.chat.id, "captcha_fail", "kick")))
        return
    db.set(msg.chat.id, "captcha_fail", parts[1].lower(), msg.from_user.id)
    await reply(msg, T(msg, "set.done", key="captcha_fail", value=parts[1].lower()))


@dp.message(Command("blockmode", "blocklistmode"))
@needs("blocklist.write")
async def cmd_blockmode(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    valid = ("delete", "warn", "mute", "kick", "ban")
    if len(parts) < 2 or parts[1].lower() not in valid:
        await reply(msg, T(msg, "set.usage", cmd="/blockmode " + "|".join(valid),
                           cur=db.get(msg.chat.id, "block_action", "delete")))
        return
    db.run("UPDATE blocklist SET action=? WHERE chat_id=?",
           (parts[1].lower(), msg.chat.id))
    db.set(msg.chat.id, "block_action", parts[1].lower(), msg.from_user.id)
    await reply(msg, T(msg, "set.done", key="block_action", value=parts[1].lower()))



# ── אוטומציות ─────────────────────────────────────────────────────────────
@dp.message(Command("automation"))
@needs("settings.read")
async def cmd_automation(msg: Message):
    touch(msg)
    rules = auto.rules_for(db, msg.chat.id)
    if not rules:
        await reply(msg, T(msg, "auto.none"))
        return
    await reply(msg, T(msg, "auto.list", list="\n".join(
        f"<code>#{i + 1}</code> {tpl.esc(auto.format_rule(r))}"
        for i, r in enumerate(rules))))


@dp.message(Command("addauto"))
@needs("automation.write")
async def cmd_addauto(msg: Message):
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    rule = auto.parse_rule(parts[1]) if len(parts) > 1 else None
    if rule is None:
        await reply(msg, T(msg, "auto.bad",
                           events=", ".join(auto.EVENTS),
                           fields=", ".join(auto.FIELDS),
                           actions=", ".join(auto.ACTIONS)))
        return
    cur = auto.rules_for(db, msg.chat.id)
    if len(cur) >= auto.MAX_RULES:
        await reply(msg, T(msg, "auto.full", n=auto.MAX_RULES))
        return
    cur.append(rule)
    db.set(msg.chat.id, "automation",
           "\n".join(auto.format_rule(r) for r in cur), msg.from_user.id)
    audit.log(msg.chat.id, "automation.add", actor_id=msg.from_user.id,
              after=auto.format_rule(rule), severity="high")
    await reply(msg, T(msg, "auto.added", rule=tpl.esc(auto.format_rule(rule))))


@dp.message(Command("rmauto"))
@needs("automation.write")
async def cmd_rmauto(msg: Message):
    touch(msg)
    parts = (msg.text or "").split()
    cur = auto.rules_for(db, msg.chat.id)
    if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
        await reply(msg, T(msg, "auto.none") if not cur
                    else T(msg, "auto.bad", events=", ".join(auto.EVENTS),
                           fields=", ".join(auto.FIELDS),
                           actions=", ".join(auto.ACTIONS)))
        return
    i = int(parts[1].lstrip("#")) - 1
    if not 0 <= i < len(cur):
        await reply(msg, T(msg, "auto.none"))
        return
    cur.pop(i)
    db.set(msg.chat.id, "automation",
           "\n".join(auto.format_rule(r) for r in cur), msg.from_user.id)
    await reply(msg, T(msg, "auto.removed"))


def _facts(msg: Message, text: str, risk: float = 0.0) -> dict:
    """העובדות שאוטומציה יכולה לבדוק. נבנות פעם אחת ולא לכל כלל."""
    u = msg.from_user
    r = db.one("SELECT joined_at FROM members WHERE chat_id=? AND user_id=?",
               (msg.chat.id, u.id)) if u else None
    age = (time.time() - r["joined_at"]) if r and r["joined_at"] else 10 ** 9
    rp = rep.get(msg.chat.id, u.id) if u else None
    ents = (msg.entities or []) + (msg.caption_entities or [])
    return {
        "risk": risk,
        "account_age": int(age),
        "is_new": age < 86400,
        "warns": mod.warn_count(msg.chat.id, u.id) if u else 0,
        "level": rp.level if rp else 0,
        "trust": rp.trust if rp else 0.5,
        "xp": rp.xp if rp else 0,
        "msg_len": len(text),
        "mentions": sum(1 for e in ents
                        if e.type in ("mention", "text_mention")),
        "links": len(linksec.find(text)),
        "has_link": bool(linksec.find(text)),
        "has_media": bool(_describe(msg)["media_kind"]),
        "is_forward": bool(msg.forward_origin),
        "has_button": bool(msg.reply_markup),
    }


async def run_automation(msg: Message, event: str, facts: dict) -> bool:
    """מבצע את מה שהאוטומציה ביקשה. מחזיר האם ההודעה טופלה.

    האוטומציה **מבקשת**; הביצוע כאן, ולכן אפשר לוודא בנקודה אחת שמה
    שנעשה הוא מה שהבוט בכלל רשאי לעשות בקבוצה."""
    rules = auto.rules_for(db, msg.chat.id)
    if not rules:
        return False
    acts = auto.run(rules, event, facts)
    if not acts:
        return False
    audit.log(msg.chat.id, "automation.fired", actor_kind="bot",
              source="automation", target_id=msg.from_user.id if msg.from_user
              else None, after=",".join(acts),
              reason="; ".join(auto.explain(rules, event, facts)),
              severity="medium")
    handled = False
    for a in acts:
        if a == "log":
            continue
        if a == "alert":
            for uid in list(await sync_admins(msg.chat.id))[:10]:
                await send(uid, i18n.t("auto.fired", lang.for_chat(msg.chat.id),
                                       rules="; ".join(
                                           auto.explain(rules, event, facts))),
                           is_group=False)
        elif a == "lockdown":
            await set_lockdown(msg.chat.id, True, None)
        elif a == "emergency":
            emerg.enable(db, msg.chat.id, None)
        elif a == "captcha" and msg.from_user:
            await _start_captcha(msg.chat.id, msg.from_user)
            handled = True
        elif a in ("delete", "warn", "mute", "kick", "ban"):
            await _enforce(msg, a, None, "automation", "automation.action",
                           severity="medium")
            handled = True
    return handled


# ── אנליטיקה ──────────────────────────────────────────────────────────────
@dp.message(Command("analytics"))
@needs("settings.read")
async def cmd_analytics(msg: Message):
    touch(msg)
    span = ((msg.text or "").split() + [""])[1].lower()
    if span not in analytics.RANGES:
        span = "today"
    rp = analytics.report(db, msg.chat.id, span)
    lines = [T(msg, "an.title", chat=tpl.esc(msg.chat.title or ""), span=span),
             "", T(msg, "an.members", n=rp["members"])]
    for key, (n, d) in (("an.joined", rp["joined"]), ("an.active", rp["active"])):
        lines.append(T(msg, key, n=n) + (f" ({d:+d}%)" if d is not None else ""))
    if rp["actions"]:
        lines.append("")
        for label, (n, d) in sorted(rp["actions"].items(),
                                    key=lambda kv: -kv[1][0]):
            lines.append(T(msg, "an.row", label=T(msg, label), n=n,
                           delta=f" ({d:+d}%)" if d is not None else ""))
    else:
        lines += ["", T(msg, "an.nothing")]
    top = analytics.top_offenders(db, msg.chat.id, span)
    if top:
        lines.append(T(msg, "an.offenders", list="\n".join(
            f"• {_named(msg, u)} — {n}" for u, n in top)))
    await reply(msg, "\n".join(lines))


# ── הפצה ──────────────────────────────────────────────────────────────────
@dp.message(Command("broadcast"))
@needs("broadcast.send")
async def cmd_broadcast(msg: Message):
    """שליחה לכל הקבוצות שאתה מנהל. תצוגה מקדימה לפני, תמיד."""
    touch(msg)
    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await reply(msg, T(msg, "bc.usage"))
        return
    body = parts[1].strip()
    preview = body.lower().startswith("preview")
    if preview:
        body = body[len("preview"):].strip()
    groups = my_groups(msg.from_user.id)
    if not groups or not body:
        await reply(msg, T(msg, "bc.none") if not groups else T(msg, "bc.usage"))
        return
    if preview:
        await reply(msg, T(msg, "bc.preview", n=len(groups),
                           chats="\n".join(f"• {tpl.esc(t)}"
                                           for _, t in groups[:20]),
                           body=tpl.esc(body)))
        return
    okay = 0
    for cid, _ in groups:
        if await send(cid, tpl.render(body, tpl.context(chat_id=cid))):
            okay += 1
    audit.log(msg.chat.id, "broadcast.send", actor_id=msg.from_user.id,
              after=f"{okay}/{len(groups)}", severity="high")
    await reply(msg, T(msg, "bc.sent", ok=okay, n=len(groups)))


@dp.message(Command("linkcheck"))
@needs("settings.read")
async def cmd_linkcheck(msg: Message):
    touch(msg)
    src = msg.reply_to_message
    text = (src.text or src.caption or "") if src else \
        (msg.text or "").split(maxsplit=1)[-1]
    sigs = linksec.inspect(text, allowed=allow.values(msg.chat.id, "domain"))
    res = policy.simulate(sigs, policy.rules_for(db, msg.chat.id))
    if not sigs:
        await reply(msg, T(msg, "sim.none"))
        return
    lines = "\n".join(T(msg, "sim.signal", source=s["source"], kind=s["kind"],
                        weight=int(s["weight"] * 100),
                        detail=f" · {tpl.esc(s['detail'])}" if s["detail"] else "")
                      for s in res["signals"])
    await reply(msg, T(msg, "sim.result", risk=int(res["risk"] * 100),
                       action=res["action"], dur="", signals=lines))


# ── הנושא הראשי בקבוצת נושאים ─────────────────────────────────────────────
# "יש את הראשי שאי אפשר למחוק אותו, רק לשנות לו את השם — הוא צריך
# לשלוח את זה שם."
#
# בקבוצת נושאים לנושא "כללי" יש מזהה קבוע 1. הודעת מצב — נסגרה,
# נפתחה, שבת — אינה שייכת לנושא שבו מישהו במקרה כתב: היא על הקבוצה
# כולה, ולכן מקומה בראשי. שליחה בלי מזהה אמורה להגיע לשם, אבל
# בקבוצות מסוימות היא פשוט נכשלת בשקט — ואז ההודעה לא מופיעה בשום
# מקום, וזה מה שקרה.
GENERAL_THREAD = 1
_forum_cache: dict[int, tuple[float, bool]] = {}


async def _is_forum(chat_id: int) -> bool:
    hit = _forum_cache.get(chat_id)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        chat = await bot.get_chat(chat_id)
    except TelegramAPIError:
        return hit[1] if hit else False
    val = bool(getattr(chat, "is_forum", False))
    _forum_cache[chat_id] = (time.time(), val)
    return val


TOPIC_KEY = "notify_topic"


async def _general_of(chat_id: int) -> Optional[int]:
    """לאן נשלחת הודעה שהיא **על הקבוצה** — סגירה, פתיחה, שבת.

    סדר: הנושא שהמנהל בחר · הנושא הראשי · בלי נושא.

    הנושא הראשי לבדו לא הספיק. בקבוצת נושאים הוא יכול להיות סגור
    או מוסתר, ואז השליחה נכשלת וההודעה לא מופיעה בשום מקום — "הוא
    אמור לסגור ולשלוח הודעה, והוא לא עושה כלום". ומעבר לכך, מי
    שמחלק קבוצה לנושאים יודע בדיוק לאיזה מהם ההכרזות שייכות, ואין
    סיבה שננחש במקומו."""
    chosen = _int(db.get(chat_id, TOPIC_KEY, "0"), 0)
    if chosen:
        return chosen
    return GENERAL_THREAD if await _is_forum(chat_id) else None


async def _warn_topics_right(chat_id: int, lg: str) -> None:
    """מזהיר מראש שההודעה לא תוכל לצאת, ברגע ההדלקה.

    "ברגע שמישהו מנסה להפעיל את זה — שיגיד לו שלא הפעלת את
    ההרשאה." נכון: לגלות ביום שישי בערב שההודעה לא יצאה זה מאוחר
    מדי, וזו גם לא תקלה שמנחשים."""
    if not await _is_forum(chat_id):
        return
    _ok, missing = await bot_rights(chat_id)
    if "right.topics" not in missing:
        return
    await _notify_admins(chat_id, i18n.t("shab.no_topics_right", lg))


async def _report_send_failure(chat_id: int) -> None:
    """אומר למנהלים שההודעה לא יצאה, ומה חסר כדי שתצא.

    ‎TOPIC_CLOSED‎ אינו "תקלה": טלגרם מרשה לכתוב לנושא סגור רק
    למנהל עם הרשאת **ניהול נושאים**. לכן כאן נבדק בפועל אם ההרשאה
    הזאת קיימת לבוט — במקום להשאיר את המנהל עם קוד שגיאה באנגלית
    ולנחש מה הוא אומר."""
    why = _last_send_error.get(chat_id, "")
    lg = lang.for_chat(chat_id)
    if "TOPIC_CLOSED" in why.upper():
        _is_admin, missing = await bot_rights(chat_id)
        key = ("state.topic_closed_noright" if "right.topics" in missing
               else "state.topic_closed")
        await _notify_admins(chat_id, i18n.t(key, lg))
        return
    await _notify_admins(chat_id,
                         i18n.t("state.send_failed", lg,
                                chat=tpl.esc(str(chat_id)),
                                why=tpl.esc(why or "—")))


async def _ask_for_topic(chat_id: int) -> None:
    """מבקש מהמנהלים לבחור נושא — פעם אחת לכל קבוצה.

    נקרא ברגע שבו זה באמת משנה: כשהבוט עומד לשלוח הודעה על
    הקבוצה והיא מחולקת לנושאים. לשאול מראש, ברגע ההוספה, היה
    להטריד את מי שאין לו נושאים בכלל."""
    if db.get(chat_id, "topic_asked", "0") == "1":
        return
    if _int(db.get(chat_id, TOPIC_KEY, "0"), 0):
        return
    if not await _is_forum(chat_id):
        return
    db.set(chat_id, "topic_asked", "1")
    title = ""
    try:
        title = (await bot.get_chat(chat_id)).title or ""
    except TelegramAPIError:
        pass
    await _notify_admins(chat_id,
                         i18n.t("topic.ask", lang.for_chat(chat_id),
                                chat=tpl.esc(title or str(chat_id))))


async def _state_message(chat_id: int, field: str, default_key: str,
                         lg: str) -> None:
    """ההודעה שנשלחת כשמצב הקבוצה משתנה.

    שלושה מצבים ולא שניים: נוסח של המנהל, ברירת המחדל של הבוט, או
    שקט מוחלט (‎off‎). בלי השלישי, מי שרצה שקט היה צריך לשמור רווח
    ולקוות — וזה בדיוק סוג ההגדרה שאי אפשר לנחש אם עבדה."""
    f = prompts.FIELDS.get(field)
    if f is None:
        return
    raw = (db.get(chat_id, f.key, "") or "").strip()
    media = db.get(chat_id, f.key + "_media", "") or ""
    kind = db.get(chat_id, f.key + "_kind", "") or ""
    if raw == panel.SILENT:
        return
    if not raw and not media:
        # **אין נוסח — אין הודעה.** קודם נשלח נוסח ברירת מחדל
        # ("הקבוצה נסגרה על ידי ההנהלה"), ומנהל שראה אותו שאל בצדק
        # מי כתב את זה ואיפה משנים. הודעה שאיש לא כתב לא אמורה
        # להופיע בשם הקבוצה; מי שרוצה אחת, כותב אותה בלחיצה.
        return
    _last_send_error.pop(chat_id, None)
    got = await send_content(chat_id, tpl.render_pick(raw, tpl.context(
        chat_id=chat_id, language=lg)), media or None, kind or None, "",
        thread_id=await _general_of(chat_id))
    if got is None:
        await _report_send_failure(chat_id)


# למה הנעילה האחרונה נכשלה, לכל קבוצה. ‎setChatPermissions‎ דורש
# הרשאת **הגבלת משתמשים**, ובלעדיה הקבוצה פשוט לא נסגרת — בלי
# הודעה, בלי שגיאה בקבוצה, ובלי שום דרך לדעת. זה "התיקון עבר והוא
# עדיין לא סגר".
_last_lock_error: dict[int, str] = {}
_lock_warned: dict[int, float] = {}
LOCK_WARN_EVERY = 6 * 3600


async def set_lockdown(chat_id: int, on: bool, by: Optional[int]) -> bool:
    """משתיק את כל הקבוצה בבת אחת, או מחזיר אותה.

    זה ‎setChatPermissions‎ — הרשאות ברירת המחדל של הצ'אט — ולא השתקה
    של כל משתמש בנפרד. לכן זה פועל מיד גם על מי שעוד לא הצטרף, ולכן
    ביטול הוא פעולה אחת ולא מאה."""
    try:
        await bot.set_chat_permissions(chat_id, MUTED if on else OPEN_CHAT)
    except TelegramAPIError as e:
        log.warning("השבתת קבוצה %s נכשלה: %s", chat_id, e)
        _last_lock_error[chat_id] = str(e)[:200]
        return False
    _last_lock_error.pop(chat_id, None)
    db.set(chat_id, "lockdown", "1" if on else "0", by)
    audit.log(chat_id, "chat.lockdown", actor_id=by, after="on" if on else "off",
              severity="high")
    # ההשבתה היא גם הודעה לקבוצה, לא רק שינוי הרשאות: החברים רואים
    # שהכתיבה הפסיקה לעבוד ולא יודעים למה, ושקט הוא התשובה הגרועה
    # ביותר באותו רגע.
    field = "lockmsg" if on else "openmsg"
    await _state_message(chat_id, field,
                         dict(panel.STATE_DEFAULTS)[field],
                         lang.for_chat(chat_id))
    return True


@dp.message(Command("lockdown"))
@needs("chat.lockdown")
async def cmd_lockdown(msg: Message):
    touch(msg)
    arg = ((msg.text or "").split() + [""])[1].lower()
    cur = db.get(msg.chat.id, "lockdown", "0") == "1"
    if arg not in ("on", "off"):
        sc = panel.switch_screen(msg.chat.id, "lockdown", cur, lang_of(msg))
        await reply(msg, sc.text, markup=kb(sc))
        return
    on = arg == "on"
    okay = await set_lockdown(msg.chat.id, on, msg.from_user.id)
    await reply(msg, T(msg, "lockdown.on" if on else "lockdown.off")
                if okay else T(msg, "err.failed"))


def _lock_arg(msg: Message) -> tuple[Optional[str], str]:
    """‎(סוג, פעולה)‎ מתוך ‎/lock url ban‎. סוג לא מוכר מחזיר None."""
    parts = (msg.text or "").split()[1:]
    if not parts:
        return None, ""
    key = parts[0].lower().lstrip("#")
    action = parts[1].lower() if len(parts) > 1 else ""
    return (key if key in LOCK_TYPES else None), action


async def _lock_cmd(msg: Message, default_action: str):
    key, action = _lock_arg(msg)
    lg = lang_of(msg)
    if key is None:
        raw = (msg.text or "").split()
        if len(raw) > 1:
            await reply(msg, T(msg, "lock.unknown", name=raw[1]))
            return
        # רשימת הסוגים במקום "שימוש שגוי": מי ששכח את השם צריך אותו כאן
        await reply(msg, T(msg, "lock.usage", cmd=typed(msg),
                           types=", ".join(sorted(LOCK_TYPES))))
        return
    if action not in ACTIONS:
        action = default_action
    locks.set(msg.chat.id, key, action)
    audit.log(msg.chat.id, "lock.change", actor_id=msg.from_user.id,
              after=f"{key}={action}", severity="info")
    await reply(msg, T(msg, "lock.done", name=i18n.t(f"lock.{key}", lg),
                       action=panel.action_label(action, lg)))


@dp.message(Command("lock"))
@needs("locks.write")
async def cmd_lock(msg: Message):
    touch(msg); await _lock_cmd(msg, "delete")


@dp.message(Command("unlock"))
@needs("locks.write")
async def cmd_unlock(msg: Message):
    touch(msg); await _lock_cmd(msg, "off")


@dp.message(Command("locks"))
@needs("settings.read")
async def cmd_locks(msg: Message):
    touch(msg)
    lg = lang_of(msg)
    active = locks.get_all(msg.chat.id)
    if not active:
        await reply(msg, T(msg, "locks.state_none"))
        return
    lines = "\n".join(
        f"• {i18n.t(f'lock.{k}', lg)} — {panel.action_label(a, lg)}"
        for k, (a, _) in sorted(active.items()))
    await reply(msg, T(msg, "locks.state", list=lines))


@dp.message(Command("say"))
@needs("chat.say")
async def cmd_say(msg: Message):
    """הודעה בשם הבוט. הפקודה עצמה נמחקת — אחרת רואים מי כתב אותה."""
    touch(msg)
    text = (msg.text or "").split(maxsplit=1)
    if len(text) < 2 or not text[1].strip():
        await reply(msg, T(msg, "say.usage", cmd=typed(msg)))
        return
    if await _bad_html(msg, text[1]):
        return
    _schedule_delete(msg.chat.id, msg.message_id, 1)
    audit.log(msg.chat.id, "chat.say", actor_id=msg.from_user.id,
              after=text[1][:200], severity="medium")
    await send(msg.chat.id, text[1], thread_id=_thread_of(msg))


@dp.message(Command("del"))
@needs("msg.delete")
async def cmd_del(msg: Message):
    touch(msg)
    if not msg.reply_to_message:
        await reply(msg, T(msg, "err.need_reply"))
        return
    with contextlib.suppress(TelegramAPIError):
        await bot.delete_message(msg.chat.id, msg.reply_to_message.message_id)
    audit.log(msg.chat.id, "msg.delete", actor_id=msg.from_user.id,
              target_id=(msg.reply_to_message.from_user.id
                         if msg.reply_to_message.from_user else None),
              severity="low")
    _schedule_delete(msg.chat.id, msg.message_id, 1)


@dp.message(Command("pin"))
@needs("chat.pin")
async def cmd_pin(msg: Message):
    touch(msg)
    if not msg.reply_to_message:
        await reply(msg, T(msg, "err.need_reply"))
        return
    try:
        # שקט: נעיצה שמודיעה לכל חבר בקבוצה היא בדיוק הרעש שהבוט הזה
        # נועד למנוע. מי שרוצה להודיע — יכתוב הודעה.
        await bot.pin_chat_message(msg.chat.id,
                                   msg.reply_to_message.message_id,
                                   disable_notification=True)
    except TelegramAPIError:
        await reply(msg, T(msg, "err.failed"))
        return
    audit.log(msg.chat.id, "chat.pin", actor_id=msg.from_user.id,
              after=msg.reply_to_message.message_id, severity="low")
    await reply(msg, T(msg, "pin.done"))


@dp.message(Command("unpin"))
@needs("chat.pin")
async def cmd_unpin(msg: Message):
    touch(msg)
    mid = msg.reply_to_message.message_id if msg.reply_to_message else None
    with contextlib.suppress(TelegramAPIError):
        await bot.unpin_chat_message(msg.chat.id, message_id=mid)
    await reply(msg, T(msg, "pin.off"))


@dp.message(Command("lang", "setlang"))
async def cmd_lang(msg: Message):
    """בורר השפה. בקבוצה — למנהלים בלבד, כי זה משנה לכולם.

    בפרטי היא משנה את השפה **של האדם** ולא של קבוצה, ולכן היא
    עובדת שם ולא נדחית: עד כה מי שבחר שפה פעם אחת לא יכול היה
    לשנות אותה בשום דרך, לא בכפתור ולא בפקודה."""
    touch(msg)
    if msg.chat.type == ChatType.PRIVATE:
        sc = panel.welcome_screen(lang.for_chat(msg.chat.id))
        await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))
        return
    await sync_admins(msg.chat.id)
    if not perms.check(msg.chat.id, msg.from_user.id, "settings.write"):
        await reply(msg, T(msg, "err.need_admin"))
        return
    sc = panel.language_screen(msg.chat.id, lang.for_chat(msg.chat.id))
    await reply(msg, sc.text, markup=kb(sc))


@dp.message(Command("id"))
async def cmd_id(msg: Message):
    touch(msg)
    t = _target_of(msg) or (msg.from_user.id if msg.from_user else 0)
    await reply(msg, T(msg, "id.line", user=t, chat=msg.chat.id))


@dp.message(Command("diag"))
@needs("settings.read")
async def cmd_diag(msg: Message):
    """בדיקה עצמית: מה יעבוד בקבוצה הזאת, ומה לא — ולמה.

    נבנה אחרי "הפעלתי הודעת כניסה ולא קרה כלום". לברכה יש **שלושה**
    מסלולים שבהם היא נכשלת בשקט: המתג כבוי, אין נוסח, או שהנוסח כולל
    HTML שטלגרם דוחה — ובכל השלושה הבוט פשוט לא מדבר. אותו דבר
    בקאפצ'ה, בפילטרים, ובניתוח התוכן.

    במקום שמנהל ינחש, הפקודה הזאת אומרת לכל מערכת: תעבוד, או לא
    תעבוד ובגלל מה."""
    touch(msg)
    if msg.chat.type not in GROUP_TYPES:
        await reply(msg, T(msg, "err.group_only"))
        return
    chat_id = msg.chat.id
    lg = lang_of(msg)
    admins = await sync_admins(chat_id)
    is_admin, missing = await bot_rights(chat_id)
    rows: list[str] = []

    def line(state: str, label: str, detail: str = "") -> None:
        mark = {"ok": "✅", "warn": "⚠️", "bad": "❌"}[state]
        rows.append(f"{mark} <b>{label}</b>" + (f" — {detail}" if detail else ""))

    # 1. הבסיס: בלי הרשאות ובלי זיהוי מנהלים שום דבר אחר לא ירוץ
    if not is_admin:
        line("bad", i18n.t("diag.rights", lg), i18n.t("diag.not_admin", lg))
    elif missing:
        line("warn", i18n.t("diag.rights", lg),
             ", ".join(i18n.t(k, lg) for k in missing))
    else:
        line("ok", i18n.t("diag.rights", lg))
    line("ok" if admins else "bad", i18n.t("diag.admins", lg),
         str(len(admins)) if admins else i18n.t("diag.no_admin_list", lg))

    # קבוצת נושאים: מה הבוט רואה, ואיפה הוא עונה. התלונה "הוא עובד
    # רק בנושא הראשי" נולדה מכך שהוא **ענה** תמיד בכללי, ולכן זה
    # נאמר כאן במפורש ולא נשאר לניחוש.
    if getattr(msg.chat, "is_forum", False):
        line("ok", i18n.t("diag.forum", lg),
             i18n.t("diag.forum_here", lg, topic=_thread_of(msg) or 1))
    # השעה שהבוט רואה, ולפיה כל לוח השעות. ההפרש בין מה שכתוב כאן
    # לבין השעון של המנהל הוא ההסבר המלא ל"קבעתי אחת בלילה ולא קרה
    # כלום".
    raw_hours = db.get(chat_id, "hours", "") or ""
    zone = (db.get(chat_id, "tz", "") or "").strip()
    if raw_hours or zone:
        line("ok" if zone else "warn", i18n.t("tz.title", lg),
             _local_now(chat_id) + (f" · {zone}" if zone
                                    else " · " + i18n.t("tz.unset", lg)))

    # ── למה הקבוצה נסגרה או לא ────────────────────────────────────
    #
    # "יש קבוצה שהיה צריך לסגור בשלוש והוא לא סגר." בלי השורות
    # האלה אין שום דרך לדעת למה: הכול נראה תקין מבחוץ. כאן נאמר
    # מה הלוח רוצה עכשיו, מה המצב בפועל, ומי מחזיק את הנעילה —
    # ושלושתם יחד מסבירים כל מקרה.
    if raw_hours or db.get(chat_id, "shabbat", "0") == "1":
        act = db.one("SELECT active FROM chats WHERE chat_id=?", (chat_id,))
        alive = bool(act["active"]) if act else False
        # קבוצה שאינה "פעילה" **אינה נסרקת בכלל** על ידי לולאת
        # התזמון. זו הייתה הסיבה בשטח, והיא בלתי נראית לחלוטין.
        line("ok" if alive else "bad", i18n.t("diag.sched_live", lg),
             i18n.t("diag.sched_live_yes" if alive
                    else "diag.sched_live_no", lg))
        locked = db.get(chat_id, "lockdown", "0") == "1"
        owner = db.get(chat_id, AUTOLOCK_KEY, "") or "—"
        if raw_hours:
            want_open = grouphours.is_open(raw_hours, tz_offset=_tz_of(chat_id))
            agree = want_open != locked
            line("ok" if agree else "warn", i18n.t("diag.sched_now", lg),
                 i18n.t("diag.sched_state", lg,
                        want=i18n.t("diag.open" if want_open
                                    else "diag.closed", lg),
                        real=i18n.t("diag.closed" if locked
                                    else "diag.open", lg)))
        line("ok", i18n.t("diag.sched_owner", lg), owner)
    if not _can_read_all:
        line("ok" if is_admin else "bad", i18n.t("diag.privacy", lg),
             i18n.t("diag.privacy_admin" if is_admin
                    else "diag.privacy_off", lg))

    # 2. ברכות — שלושת מסלולי השקט
    for key, on_key, label, cmd in (
            (WELCOME_KEY, "welcome_on", "diag.welcome", "/welcome"),
            (GOODBYE_KEY, "goodbye_on", "diag.goodbye", "/goodbye")):
        raw = db.get(chat_id, key, "") or ""
        if db.get(chat_id, on_key, "1") != "1":
            line("warn", i18n.t(label, lg), i18n.t("diag.switch_off", lg))
        elif not raw.strip():
            # לא "שבור" אלא לא מוגדר — וזו בדיוק המלכודת: המתג דלוק,
            # אין נוסח, ולכן שום דבר לא נשלח ואף אחד לא אומר למה.
            line("warn", i18n.t(label, lg),
                 i18n.t("diag.no_text", lg) + f" — <code>{cmd} …</code>")
        else:
            bad = tpl.check_html(raw)
            if bad:
                line("bad", i18n.t(label, lg), bad)
            else:
                line("ok", i18n.t(label, lg),
                     tpl.esc(raw.splitlines()[0][:40]))

    # 3. שאר המערכות, לפי מה שיש בהן בפועל
    rules = (db.get(chat_id, RULES_KEY, "") or "").strip()
    line("ok" if rules else "warn", i18n.t("diag.rules", lg),
         "" if rules else i18n.t("diag.no_text", lg)
         + " — <code>/setrules …</code>")
    line("ok" if db.get(chat_id, "captcha", "0") == "1" else "warn",
         i18n.t("sec.captcha", lg),
         "" if db.get(chat_id, "captcha", "0") == "1"
         else i18n.t("settings.off", lg))
    line("ok" if db.get(chat_id, "flood", "1") == "1" else "warn",
         i18n.t("sec.flood", lg),
         "" if db.get(chat_id, "flood", "1") == "1"
         else i18n.t("settings.off", lg))

    counts = (
        ("diag.locks", len(locks.get_all(chat_id))),
        ("diag.blocks", len(blocks.all(chat_id))),
        ("diag.filters", len(filters.all(chat_id))),
        ("diag.notes", len(notes.names(chat_id, include_admin=True))),
        ("diag.cmds", cmds.count(chat_id)),
        ("diag.sched", len(sched.all(chat_id))),
        ("diag.autos", len(auto.rules_for(db, chat_id))),
        ("diag.reports", rpt.open_count(chat_id)),
    )
    rows.append("")
    rows.append(" · ".join(f"{i18n.t(k, lg)} {n}" for k, n in counts))

    # 4. AI — שלושה מתגים ושלוש סיבות אפשריות לשקט
    if not ai.pools:
        line("warn", i18n.t("sec.ai", lg), i18n.t("ai.no_keys", lg))
    else:
        for sw, label, need_see in (("ai", "sec.ai", False),
                                    ("aivision", "sw.aivision", True),
                                    ("aivoice", "sw.aivoice", True)):
            on = db.get(chat_id, sw, "0") == "1"
            if on and need_see and not brain.can_see:
                line("bad", i18n.t(label, lg), i18n.t("vision.no_keys", lg))
            else:
                line("ok" if on else "warn", i18n.t(label, lg),
                     "" if on else i18n.t("settings.off", lg))

    # 5. אתה
    role = perms.role_of(chat_id, msg.from_user.id)
    seen = msg.from_user.id in admins or role in ("owner", "admin",
                                                  "super_admin")
    line("ok" if seen else "warn", i18n.t("diag.you", lg),
         role if seen else f"{role} · {i18n.t('diag.not_seen', lg)}")

    rows.append("")
    rows.append("<i>" + i18n.t("diag.hint", lg) + "</i>")
    await reply(msg, i18n.t("diag.title", lg) + "\n\n" + "\n".join(rows))


@dp.message(Command("health"))
async def cmd_health(msg: Message):
    touch(msg)
    s = guard.stats()
    await reply(msg, T(msg, "health.line", v=db.version, calls=s["calls"],
                       ms=s["avg_wait_ms"]))


def _parse_duration(txt: str) -> Optional[int]:
    m = re.match(r"^(\d+)([smhd])$", txt.strip(), re.I)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    return n * {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]


async def _mod_cmd(msg: Message, kind: str, perm: str):
    target = _target_of(msg)
    if target is None:
        await reply(msg, T(msg, "err.need_reply"))
        return
    args = (msg.text or "").split()[1:]
    dur = _parse_duration(args[0]) if args else None
    reason = " ".join(args[1:] if dur else args) or ""
    okay = await apply_action(msg.chat.id, target, kind, dur, reason,
                              msg.from_user.id, "command")
    if not okay:
        await reply(msg, T(msg, "err.failed"))
        return
    lbl = T(msg, {"mute": "act.muted", "ban": "act.banned",
                  "kick": "act.kicked"}[kind])
    tail = T(msg, "act.reason", reason=reason) if reason else ""
    await reply(msg, f"{lbl}.{tail}")


@dp.message(Command("ban"))
@needs("user.ban")
async def cmd_ban(msg: Message):
    touch(msg); await _mod_cmd(msg, "ban", "user.ban")


@dp.message(Command("mute"))
@needs("user.mute")
async def cmd_mute(msg: Message):
    touch(msg); await _mod_cmd(msg, "mute", "user.mute")


@dp.message(Command("kick"))
@needs("user.kick")
async def cmd_kick(msg: Message):
    touch(msg); await _mod_cmd(msg, "kick", "user.kick")


# ── שמות שמשתמשי Rose מצפים להם ───────────────────────────────────────────
#
# מי שעובר מבוט אחר מקליד את מה שהוא מכיר, ופקודה שאינה קיימת
# נראית כמו בוט חסר — גם כשהיכולת קיימת בדיוק, בשם אחר. ‎/ban 2h‎
# כבר תמך במשך זמן; מה שחסר היה השם.
@dp.message(Command("tban"))
@needs("user.ban")
async def cmd_tban(msg: Message):
    """חסימה זמנית. זהה ל-‎/ban <זמן>‎, ודורשת את הזמן במפורש."""
    touch(msg)
    if not _parse_duration(((msg.text or "").split() + [""])[1]):
        await reply(msg, T(msg, "mod.need_time", cmd="/tban"))
        return
    await _mod_cmd(msg, "ban", "user.ban")


@dp.message(Command("tmute"))
@needs("user.mute")
async def cmd_tmute(msg: Message):
    """השתקה זמנית. זהה ל-‎/mute <זמן>‎."""
    touch(msg)
    if not _parse_duration(((msg.text or "").split() + [""])[1]):
        await reply(msg, T(msg, "mod.need_time", cmd="/tmute"))
        return
    await _mod_cmd(msg, "mute", "user.mute")


@dp.message(Command("unban"))
@needs("user.unban")
async def cmd_unban(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "err.need_reply"))
        return
    with contextlib.suppress(TelegramAPIError):
        await bot.unban_chat_member(msg.chat.id, t, only_if_banned=True)
    mod.lift(msg.chat.id, t, "ban", msg.from_user.id)
    await reply(msg, T(msg, "act.unbanned"))


@dp.message(Command("unmute"))
@needs("user.unmute")
async def cmd_unmute(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "err.need_reply"))
        return
    with contextlib.suppress(TelegramAPIError):
        await bot.restrict_chat_member(msg.chat.id, t, UNMUTED)
    mod.lift(msg.chat.id, t, "mute", msg.from_user.id)
    await reply(msg, T(msg, "act.unmuted"))


@dp.message(Command("warn"))
@needs("user.warn")
async def cmd_warn(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "err.need_reply"))
        return
    reason = " ".join((msg.text or "").split()[1:])
    out = mod.warn(msg.chat.id, t, msg.from_user.id, reason, "command")
    if out.threshold_hit:
        await apply_action(msg.chat.id, t, out.kind, out.duration,
                           out.reason, msg.from_user.id, "policy")
        await reply(msg, T(msg, "warn.triggered", n=out.warns,
                           action=out.label))
    else:
        tail = T(msg, "act.reason", reason=reason) if reason else ""
        await reply(msg, T(msg, "warn.added", n=out.warns) + tail)


@dp.message(Command("unwarn", "rmwarn"))
@needs("user.unwarn")
async def cmd_unwarn(msg: Message):
    touch(msg)
    t = _target_of(msg)
    if t is None:
        await reply(msg, T(msg, "err.need_reply"))
        return
    n = mod.unwarn(msg.chat.id, t, msg.from_user.id)
    await reply(msg, T(msg, "warn.removed", n=n))


@dp.message(Command("warns"))
@needs("user.warn")
async def cmd_warns(msg: Message):
    touch(msg)
    t = _target_of(msg) or msg.from_user.id
    n = mod.warn_count(msg.chat.id, t)
    await reply(msg, T(msg, "warn.count", n=n))


@dp.message(Command("purge"))
@needs("chat.purge")
async def cmd_purge(msg: Message):
    """מוחק מההודעה שהשבת עליה ועד הפקודה."""
    touch(msg)
    args = (msg.text or "").split()[1:]
    count = _int(args[0], 0) if args else 0
    if count:
        if count > PURGE_MAX:
            await reply(msg, T(msg, "purge.too_many", n=PURGE_MAX))
            return
        first = max(msg.message_id - count, 1)
    elif msg.reply_to_message:
        first = msg.reply_to_message.message_id
        if msg.message_id - first > PURGE_MAX:
            await reply(msg, T(msg, "purge.too_many", n=PURGE_MAX))
            return
    else:
        await reply(msg, T(msg, "purge.usage"))
        return
    n = 0
    for mid in range(first, msg.message_id + 1):
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(msg.chat.id, mid)
            n += 1
    audit.log(msg.chat.id, "chat.purge", actor_id=msg.from_user.id,
              after=n, severity="medium")
    await send(msg.chat.id, T(msg, "purge.done", n=n), clean_after=10,
               thread_id=_thread_of(msg))


@dp.message(Command("role"))
@needs("roles.assign")
async def cmd_role(msg: Message):
    touch(msg)
    target = _target_of(msg)
    parts = (msg.text or "").split()
    if target is None or len(parts) < 2 or parts[1] not in RANK:
        await reply(msg, T(msg, "role.pick", roles=", ".join(RANK)))
        return
    old = perms.role_of(msg.chat.id, target)
    perms.set_role(msg.chat.id, target, parts[1])
    audit.log(msg.chat.id, "role.change", actor_id=msg.from_user.id,
              target_id=target, before=old, after=parts[1], severity="medium")
    await reply(msg, T(msg, "role.changed", before=old, after=parts[1]))


# ── פקודה מותאמת: המטפל האחרון ─────────────────────────────────────────────
# נרשם **אחרי** כל ‎Command(...)‎ בקובץ, כי aiogram מריצה את המטפלים
# בסדר הרישום והראשון שמתאים מנצח. מטפל כזה למעלה היה קולט את ‎/ban‎
# לפני הפקודה עצמה — כלומר משתיק את האכיפה בשקט.
@dp.message(F.chat.type.in_(GROUP_TYPES), F.text.startswith("/"))
async def on_custom_command(msg: Message):
    touch(msg)
    if msg.from_user is None:
        return
    # אותו מתג ראשי שעוצר את מילות המפתח עוצר גם את הפקודות: התווית
    # שהמנהל רואה אומרת "תגובות למילים ולפקודות", ומתג שעוצר חצי
    # מהדברים שכתוב בו גרוע ממתג שלא קיים.
    if db.get(msg.chat.id, "replies", "1") != "1":
        return
    c = cmds.resolve(msg.chat.id, msg.text or "")
    if c is None:
        # לא פקודה מותאמת — אולי זו **הפקודה של תגובה**. אותה תגובה
        # בדיוק שעונה למילה, רק שקראו לה בשם השני שלה.
        fh = filters.by_alias(msg.chat.id, _cmd_of(msg))
        if fh is not None:
            await _run_filter(msg, fh,
                              staff=perms.rank_of(msg.chat.id,
                                                  msg.from_user.id)
                              >= RANK["moderator"])
        return
    name = c.name
    await sync_admins(msg.chat.id)
    if disabling.is_disabled(db, msg.chat.id, name) \
            and perms.rank_of(msg.chat.id,
                              msg.from_user.id) < RANK["moderator"]:
        return
    if c.admin_only and not perms.check(msg.chat.id, msg.from_user.id,
                                        "settings.read"):
        return
    cmds.bump(msg.chat.id, name)
    # **תשובת הפקודה אינה נמחקת.**
    #
    # הניקוי האוטומטי נבנה לפקודות ניהול — ‎/ban‎, ‎/settings‎ — שהתשובה
    # עליהן היא רעש. פקודה שהקבוצה הגדירה היא ההפך הגמור: בקבוצת
    # בקשות, ‎/סרטים‎ מחזיר את הסרט עצמו, וקובץ שנעלם אחרי חצי דקה
    # הוא בדיוק מה שהמשתמש בא בשבילו. מי שבכל זאת רוצה ניקוי מדליק
    # את ‎cleancmds‎.
    delay = (clean_delay(msg.chat.id)
             if db.get(msg.chat.id, "cleancmds", "0") == "1" else 0)
    if delay:
        _schedule_delete(msg.chat.id, msg.message_id, delay)
    await send_content(msg.chat.id, tpl.render_pick(c.content, _ctx(msg)),
                       c.media_id, c.media_kind, c.buttons or "",
                       clean_after=delay or None,
                       thread_id=_thread_of(msg))
    # ומה שצורף לפקודה הזאת — אותו מנגנון בדיוק כמו בפילטר.
    for extra in filters.items(msg.chat.id, name, "cmd")[:FILTER_ITEMS_MAX]:
        await send_content(msg.chat.id,
                           tpl.render_pick(extra["content"], _ctx(msg)),
                           extra["media_id"] or None,
                           extra["media_kind"] or None,
                           extra["buttons"] or "",
                           clean_after=delay or None,
                           thread_id=_thread_of(msg))


def _field_home(field: str) -> str:
    """לאיזה מסך חוזרים אחרי עריכת השדה."""
    if field in prompts.NUMBER_FIELDS:
        return "nums"
    if field == "aictx":
        return "aim"
    if field in prompts.SHAB_FIELDS:
        return "texts"
    return "texts"


def _after_field(chat_id: int, f, value: str, by: int) -> None:
    """תופעות לוואי של שמירה — במקום אחד.

    ברכה שנשמרה בזמן שהמתג שלה כבוי "נשמרה ולא קרה כלום", וזה בדיוק
    התסמין שאי אפשר לאבחן מבחוץ. לכן טקסט שנכתב מדליק את המתג שלו,
    ומחיקה שלו מכבה אותו."""
    pairs = {"welcome": "welcome_on", "goodbye": "goodbye_on"}
    sw = pairs.get(f.name)
    if sw:
        db.set(chat_id, sw, "1" if value.strip() else "0", by)
    if f.name in prompts.SHAB_FIELDS and value.strip():
        db.set(chat_id, "shabbat", "1", by)


@dp.message(F.chat.type == ChatType.PRIVATE)
async def on_private_text(msg: Message):
    """ההודעה שאחרי הלחיצה. זה מה שמחליף את הפקודות עם הטקסט.

    רשום **אחרי** כל הפקודות ולפני כלום: הודעה פרטית שאינה פקודה
    ואין לה המתנה פתוחה מקבלת את מסך הבית, כי זה מה שאדם שכתב לבוט
    "היי" מצפה לראות."""
    touch(msg)
    if msg.from_user is None:
        return
    lg = lang_of(msg)
    # איסוף פעיל קודם לכל: המנהל שולח עכשיו את ההודעות שההדק יחזיר.
    if _bulk_pm and await _pm_take(msg):
        return
    w = waiting.get(msg.from_user.id)
    if w is None:
        if (msg.text or "").startswith("/"):
            return
        sc = panel.home(await my_groups_live(msg.from_user.id), lg,
                   _bot_username,
                   owner=is_owner(msg.from_user.id))
        await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))
        return

    waiting.clear(msg.from_user.id)
    f = prompts.FIELDS[w.field]
    if not perms.check(w.chat_id, msg.from_user.id, f.perm):
        await send(msg.chat.id, i18n.t("err.need_admin", lg), is_group=False)
        return
    raw = msg.text or msg.caption or ""
    if w.field in ("repcmd", "repword"):
        await _reply_wizard(msg, w.chat_id, w.field, raw, w.arg)
        return
    if w.field == "hrange":
        okay = _save_day_range(w.chat_id, w.arg, raw, msg.from_user.id)
        await send(msg.chat.id,
                   i18n.t("field.saved" if okay else "hours.usage", lg),
                   is_group=False)
        if okay:
            sc = _screen_for(w.chat_id, "hours", "")
            await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))
        return
    if f.kind == prompts.CONTENT:
        # טקסט או מדיה — מה שהמנהל שלח הוא מה שהקבוצה תקבל.
        text, mid, mkind = _collect_media(msg)
        if text.strip() and tpl.check_html(text):
            await send(msg.chat.id, i18n.t("err.bad_html", lg,
                                           why=tpl.check_html(text)),
                       is_group=False)
            return
        db.set(w.chat_id, f.key, text[:f.maxlen], msg.from_user.id)
        db.set(w.chat_id, f.key + "_media", mid or "", msg.from_user.id)
        db.set(w.chat_id, f.key + "_kind", mkind or "", msg.from_user.id)
        await send(msg.chat.id, i18n.t("state.saved", lg), is_group=False)
        sc = panel.state_msg_screen(w.chat_id, w.field, text, mid or "", lg)
        await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))
        return
    value, err = prompts.validate(w.field, raw)
    if value is None:
        await send(msg.chat.id, i18n.t(err, lg), is_group=False)
        return
    if f.kind == prompts.SPEC and value and not parse_policy(value):
        await send(msg.chat.id, i18n.t("warns.limit_usage", lg),
                   is_group=False)
        return
    if value and f.kind == prompts.TEXT:
        why = tpl.check_html(value)
        if why:
            await send(msg.chat.id, i18n.t("err.bad_html", lg, why=why),
                       is_group=False)
            return
    before = db.get(w.chat_id, f.key, "") or ""
    db.set(w.chat_id, f.key, value, msg.from_user.id)
    _after_field(w.chat_id, f, value, msg.from_user.id)
    audit.log(w.chat_id, "settings.write", actor_id=msg.from_user.id,
              before=f"{f.key}={before[:40]}", after=f"{f.key}={value[:40]}",
              source="button", severity="medium")
    sc = _screen_for(w.chat_id, _field_home(w.field), "")
    await send(msg.chat.id,
               i18n.t("field.saved" if value else "field.cleared", lg),
               is_group=False)
    if sc is not None:
        await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))


async def _undo_action(chat_id: int, it, by: int) -> bool:
    """ביטול של מה שהבוט עשה: שחרור חסימה או השתקה, ומחיקת אזהרה.

    זה הצד השני של היומן. בלי כפתור ביטול, "ראיתי שהוא טעה" נשאר
    ידיעה; איתו זה תיקון בלחיצה — וזה ההבדל בין מנהל שסומך על הבוט
    לבין מנהל שמכבה אותו."""
    done = False
    try:
        if it.action in ("ban", "tban"):
            await bot.unban_chat_member(chat_id, it.user_id,
                                        only_if_banned=True)
            done = True
        elif it.action in ("mute", "tmute"):
            await bot.restrict_chat_member(chat_id, it.user_id, OPEN_CHAT)
            done = True
    except TelegramAPIError as e:
        log.warning("ביטול %s על %s נכשל: %s", it.action, it.user_id, e)
        return False
    if it.action == "warn":
        done = bool(mod.unwarn(chat_id, it.user_id, by))
    if done:
        audit.log(chat_id, "proof.undo", actor_id=by, target_id=it.user_id,
                  before=it.action, after="undone", source="button",
                  severity="medium")
    return done


# ── איסוף בצ'אט הפרטי ─────────────────────────────────────────────────────
# ‎_bulk‎ ממופתח ב-‎(צ'אט, משתמש)‎ ועובד בתוך הקבוצה. בפרטי אין את
# הקבוצה בהודעה עצמה, ולכן יש מיפוי נפרד: משתמש → מה הוא בונה ולאיזו
# קבוצה. זה גם מה שמאפשר לבנות תגובה לקבוצה בלי לשלוח אליה ולו הודעה
# אחת — וזה בדיוק מה שהפאנל הזה נועד לעשות.
# ‎(קבוצה, סוג, שם, מתי התחיל, מזהה ההודעה של הלוח)‎.
#
# מזהה ההודעה הוא מה שהופך את זה ללוח אחד. קודם כל הודעה שנאספה
# ייצרה לוח חדש משלה עם כפתור "סיימתי", ולכן מי ששלח שלושים קבצים
# קיבל שלושים "סיימתי" — ואת כולם צריך לגלול כדי להגיע לאחרון.
# עכשיו הלוח נשלח פעם אחת ו**נערך במקום**: הכפתור נשאר תמיד למטה,
# והמונה מתעדכן בתוכו.
_bulk_pm: dict[int, tuple[int, str, str, float, int]] = {}


# איסוף שפג, כדי שאפשר יהיה **לומר** שהוא פג. סגירה שקטה היא
# הגרסה הגרועה ביותר: המשתמש ממשיך לשלוח, שום דבר לא נשמר, ואין
# שום סימן.
_bulk_gone: dict[int, tuple[int, str]] = {}


def _pm_bulk(user_id: int) -> Optional[tuple[int, str, str]]:
    got = _bulk_pm.get(user_id)
    if got is None:
        return None
    chat_id, kind, trigger, since, _mid = got
    if time.time() - since > BULK_TTL:
        _bulk_pm.pop(user_id, None)
        _bulk_gone[user_id] = (chat_id, trigger)
        return None
    return chat_id, kind, trigger


def _bulk_touch(user_id: int) -> None:
    """מאריך את האיסוף. נקרא על כל פריט שנקלט."""
    got = _bulk_pm.get(user_id)
    if got is not None:
        _bulk_pm[user_id] = got[:3] + (time.time(), got[4])


def _rep_label(kind: str, name: str) -> str:
    return ("/" + name) if kind == "c" else name


def _rep_count(chat_id: int, kind: str, name: str) -> int:
    """כמה הודעות ההדק מחזיר בפועל — כולל ההודעה שלו עצמו, אם יש."""
    k = "cmd" if kind == "c" else "filter"
    n = filters.item_count(chat_id, name, k)
    if kind == "c":
        c = cmds.get(chat_id, name)
        own = bool(c and ((c.content or "").strip() or c.media_id))
    else:
        fh = filters.check(chat_id, name)
        own = bool(fh and ((fh.content or "").strip() or fh.media_id))
    return n + int(own)


def _reps_lists(chat_id: int) -> tuple[list, list]:
    words = [(t, _rep_count(chat_id, "f", t), on, alias, fid)
             for t, on, alias, fid in filters.listing(chat_id)]
    commands = [(c.name, _rep_count(chat_id, "c", c.name),
                 cmds.id_of(chat_id, c.name))
                for c in cmds.list(chat_id)]
    return words, commands


async def _pm_take(msg: Message) -> bool:
    """הודעה בפרטי שנאספת להדק. ‎True‎ = נבלעה."""
    got = _pm_bulk(msg.from_user.id)
    if got is None:
        # נסגר הרגע מחוסר פעילות? **אומרים**, פעם אחת. מי שחזר אחרי
        # שעה וממשיך לשלוח צריך לדעת שההודעות כבר לא נשמרות — ולא
        # לגלות את זה בסוף, כשהמונה לא זז.
        gone = _bulk_gone.pop(msg.from_user.id, None)
        if gone is not None:
            cid, trg = gone
            n = _rep_count(cid, "f", trg)
            await send(msg.chat.id,
                       i18n.t("rep.collect_closed", lang_of(msg),
                              name=tpl.esc(trg), n=n),
                       is_group=False,
                       markup=kb(panel.Screen("", [[(
                           "➕ " + i18n.t("rep.add_more", lang_of(msg)),
                           panel.cb(cid, "repadd",
                                    f"f|{filters.id_of(cid, trg)}"))]])))
            return True
        return False
    chat_id, kind, trigger = got
    lg = lang_of(msg)
    if not perms.check(chat_id, msg.from_user.id,
                       "filters.write" if kind == "filter"
                       else "customcmd.write"):
        _bulk_pm.pop(msg.from_user.id, None)
        await send(msg.chat.id, i18n.t("err.need_admin", lg), is_group=False)
        return True
    if filters.item_count(chat_id, trigger, kind) >= FILTER_ITEMS_MAX:
        _bulk_pm.pop(msg.from_user.id, None)
        await send(msg.chat.id,
                   i18n.t("filter.too_many", lg, n=FILTER_ITEMS_MAX),
                   is_group=False)
        return True
    text, mid, mkind = _collect_media(msg)
    if not filters.add_item(chat_id, trigger, text, media_id=mid or "",
                            media_kind=mkind or "", kind=kind):
        return True
    _bulk_touch(msg.from_user.id)
    n = _rep_count(chat_id, "c" if kind == "cmd" else "f", trigger)
    sc = panel.collecting_screen(
        chat_id, _rep_label("c" if kind == "cmd" else "f", trigger), n, lg)
    await _bulk_board(msg, sc)
    return True


async def _bulk_board(msg: Message, sc: panel.Screen) -> None:
    """לוח אחד שמתעדכן, ולא הודעה חדשה לכל פריט.

    אם העריכה נכשלת — הלוח נמחק, או שטלגרם דוחה "אין שינוי" — שולחים
    אחד חדש וזוכרים אותו. כך גם מי ששלח שלוש מאות הודעות רואה כפתור
    אחד, והוא תמיד האחרון בשיחה."""
    got = _bulk_pm.get(msg.from_user.id)
    mid = got[4] if got else 0
    if mid:
        try:
            await bot.edit_message_text(sc.text, chat_id=msg.chat.id,
                                        message_id=mid, reply_markup=kb(sc))
            return
        except TelegramAPIError:
            pass
    # אם אין לוח לערוך — שולחים אחד **ומיד זוכרים אותו**, כך שההודעה
    # הבאה תערוך אותו ולא תוסיף עוד אחד. זה ההבדל בין מונה שמתעדכן
    # בשקט לבין שלושים הודעות "סיימתי" שצריך לגלול.
    sent = await send(msg.chat.id, sc.text, is_group=False, markup=kb(sc))
    if sent is not None and got is not None:
        _bulk_pm[msg.from_user.id] = got[:4] + (sent.message_id,)


async def _reply_wizard(msg: Message, chat_id: int, field: str,
                        raw: str, arg: str) -> None:
    """שני שלבים: שם הפקודה, ואז המילה. ואז שקט עד "סיימתי".

    הבקשה, במילים של מי שביקש: "אני שולח את הפקודה — כותב לי קיבלתי
    את הפקודה, עכשיו את המילה. שולח את המילה — קיבלתי. אחר כך תשלח
    כל מה שצריך, וכשתסיים תלחץ על הכפתור. וזה לא מגיב ככה לכל הודעה."

    לכן בדיוק שתי תשובות כאן, ואפס בזמן האיסוף."""
    lg = lang_of(msg)
    val = (raw or "").strip().lstrip("/").split("@")[0]

    if field == "repcmd":
        # ‎-‎ מדלג: יש מי שרוצה רק מילה, ואין סיבה להכריח אותו להמציא
        # פקודה שלא ישתמש בה.
        cmd_name = ""
        if val and val not in ("-", "דלג", "skip"):
            err = customcmd.check_name(val)
            if err:
                await send(msg.chat.id,
                           i18n.t(err, lg, name=tpl.esc(val),
                                  max=customcmd.MAX_PER_CHAT), is_group=False)
                waiting.start(msg.from_user.id, chat_id, "repcmd")
                return
            cmd_name = customcmd.normalize(val)
            # תפוסה? אומרים **מי** מחזיק אותה, ונשארים באותו שלב.
            # "אי אפשר" בלי לומר על ידי מי הוא מבוי סתום.
            holder = filters.alias_taken(chat_id, cmd_name)
            if holder:
                await send(msg.chat.id,
                           i18n.t("rep.cmd_taken", lg,
                                  cmd=tpl.esc("/" + cmd_name),
                                  who=tpl.esc(holder)), is_group=False)
                waiting.start(msg.from_user.id, chat_id, "repcmd")
                return
        waiting.start(msg.from_user.id, chat_id, "repword", arg=cmd_name)
        await send(msg.chat.id,
                   i18n.t("rep.got_cmd" if cmd_name else "rep.no_cmd", lg,
                          cmd=tpl.esc("/" + cmd_name) if cmd_name else ""),
                   is_group=False)
        return

    # שלב שני: המילה. היא השם האמיתי של התגובה.
    word = val.lower()
    if not word or len(word) > 40:
        await send(msg.chat.id, i18n.t("rep.need_word", lg), is_group=False)
        waiting.start(msg.from_user.id, chat_id, "repword", arg=arg)
        return
    # ‎שם | תווית‎ — שתי סדרות באותו שם.
    #
    # "יש את אווטאר המצויר ואת האמיתי." שתיהן נקראות אווטאר, וזה
    # נכון; מה שצריך הוא להבדיל ביניהן ברגע הבחירה, לא להכריח שם
    # מלאכותי. ‎אווטאר | מצויר‎ יוצר גרסה תחת השם המשותף, ומי שיכתוב
    # "אווטאר" יקבל כפתורים.
    group, variant = word, ""
    if "|" in word:
        a, _, b = word.partition("|")
        group, variant = a.strip(), b.strip()[:40]
    name = f"{group} ({variant})" if variant else group
    if not group:
        await send(msg.chat.id, i18n.t("rep.need_word", lg), is_group=False)
        waiting.start(msg.from_user.id, chat_id, "repword", arg=arg)
        return
    # מילה שכבר קיימת **אינה נדרסת**. ‎add‎ מוחק ומכניס מחדש, ולכן
    # הדק קיים היה מאבד בשקט את כל ההודעות שנבנו בו — ומנהל שחשב
    # שהוא מוסיף גילה שהוא מחק.
    if name in filters.triggers(chat_id):
        await send(msg.chat.id,
                   i18n.t("rep.word_taken", lg, word=tpl.esc(name)),
                   is_group=False)
        waiting.start(msg.from_user.id, chat_id, "repword", arg=arg)
        return
    word = name
    filters.add(chat_id, word, "", allow_empty=True,
                vargroup=group, variant=variant)
    if arg:
        filters.set_alias(chat_id, word, arg)
    audit.log(chat_id, "filter.add", actor_id=msg.from_user.id, after=word,
              source="button", severity="info")
    _bulk_pm[msg.from_user.id] = (chat_id, "filter", word, time.time(), 0)
    sc = panel.collecting_screen(chat_id, _rep_label("f", word),
                                 _rep_count(chat_id, "f", word), lg)
    also = ("\n" + i18n.t("rep.also_cmd", lg, cmd=tpl.esc("/" + arg))
            if arg else "")
    sent = await send(msg.chat.id,
                      i18n.t("rep.got_word", lg, word=tpl.esc(word), cmd=also)
                      + "\n\n" + sc.text,
                      is_group=False, markup=kb(sc))
    if sent is not None:
        _bulk_pm[msg.from_user.id] = (chat_id, "filter", word, time.time(),
                                      sent.message_id)


@dp.message(F.chat.type.in_(GROUP_TYPES))
async def on_service_message(msg: Message):
    """כל שאר הודעות השירות: שם, תמונה, נעיצה, שיחות, נושאים.

    רשום **אחרי** כל המטפלים האחרים, ומטפל רק במה שאיש לא טיפל בו:
    הודעה עם טקסט או מדיה כבר נבלעה קודם, ולכן מה שמגיע לכאן הוא
    הודעת שירות או כלום."""
    kind = _service_kind(msg)
    if not kind or kind == "join":
        return                       # הצטרפות ועזיבה מטופלות במקומן
    if _service_on(msg.chat.id, kind):
        _schedule_delete(msg.chat.id, msg.message_id, 3)


# ── הפאנל הפרטי ────────────────────────────────────────────────────────────
def _stats(chat_id: int) -> dict:
    day = time.time() - 86400
    return {
        "members": (db.one("SELECT COUNT(*) c FROM members WHERE chat_id=?",
                           (chat_id,)) or {"c": 0})["c"],
        "locks": len(locks.get_all(chat_id)),
        "warns": (db.one("""SELECT COUNT(*) c FROM warnings
                            WHERE chat_id=? AND revoked_at IS NULL""",
                         (chat_id,)) or {"c": 0})["c"],
        "actions_today": (db.one("""SELECT COUNT(*) c FROM audit_log
                                    WHERE chat_id=? AND ts>?""",
                                 (chat_id, day)) or {"c": 0})["c"],
        "lockdown": db.get(chat_id, "lockdown", "0") == "1",
    }


def _title(chat_id: int) -> str:
    r = db.one("SELECT title FROM chats WHERE chat_id=?", (chat_id,))
    return (r["title"] if r else "") or str(chat_id)


def _screen_for(chat_id: int, name: str, arg: str) -> Optional[panel.Screen]:
    lg = lang.for_chat(chat_id)
    if name == "main":
        return panel.main_menu(chat_id, _title(chat_id), _stats(chat_id), lg)
    if name == "locks":
        by = locks.by_group(chat_id)
        # ‎by_group‎ מחזיר זוגות ‎(מפתח, פעולה)‎ ולא שלשות. הפריקה
        # לשלושה ערכים זרקה ‎ValueError‎ בתוך הקולבק, וטלגרם אינה
        # מציגה שגיאה של בוט — הכפתור פשוט "לא הגיב". זה המצב
        # הגרוע מכול: תקלה שנראית כמו ממשק מת.
        counts = {g: sum(1 for _key, action in items if action != "off")
                  for g, items in by.items()}
        return panel.locks_groups(chat_id, counts, lg)
    if name == "lockg":
        if arg not in locks.by_group(chat_id):
            return None
        return panel.locks_in_group(chat_id, arg,
                                    locks.by_group(chat_id)[arg], lg)
    if name == "warns":
        top = [(r["user_id"], r["user_id"], r["c"]) for r in db.q(
            """SELECT user_id, COUNT(*) c FROM warnings
               WHERE chat_id=? AND revoked_at IS NULL
               GROUP BY user_id ORDER BY c DESC LIMIT 5""", (chat_id,))]
        return panel.warns_screen(
            chat_id, db.get(chat_id, "warn_policy", ""), top, lg)
    if name == "audit":
        return panel.audit_screen(
            chat_id, audit.recent(chat_id, 10),
            lambda t: time.strftime("%d/%m %H:%M", time.localtime(t)), lg)
    if name == "settings":
        return panel.settings_screen(chat_id, {
            "autoclean": db.get(chat_id, "autoclean", "30"),
            "silent": db.get(chat_id, "silent", "1")}, lg)
    if name == "lang":
        return panel.language_screen(chat_id, lg)
    if name == "sec":
        return panel.security_screen(chat_id, emerg.status(db, chat_id),
                                     _sec_numbers(chat_id), lg)
    if name == "sws":
        return panel.switch_groups_screen(chat_id, _switch_values(chat_id),
                                          lg)
    if name == "swg":
        return panel.switch_group_screen(
            chat_id, arg, _switch_values(chat_id), lg,
            clean=db.get(chat_id, "autoclean", "30"))
    if name == "swhelp":
        return panel.switches_help(chat_id, lg)
    if name == "texts":
        vals = {f.key: (db.get(chat_id, f.key, "") or "")
                for f in prompts.FIELDS.values()}
        return panel.texts_screen(chat_id, vals, lg,
                                  db.get(chat_id, "shabbat", "0") == "1")
    if name == "nums":
        vals = {prompts.FIELDS[n].key:
                (db.get(chat_id, prompts.FIELDS[n].key, "") or "")
                for n in prompts.NUMBER_FIELDS}
        return panel.numbers_screen(chat_id, vals, lg)
    if name == "greet":
        return panel.greet_screen(chat_id, {
            "private": db.get(chat_id, "welcome_private", "1") == "1",
            "clean": db.get(chat_id, "greet_clean", "0"),
            "on": db.get(chat_id, "welcome_on", "1") == "1",
            "text": db.get(chat_id, WELCOME_KEY, "") or ""}, lg)
    if name == "donate":
        return panel.donate_screen(lg)
    if name == "reps":
        words, commands = _reps_lists(chat_id)
        return panel.replies_screen(chat_id, words, commands, lg)
    if name == "hours":
        zone = (db.get(chat_id, "tz", "") or "").strip()
        label = (f"{panel.zone_label(zone, lg)} · "
                 f"{grouphours.offset_label(grouphours.zone_offset(zone))}"
                 if zone else "")
        return panel.hours_screen(
            chat_id, _hours_table(chat_id, db.get(chat_id, "hours", "") or "",
                                  lg),
            lg, zone=label, now=_local_now(chat_id))
    if name == "svcs":
        return panel.service_screen(
            chat_id, db.get(chat_id, "cleanservice", "0") == "1",
            {k: db.get(chat_id, f"clean_{k}", "1")
             for k, _label in panel.SERVICE_CATS}, lg)
    if name == "zones":
        return panel.zones_screen(
            chat_id, (db.get(chat_id, "tz", "") or "").strip(),
            max(0, _int(arg, 0)), lg)
    if name == "stmsgs":
        return panel.state_msgs_screen(chat_id, {
            f: db.get(chat_id, prompts.FIELDS[f].key, "") or ""
            for f, _label in panel.STATE_MSGS}, lg)
    if name == "proofs":
        page = max(0, _int(arg, 0))
        items = proof.recent(chat_id, 11, page * 10)
        return panel.proof_list(
            chat_id, items[:10],
            lambda t: time.strftime("%d/%m %H:%M", time.localtime(t)),
            lg, page, len(items) > 10)
    if name == "aim":
        return panel.ai_screen(chat_id, {
            "ai": db.get(chat_id, "ai", "1") == "1",
            "aivision": db.get(chat_id, "aivision", "1") == "1",
            "aivoice": db.get(chat_id, "aivoice", "0") == "1",
            "titles": db.get(chat_id, "ai_titles_ok", "1") == "1",
            "context": _ai_context(chat_id),
            "keys": bool(ai.pools)}, lg)
    return None


def _sec_numbers(chat_id: int) -> dict:
    day = time.time() - 86400
    return {
        "locks": len(locks.get_all(chat_id)),
        "blocks": len(blocks.all(chat_id)),
        "pending": pending.count(chat_id),
        "events": (db.one("""SELECT COUNT(*) c FROM audit_log
                             WHERE chat_id=? AND ts>? AND severity IN
                               ('medium','high','critical')""",
                          (chat_id, day)) or {"c": 0})["c"],
        "captcha": db.get(chat_id, "captcha", "0") == "1",
        "flood": db.get(chat_id, "flood", "1") == "1",
        "antiraid": db.get(chat_id, "antiraid", "1") == "1",
        "reports": db.get(chat_id, "reports", "1") == "1",
        "ai": db.get(chat_id, "ai", "1") == "1",
    }


@dp.callback_query(F.data.startswith("g:"))
async def on_callback(q: CallbackQuery):
    parsed = panel.parse_cb(q.data or "")
    if parsed is None:
        await q.answer(i18n.t("btn.unknown", i18n.normalize(
            q.from_user.language_code)))
        return
    chat_id, name, arg = parsed
    # שפת המסך. ‎chat_id=0‎ הוא מסך אישי (בית, שפה, כוכבים, תמיכה),
    # ושם השפה היא **של האדם** — זו שבחר בצ'אט הפרטי.
    #
    # קודם לכן נפלנו שם לשפת הטלגרם שלו, ולכן לחיצה על הכוכבים
    # החזירה ישראלי לעברית גם אחרי שבחר אנגלית במפורש. שפת הטלגרם
    # אינה בחירה, היא מה שהמכשיר שלו מוגדר אליו.
    lg = (lang.for_chat(chat_id) if chat_id
          else lang.for_chat(q.message.chat.id if q.message
                             else q.from_user.id))

    # שער אחד לכל פעולה על קבוצה. קודם כל בדיקת הרשאה ישבה בתוך
    # הענפים עצמם, מול המסד — וכשהמסד מיושן, מנהל שהוסר המשיך
    # לנהל. כאן זה נבדק מול טלגרם, פעם אחת, לפני הכול.
    #
    # ההודעה שמוחזרת היא "אין לך גישה" ולא "אין לך הרשאה": מי שהוסר
    # מניהול צריך להבין שהוא כבר לא שם, לא שהוא חסר הרשאה מסוימת.
    # ── בחירת גרסה ובחירת עונה, בקבוצה ─────────────────────────────
    # אלה הכפתורים היחידים שכל חבר לוחץ עליהם ולא רק מנהל: הם חלק
    # מהתשובה, לא מהניהול.
    if name in ("rpick", "rseas"):
        if q.message is None:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        token, _, rest = arg.partition("|")
        fid = _int(token, 0)
        trg = filters.name_by_id(chat_id, fid)
        if not trg:
            await q.answer(i18n.t("rep.gone", lg), show_alert=True)
            return
        fh = filters.check(chat_id, trg)
        season = _int(rest, 0) if name == "rseas" else None
        await q.answer()
        # ההודעה עם הכפתורים עשתה את שלה
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(q.message.chat.id, q.message.message_id)
        await _deliver(chat_id, q.message, trg, fid, fh, lg,
                       season)
        return

    if chat_id and not await _has_access(chat_id, q.from_user.id):
        await q.answer(i18n.t("err.no_access", lg), show_alert=True)
        with contextlib.suppress(TelegramAPIError):
            sc = panel.home(await my_groups_live(q.from_user.id), lg,
                            _bot_username,
                            owner=is_owner(q.from_user.id))
            await _edit(q, sc)
        return

    if name == "donate":
        await _edit(q, panel.donate_screen(lg))
        await q.answer()
        return

    if name == "star":
        n = _int(arg, 0)
        if n not in panel.STAR_AMOUNTS:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        await q.answer()
        await _send_invoice(q.from_user.id, n, lg)
        return

    if name == "mylang":
        # בורר השפה האישי, גם אחרי הבחירה הראשונה.
        here = q.message.chat.id if q.message else q.from_user.id
        await _edit(q, panel.welcome_screen(lang.for_chat(here)))
        await q.answer()
        return

    if name == "pick":
        # בחירת שפה אישית בצ'אט הפרטי. chat_id=0 כי עוד אין קבוצה.
        lang.set_chat(q.message.chat.id, arg)
        lg = i18n.normalize(arg)
        await _edit(q, panel.home(await my_groups_live(q.from_user.id), lg,
                   _bot_username,
                   owner=is_owner(q.from_user.id)))
        await q.answer(i18n.t("lang.set", lg))
        return

    # ── מסכי הבעלים ────────────────────────────────────────────────
    # נעולים ל-‎OWNER_ID‎ ולא להרשאה: מנהל של קבוצה אחת אינו אמור
    # לראות את רשימת כל השאר.
    if name in ("ogrps", "ogrp"):
        if not is_owner(q.from_user.id):
            await q.answer(i18n.t("own.only", lg), show_alert=True)
            return
        if name == "ogrps":
            page = max(0, _int(arg, 0))
            rows, tot = _owner_rows(page, panel.OWNER_PAGE)
            await _edit(q, panel.owner_groups(rows, page, tot, lg))
            await q.answer()
            return
        gid = _int(arg, 0)
        row = db.one("SELECT title, username FROM chats WHERE chat_id=?",
                     (gid,))
        if row is None:
            await q.answer(i18n.t("screen.unknown", lg), show_alert=True)
            return
        n = db.one("SELECT COUNT(*) c FROM members WHERE chat_id=?", (gid,))
        info = {"title": row["title"],
                "members": n["c"] if n else 0,
                "admin": await bot_is_admin(gid),
                "link": await _group_link(gid, row["username"])}
        await _edit(q, panel.owner_group(gid, info, _owner_actions(gid), lg))
        await q.answer()
        return

    if name == "home":
        # רענון התפריט האישי. מי שלא הריץ ‎/start‎ מחדש נשאר עם
        # רשימת הפקודות של היום שבו הריץ אותו — כולל פקודות שכבר
        # נמחקו. פנייה לטלגרם קורית רק כשהרשימה באמת השתנתה.
        await publish_personal_commands(q.from_user.id, lg)
        await _edit(q, panel.home(await my_groups_live(q.from_user.id), lg,
                                  _bot_username,
                                  owner=is_owner(q.from_user.id)))
        # בלי ‎answer‎ טלגרם משאירה גלגל מסתובב על הכפתור עד שייגמר
        # הזמן, גם כשהמסך כבר התחלף. זה נראה בדיוק כמו כפתור תקוע.
        await q.answer()
        return

    # העזרה יושבת לפני בדיקת ההרשאה לקבוצה: היא נפתחת בשיחה פרטית,
    # שבה ‎chat_id‎ הוא 0 ואין קבוצה להיבדק מולה.
    if name in ("help", "hc"):
        allowed = _help_for(q.message) if q.message else None
        if name == "help":
            await _edit(q, panel.help_menu(lg, allowed))
            await q.answer()
            return
        sc = panel.help_category(arg, lg, allowed)
        if sc is None:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        await _edit(q, sc)
        await q.answer()
        return

    # כל לחיצה נבדקת מחדש. מי שהודח מהניהול לא ימשיך לנהל דרך מסך פתוח.
    if not perms.check(chat_id, q.from_user.id, "settings.read"):
        await q.answer(i18n.t("err.not_your_group", lg), show_alert=True)
        return

    if name == "lock":
        if not perms.check(chat_id, q.from_user.id, "locks.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if arg not in LOCK_TYPES:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        cur = locks.get_all(chat_id).get(arg, ("off", None))[0]
        nxt = panel.next_in_cycle(panel.CYCLE, cur)
        locks.set(chat_id, arg, nxt)
        audit.log(chat_id, "lock.change", actor_id=q.from_user.id,
                  before=f"{arg}={cur}", after=f"{arg}={nxt}",
                  source="button", severity="info")
        # ‎LOCK_TYPES[arg]‎ הוא **שם הקבוצה עצמו**, מחרוזת. ‎[1]‎ חתך
        # ממנה אות אחת — ‎"media"[1]‎ = ‎"e"‎ — ואז ‎_screen_for‎ לא מצא
        # קבוצה כזאת והחזיר ‎None‎, ו-‎_edit‎ קרס על ‎None.text‎. בלי
        # עקבות בצ'אט: הכפתור פשוט לא הגיב.
        await _edit(q, _screen_for(chat_id, "lockg", LOCK_TYPES[arg]))
        await q.answer(panel.action_label(nxt, lg))
        return

    if name == "lockall":
        if not perms.check(chat_id, q.from_user.id, "locks.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        n = locks.set_many(chat_id, "delete" if arg == "on" else "off")
        audit.log(chat_id, "locks.bulk", actor_id=q.from_user.id,
                  after=f"{arg}×{n}", source="button", severity="medium")
        await _edit(q, _screen_for(chat_id, "locks", ""))
        await q.answer(i18n.t("locks.bulk", lg, n=n))
        return

    if name in ("sw", "sw1", "sw0"):
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if arg not in panel.SWITCH_KEYS | {"lockdown", "emergency",
                                           "ai_titles_ok"}:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        cur = db.get(chat_id, arg,
                     panel.SWITCH_DEFAULT.get(
                         arg, "1" if arg == "ai_titles_ok" else "0")) == "1"
        want = (not cur) if name == "sw" else (name == "sw1")
        if arg == "ai" and want and not ai.pools:
            await q.answer(i18n.t("ai.no_keys", lg), show_alert=True)
            return
        okay = await _set_switch(chat_id, arg, want, q.from_user.id)
        if name == "sw":
            # הכפתור הזה יושב בשני מסכים. מי שלחץ עליו במסך ה-AI
            # צריך לראות את מסך ה-AI מתעדכן, לא לקפוץ לרשימת המתגים.
            # חוזרים למסך שממנו לחצו, ולא לתפריט הראשי: מי שכיבה
            # מתג בתוך נושא רוצה להמשיך שם.
            grp = next((g[0] for g in panel.SWITCH_GROUPS if arg in g[2]), "")
            if arg in ("ai", "aivision", "aivoice", "ai_titles_ok"):
                back, barg = "aim", ""
            elif arg == "cleanservice":
                back, barg = "svcs", ""
            elif grp:
                back, barg = "swg", grp
            else:
                back, barg = "sws", ""
            await _edit(q, _screen_for(chat_id, back, barg))
        else:
            await _edit(q, panel.switch_screen(chat_id, arg, want, lg))
        gap = _switch_gap(chat_id, arg, lg) if want else ""
        if gap:
            await q.answer(gap, show_alert=True)
        else:
            await q.answer(i18n.t("saved" if okay else "err.failed", lg))
        return

    if name in ("gset", "goff"):
        if not perms.check(chat_id, q.from_user.id, "welcome.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if arg not in ("welcome", "goodbye"):
            await q.answer(i18n.t("btn.unknown", lg))
            return
        key = WELCOME_KEY if arg == "welcome" else GOODBYE_KEY
        if name == "goff":
            db.set(chat_id, key, "", q.from_user.id)
            await q.answer(i18n.t("greet.off", lg), show_alert=True)
            return
        db.set(chat_id, key, i18n.t(f"greet.default_{arg}", lg),
               q.from_user.id)
        db.set(chat_id, f"{arg}_on", "1", q.from_user.id)
        await q.answer(i18n.t("greet.set", lg), show_alert=True)
        return

    if name == "tgl":
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if arg not in ("captcha", "flood", "antiraid", "reports", "ai"):
            await q.answer(i18n.t("btn.unknown", lg))
            return
        cur = db.get(chat_id, arg, "1" if arg != "captcha" else "0") == "1"
        db.set(chat_id, arg, "0" if cur else "1", q.from_user.id)
        audit.log(chat_id, "settings.write", actor_id=q.from_user.id,
                  before=f"{arg}={int(cur)}", after=f"{arg}={int(not cur)}",
                  source="button", severity="medium")
        await _edit(q, _screen_for(chat_id, "sec", ""))
        await q.answer(i18n.t("saved", lg))
        return

    if name == "emerg":
        if not perms.check(chat_id, q.from_user.id, "emergency.toggle"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if emerg.is_on(db, chat_id):
            emerg.disable(db, chat_id, q.from_user.id)
            audit.log(chat_id, "emergency.off", actor_id=q.from_user.id,
                      source="button", severity="high")
            note = "emergency.off"
        else:
            emerg.enable(db, chat_id, q.from_user.id)
            audit.log(chat_id, "emergency.on", actor_id=q.from_user.id,
                      source="button", severity="critical")
            note = "emergency.on"
        await _edit(q, _screen_for(chat_id, "sec", ""))
        await q.answer(i18n.t(note, lg).replace("<b>", "").replace("</b>", "")
                       .split("\n")[0], show_alert=True)
        return

    if name == "ldown":
        if not perms.check(chat_id, q.from_user.id, "chat.lockdown"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        on = db.get(chat_id, "lockdown", "0") != "1"
        okay = await set_lockdown(chat_id, on, q.from_user.id)
        await _edit(q, _screen_for(chat_id, "main", ""))
        key = "lockdown.short_on" if on else "lockdown.short_off"
        await q.answer(i18n.t(key if okay else "err.failed", lg),
                       show_alert=True)
        return

    if name == "wpol":
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        db.set(chat_id, "warn_policy", panel.WARN_PRESETS.get(arg, ""),
               q.from_user.id)
        await _edit(q, _screen_for(chat_id, "warns", ""))
        await q.answer(i18n.t("policy.updated", lg))
        return

    if name == "setlang":
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        lang.set_chat(chat_id, arg)
        guessed = _guess_zone(chat_id, arg, q.from_user.id)
        audit.log(chat_id, "lang.change", actor_id=q.from_user.id,
                  before=lg, after=i18n.normalize(arg),
                  source="button", severity="info")
        await _edit(q, _screen_for(chat_id, "lang", ""))
        if guessed:
            # אומרים מה נקבע, ואיפה משנים. הגדרה ששונתה בלי שאיש
            # יודע היא הגדרה שתפתיע מישהו בלילה.
            await q.answer(i18n.t("tz.guessed", arg,
                                  zone=panel.zone_label(guessed, arg)),
                           show_alert=True)
        else:
            await q.answer(i18n.t("lang.set", arg))
        return

    if name in ("clean", "silent"):
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if name == "clean":
            cur = db.get(chat_id, "autoclean", "30")
            db.set(chat_id, "autoclean",
                   panel.next_in_cycle(panel.CLEAN_CYCLE, cur), q.from_user.id)
        else:
            db.set(chat_id, "silent",
                   "0" if db.get(chat_id, "silent", "1") == "1" else "1",
                   q.from_user.id)
        # הכפתור הזה יושב גם בתפריט "מה מנקים". מי שלחץ עליו שם
        # רוצה להישאר שם ולראות את המספר משתנה, ולא לקפוץ להגדרות.
        if arg == "swg":
            await _edit(q, _screen_for(chat_id, "swg", "clean"))
        else:
            await _edit(q, _screen_for(chat_id, "settings", ""))
        await q.answer(i18n.t("saved", lg))
        return

    # ── שבת ושעות פתיחה ───────────────────────────────────────────────
    # המסכים האלה נבנים ב-‎on_callback‎ ולא ב-‎_screen_for‎ מסיבה אחת:
    # הם צריכים ‎await‎ (משיכת זמנים), ו-‎_screen_for‎ היא סינכרונית.
    if name in ("shab", "shabsw", "shabcity", "setcity", "shabofs",
                "shabprev", "shabcities", "shabc2", "shabfmt",
                "hours", "hrday", "hrset", "hrm", "hrs", "hre",
                "hrh", "hrh2", "hrtype", "zones", "setz"):
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return

        if name == "shabsw":
            on = db.get(chat_id, "shabbat", "0") != "1"
            db.set(chat_id, "shabbat", "1" if on else "0", q.from_user.id)
            if not on and db.get(chat_id, AUTOLOCK_KEY, "") == "shab":
                await _auto_lock(chat_id, False, "", "")
            audit.log(chat_id, "settings.write", actor_id=q.from_user.id,
                      after=f"shabbat={int(on)}", source="button",
                      severity="medium")
        elif name == "setcity":
            if arg not in zmanim.CITIES:
                await q.answer(i18n.t("btn.unknown", lg))
                return
            db.set(chat_id, "shabbat_city", arg, q.from_user.id)
        elif name == "shabofs":
            cycles = {"before": panel.BEFORE_CYCLE, "after": panel.AFTER_CYCLE,
                      "notice": panel.NOTICE_CYCLE}
            if arg not in cycles:
                await q.answer(i18n.t("btn.unknown", lg))
                return
            key = f"shabbat_{arg}"
            cur = str(_int(db.get(chat_id, key, ""), {
                "before": zmanim.DEFAULT_BEFORE, "after": zmanim.DEFAULT_AFTER,
                "notice": zmanim.DEFAULT_NOTICE}[arg]))
            db.set(chat_id, key,
                   panel.next_in_cycle(cycles[arg], cur), q.from_user.id)
        elif name == "hrset":
            day, _, val = arg.partition("=")
            if day not in grouphours.DAYS:
                await q.answer(i18n.t("btn.unknown", lg))
                return
            raw = db.get(chat_id, "hours", "") or ""
            db.set(chat_id, "hours", grouphours.set_day(raw, day, val),
                   q.from_user.id)
            audit.log(chat_id, "settings.write", actor_id=q.from_user.id,
                      before=f"hours={raw}", after=f"hours={day}={val}",
                      source="button", severity="medium")

        if name in ("hours", "hrset"):
            await _edit(q, _screen_for(chat_id, "hours", ""))
            await q.answer(i18n.t("saved", lg) if name == "hrset" else "")
            return
        if name in ("zones", "setz"):
            if name == "setz":
                if arg not in grouphours.ZONES:
                    await q.answer(i18n.t("btn.unknown", lg))
                    return
                db.set(chat_id, "tz", arg, q.from_user.id)
                await _edit(q, _screen_for(chat_id, "hours", ""))
                await q.answer(i18n.t("tz.set", lg))
                return
            await _edit(q, _screen_for(chat_id, "zones", arg))
            await q.answer()
            return

        if name in ("hrm", "hrs", "hre", "hrh", "hrh2"):
            bits = arg.split(".")
            day = bits[0] if bits else ""
            mode = bits[1] if len(bits) > 1 else ""
            if day not in grouphours.DAYS or mode not in ("o", "c"):
                await q.answer(i18n.t("btn.unknown", lg))
                return
            if name == "hrm":
                await _edit(q, panel.hour_grid(chat_id, day, mode, None,
                                               False, lg))
                await q.answer()
                return
            if name == "hrh":              # מעבר שעות עגולות ⇄ חצאי שעות
                await _edit(q, panel.hour_grid(chat_id, day, mode, None,
                                               bits[2] == "1", lg))
                await q.answer()
                return
            if name == "hrh2":
                await _edit(q, panel.hour_grid(chat_id, day, mode,
                                               _int(bits[2], 0),
                                               bits[3] == "1", lg))
                await q.answer()
                return
            if name == "hrs":
                await _edit(q, panel.hour_grid(chat_id, day, mode,
                                               _int(bits[2], 0), False, lg))
                await q.answer()
                return
            a, b = _int(bits[2], 0) % 1440, _int(bits[3], 0) % 1440
            if a == b:
                # טווח של אפס דקות אינו טווח. ‎08:00-08:00‎ כיבה את
                # היום בשקט, וזה נראה כמו כפתור שלא עבד.
                await q.answer(i18n.t("hours.usage", lg), show_alert=True)
                return
            val = ("!" if mode == "c" else "") + \
                f"{a // 60:02d}:{a % 60:02d}-{b // 60:02d}:{b % 60:02d}"
            raw = db.get(chat_id, "hours", "") or ""
            db.set(chat_id, "hours", grouphours.set_day(raw, day, val),
                   q.from_user.id)
            audit.log(chat_id, "settings.write", actor_id=q.from_user.id,
                      before=f"hours={raw}", after=f"hours={day}={val}",
                      source="button", severity="medium")
            await _edit(q, _screen_for(chat_id, "hours", ""))
            await q.answer(i18n.t("saved", lg))
            return

        if name == "hrtype":
            if arg not in grouphours.DAYS:
                await q.answer(i18n.t("btn.unknown", lg))
                return
            waiting.start(q.from_user.id, chat_id, "hrange", arg=arg)
            cur = grouphours.parse(db.get(chat_id, "hours", "") or "").get(arg)
            sc = panel.waiting_screen(
                chat_id, "hrange",
                (("🔒 " if cur.mode == grouphours.SHUT else "") + cur.span)
                if cur and cur.mode in ("range", grouphours.SHUT) else "", lg)
            await _edit(q, sc)
            await q.answer()
            return

        if name == "hrday":
            if arg not in grouphours.DAYS:
                await q.answer(i18n.t("btn.unknown", lg))
                return
            await _edit(q, panel.hours_day(
                chat_id, arg, _day_label(chat_id, arg, lg), lg,
                _day_note(chat_id, arg, lg)))
            await q.answer()
            return
        if name == "shabc2":
            if arg not in zmanim.CITIES:
                await q.answer(i18n.t("btn.unknown", lg))
                return
            main = db.get(chat_id, "shabbat_city", zmanim.DEFAULT_CITY)
            cur = _shab_cities(chat_id, main)
            if arg == main:
                # העיר שלפיה נועלים אינה יורדת מהלוח
                await q.answer(i18n.t("shab.cities_hint", lg), show_alert=True)
                return
            cur = [k for k in cur if k != arg] if arg in cur else cur + [arg]
            db.set(chat_id, "shabbat_cities", ",".join(cur[:8]),
                   q.from_user.id)
            name = "shabcities"
        if name == "shabcities":
            await _edit(q, panel.cities_pick(
                chat_id,
                _shab_cities(chat_id,
                             db.get(chat_id, "shabbat_city",
                                    zmanim.DEFAULT_CITY)),
                zmanim.cities(lg), lg))
            await q.answer()
            return
        if name == "shabcity":
            await _edit(q, panel.cities_screen(
                chat_id, db.get(chat_id, "shabbat_city", zmanim.DEFAULT_CITY),
                zmanim.cities(lg), lg))
            await q.answer()
            return
        if name == "shabprev":
            cfg = await _shab_panel(chat_id, force=True)
            w = cfg.get("window")
            if w is None:
                await q.answer(i18n.t("shab.no_times", lg), show_alert=True)
                return
            for which in ("notice", "lock", "open"):
                await send(q.from_user.id,
                           await _shab_text(chat_id, which, w, lg, cfg),
                           is_group=False)
            await q.answer(i18n.t("shab.preview", lg))
            return

        if name == "shabfmt":
            # דוגמה חיה מהשבת הקרובה, עם הערים של הקבוצה. רשימת
            # משתנים בלי דוגמה היא תיעוד; עם דוגמה אפשר להעתיק.
            cfg = await _shab_panel(chat_id, force=True)
            w = cfg.get("window")
            sample = (await _shab_text(chat_id, "lock", w, lg, cfg)
                      if w is not None else "")
            await _edit(q, panel.shabbat_format(chat_id, sample, lg))
            await q.answer()
            return

        cfg = await _shab_panel(chat_id)
        await _edit(q, panel.shabbat_screen(chat_id, cfg, lg))
        # הדלקת שבת בקבוצת נושאים בלי הרשאת ניהול נושאים: אומרים
        # **עכשיו**, ולא ביום שישי כשההודעה לא תצא.
        if name == "shabsw" and db.get(chat_id, "shabbat", "0") == "1":
            await _warn_topics_right(chat_id, lg)
        await q.answer(i18n.t("saved", lg) if name != "shab" else "")
        return

    # ── עריכה בלחיצה: ‎ask‎ פותח המתנה, ‎clr‎ מוחק, ‎cancel‎ מבטל ──────
    if name == "gprev":
        if not perms.check(chat_id, q.from_user.id, "welcome.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        raw = (db.get(chat_id, WELCOME_KEY, "") or "").strip()
        if not raw:
            await q.answer(i18n.t("greet.no_text", lg)
                           .replace("<i>", "").replace("</i>", ""),
                           show_alert=True)
            return
        row = db.one("SELECT title FROM chats WHERE chat_id=?", (chat_id,))
        await send_content(q.from_user.id, tpl.render_pick(raw, tpl.context(
            user_id=q.from_user.id, first=q.from_user.first_name or "",
            username=q.from_user.username or "",
            chat_title=(row["title"] if row else "") or "",
            chat_id=chat_id, language=lg,
            rules=db.get(chat_id, RULES_KEY, "") or "")), None, None,
            db.get(chat_id, WELCOME_KEY + "_buttons", "") or "")
        await q.answer(i18n.t("state.sent", lg), show_alert=True)
        return

    if name == "svc":
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if arg not in SERVICE_CATEGORIES:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        key = f"clean_{arg}"
        db.set(chat_id, key, "0" if db.get(chat_id, key, "1") == "1" else "1",
               q.from_user.id)
        await _edit(q, _screen_for(chat_id, "svcs", ""))
        await q.answer(i18n.t("saved", lg))
        return

    if name in ("stmsg", "stdef", "stoff", "stprev"):
        if not perms.check(chat_id, q.from_user.id, "settings.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        f = prompts.FIELDS.get(arg)
        if f is None or arg not in dict(panel.STATE_MSGS):
            await q.answer(i18n.t("btn.unknown", lg))
            return
        if name == "stprev":
            # מה שהקבוצה תראה, אצלך בפרטי. כולל התמונה עצמה.
            raw = (db.get(chat_id, f.key, "") or "").strip()
            media = db.get(chat_id, f.key + "_media", "") or ""
            kind = db.get(chat_id, f.key + "_kind", "") or ""
            if raw == panel.SILENT:
                await q.answer(i18n.t("state.nothing", lg), show_alert=True)
                return
            if not raw and not media:
                raw = i18n.t(dict(panel.STATE_DEFAULTS).get(arg, ""), lg)
            await send_content(q.from_user.id, tpl.render_pick(
                raw, tpl.context(chat_id=chat_id, language=lg)),
                media or None, kind or None, "")
            await q.answer(i18n.t("state.sent", lg), show_alert=True)
            return
        if name in ("stdef", "stoff"):
            # ‎stdef‎ כבר אינו "חזור לברירת מחדל" אלא **כתוב לי נוסח
            # מוצע**: הוא מעתיק את הנוסח המוכן לתוך ההגדרה של
            # הקבוצה, כך שרואים אותו, אפשר לערוך אותו, והוא אינו
            # הודעה שצצה בלי שאיש כתב אותה.
            if name == "stdef":
                db.set(chat_id, f.key,
                       i18n.t(dict(panel.STATE_DEFAULTS).get(arg, ""), lg),
                       q.from_user.id)
            else:
                db.set(chat_id, f.key, panel.SILENT, q.from_user.id)
            db.set(chat_id, f.key + "_media", "", q.from_user.id)
            db.set(chat_id, f.key + "_kind", "", q.from_user.id)
        await _edit(q, panel.state_msg_screen(
            chat_id, arg, db.get(chat_id, f.key, "") or "",
            db.get(chat_id, f.key + "_media", "") or "", lg))
        await q.answer(i18n.t("state.saved", lg) if name != "stmsg" else "")
        return

    if name in ("gwho", "gclean"):
        if not perms.check(chat_id, q.from_user.id, "welcome.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if name == "gwho":
            db.set(chat_id, "welcome_private", "1" if arg == "1" else "0",
                   q.from_user.id)
        else:
            db.set(chat_id, "greet_clean",
                   panel.next_in_cycle(panel.GREET_CLEAN_CYCLE,
                                       db.get(chat_id, "greet_clean", "0")),
                   q.from_user.id)
        await _edit(q, _screen_for(chat_id, "greet", ""))
        await q.answer(i18n.t("saved", lg))
        return

    if name in ("ask", "clr", "cancel"):
        if name == "cancel":
            waiting.clear(q.from_user.id)
            await _edit(q, _screen_for(chat_id, "main", "")
                        or panel.home(await my_groups_live(q.from_user.id), lg,
                   _bot_username,
                   owner=is_owner(q.from_user.id)))
            await q.answer(i18n.t("btn.canceled", lg))
            return
        f = prompts.FIELDS.get(arg)
        if f is None:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        if not perms.check(chat_id, q.from_user.id, f.perm):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if name == "clr":
            db.set(chat_id, f.key, "", q.from_user.id)
            _after_field(chat_id, f, "", q.from_user.id)
            await _edit(q, _screen_for(chat_id, _field_home(arg), ""))
            await q.answer(i18n.t("field.cleared", lg))
            return
        # ההמתנה היא בצ'אט הפרטי של הלוחץ, על הקבוצה שהוא מנהל.
        #
        # ואיסוף פעיל נסגר כאן: מי שלוחץ "ערוך" באמצע בנייה של הדק
        # התכוון לערוך, וההודעה הבאה שלו הייתה נבלעת לתוך ההדק.
        _bulk_pm.pop(q.from_user.id, None)
        waiting.start(q.from_user.id, chat_id, arg)
        sc = panel.waiting_screen(chat_id, arg,
                                  db.get(chat_id, f.key, "") or "", lg)
        if q.message is not None and q.message.chat.id == q.from_user.id:
            await _edit(q, sc)
        else:
            await send(q.from_user.id, sc.text, is_group=False, markup=kb(sc))
        await q.answer()
        return

    # ── יומן האכיפה ───────────────────────────────────────────────────
    if name in ("proofs", "pf", "pfm", "pfu", "pfuser"):
        if not perms.check(chat_id, q.from_user.id, "audit.read"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        when = (lambda t: time.strftime("%d/%m %H:%M", time.localtime(t)))

        if name == "proofs":
            page = max(0, _int(arg, 0))
            items = proof.recent(chat_id, 11, page * 10)
            await _edit(q, panel.proof_list(chat_id, items[:10], when, lg,
                                            page, len(items) > 10))
            await q.answer()
            return

        if name == "pfuser":
            uid = _int(arg, 0)
            items = proof.for_user(chat_id, uid, 10)
            await _edit(q, panel.proof_list(chat_id, items, when, lg))
            await q.answer()
            return

        it = proof.get(chat_id, _int(arg, 0))
        if it is None:
            await q.answer(i18n.t("proof.gone", lg), show_alert=True)
            return

        if name == "pfm":
            # הקובץ עצמו, בפרטי. ‎file_id‎ תקף גם אחרי שההודעה נמחקה
            # מהקבוצה, ולכן אין כאן שום עותק שלנו.
            okay = await send_content(
                q.from_user.id,
                i18n.t("proof.why", lg, why=it.reason or "—"),
                it.media_id, it.media_kind, "")
            await q.answer(i18n.t("proof.send_media" if okay
                                  else "proof.media_failed", lg),
                           show_alert=not okay)
            return

        if name == "pfu":
            if not perms.check(chat_id, q.from_user.id, "user.ban"):
                await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
                return
            okay = await _undo_action(chat_id, it, q.from_user.id)
            await q.answer(i18n.t("proof.undone" if okay
                                  else "proof.undo_failed", lg),
                           show_alert=True)
            await _edit(q, panel.proof_item(
                chat_id, it, when(it.ts),
                proof.count_user(chat_id, it.user_id), lg))
            return

        await _edit(q, panel.proof_item(
            chat_id, it, when(it.ts),
            proof.count_user(chat_id, it.user_id), lg))
        await q.answer()
        return

    # ── תגובות ופקודות ────────────────────────────────────────────────
    if name in ("reps", "rep", "repadd", "repdel", "repprev", "repdone",
                "reppause"):
        if not perms.check(chat_id, q.from_user.id, "filters.write"):
            await q.answer(i18n.t("err.need_admin", lg), show_alert=True)
            return
        if name == "repdone":
            _bulk_pm.pop(q.from_user.id, None)
            name = "reps"
        if name == "reps":
            words, commands = _reps_lists(chat_id)
            await _edit(q, panel.replies_screen(chat_id, words, commands, lg))
            await q.answer()
            return
        kind, _, token = arg.partition("|")
        if kind not in ("f", "c") or not token:
            await q.answer(i18n.t("btn.unknown", lg))
            return
        # המזהה הוא מה שעובר בכפתור. שם עבר שם קודם, והוא חרג
        # מ-64 הבתים של טלגרם ברגע שהיה בקבוצה שם ארוך אחד.
        rid = _int(token, 0)
        trg = (cmds.name_by_id(chat_id, rid) if kind == "c"
               else filters.name_by_id(chat_id, rid))
        store = "cmd" if kind == "c" else "filter"
        if not trg:
            await q.answer(i18n.t("rep.gone", lg), show_alert=True)
            return

        if name == "repdel":
            if kind == "c":
                cmds.delete(chat_id, trg)
                filters.clear_items(chat_id, trg, "cmd")
            else:
                filters.remove(chat_id, trg)
            audit.log(chat_id, "filter.remove", actor_id=q.from_user.id,
                      after=trg, source="button", severity="low")
            words, commands = _reps_lists(chat_id)
            await _edit(q, panel.replies_screen(chat_id, words, commands, lg))
            await q.answer(i18n.t("rep.deleted", lg))
            return

        if name == "repadd":
            waiting.clear(q.from_user.id)
            _bulk_pm[q.from_user.id] = (chat_id, store, trg,
                                        time.time(),
                                        q.message.message_id
                                        if q.message else 0)
            sc = panel.collecting_screen(
                chat_id, _rep_label(kind, trg),
                _rep_count(chat_id, kind, trg), lg)
            await _edit(q, sc)
            await q.answer()
            return

        if name == "repprev":
            # התצוגה המקדימה היא מה שהקבוצה תקבל, בפרטי שלך.
            if kind == "c":
                c = cmds.get(chat_id, trg)
                if c and ((c.content or "").strip() or c.media_id):
                    await send_content(q.from_user.id, c.content or "",
                                       c.media_id, c.media_kind,
                                       c.buttons or "")
            else:
                # ‎row‎ ולא ‎check‎: הדק מושהה צריך להיות ניתן לצפייה,
                # אחרת אין איך להחליט אם להפעיל אותו בחזרה.
                r = filters.row(chat_id, trg)
                if r and ((r["content"] or "").strip() or r["media_id"]):
                    await send_content(q.from_user.id, r["content"] or "",
                                       r["media_id"] or None,
                                       r["media_kind"] or None,
                                       r["buttons"] or "")
            for extra in filters.items(chat_id, trg, store)[:FILTER_ITEMS_MAX]:
                await send_content(q.from_user.id, extra["content"],
                                   extra["media_id"] or None,
                                   extra["media_kind"] or None,
                                   extra["buttons"] or "")
            await q.answer(i18n.t("rep.preview", lg))
            return

        if name == "reppause" and kind == "f":
            now_on = filters.is_enabled(chat_id, trg)
            filters.set_enabled(chat_id, trg, not now_on)
            audit.log(chat_id, "filter.resume" if not now_on
                      else "filter.pause", actor_id=q.from_user.id,
                      after=trg, source="button", severity="low")
            await _edit(q, panel.reply_item(
                chat_id, kind, trg, _rep_count(chat_id, kind, trg), lg,
                on=not now_on, rid=rid))
            await q.answer(i18n.t("rep.resumed" if not now_on
                                  else "rep.paused", lg))
            return

        await _edit(q, panel.reply_item(
            chat_id, kind, trg, _rep_count(chat_id, kind, trg), lg,
            on=filters.is_enabled(chat_id, trg) if kind == "f" else True,
            rid=rid))
        await q.answer()
        return

    sc = _screen_for(chat_id, name, arg)
    if sc is None:
        await q.answer(i18n.t("screen.unknown", lg))
        return
    await _edit(q, sc)
    await q.answer()


async def _edit(q: CallbackQuery, sc: Optional[panel.Screen]) -> None:
    """מצייר מסך. ‎None‎ נענה בהודעה ולא בקריסה.

    כפתור מת הוא התקלה הגרועה ביותר כאן: אין הודעת שגיאה, אין רמז,
    והמשתמש מסיק שהבוט שבור. זה קרה כשמסך לא נמצא והוחזר ‎None‎ —
    ואז ‎None.text‎ זרק חריגה, aiogram בלעה אותה, וטלגרם נשארה עם
    גלגל מסתובב. מי שמחזיר ‎None‎ טועה, אבל הטעות חייבת להישמע."""
    if sc is None:
        log.warning("מסך חסר ללחיצה %r", getattr(q, "data", ""))
        with contextlib.suppress(TelegramAPIError):
            await q.answer(i18n.t("screen.unknown",
                                  lang.for_chat(q.from_user.id)),
                           show_alert=True)
        return
    with contextlib.suppress(TelegramAPIError):
        await q.message.edit_text(sc.text, reply_markup=kb(sc))


# ── תרומה בכוכבים ─────────────────────────────────────────────────────────
# ‎XTR‎ הוא המטבע של טלגרם עצמה: אין ספק סליקה, אין ‎provider_token‎,
# ואין שום פרט תשלום שעובר דרכנו או נשמר אצלנו. מה שמגיע בחזרה הוא
# אישור שהתשלום בוצע — וזה כל מה שצריך כדי לומר תודה.
async def _send_invoice(user_id: int, stars: int, lg: str) -> bool:
    try:
        await bot.send_invoice(
            chat_id=user_id,
            title=i18n.t("star.invoice_title", lg)[:32],
            description=i18n.t("star.invoice_desc", lg, n=stars)[:255],
            payload=f"donate:{stars}",
            currency="XTR",
            provider_token="",
            prices=[LabeledPrice(label=f"{stars} ⭐", amount=stars)])
        return True
    except TelegramAPIError as e:
        log.warning("חשבונית כוכבים ל-%s נכשלה: %s", user_id, e)
        await send(user_id, i18n.t("star.failed", lg), is_group=False)
        return False


@dp.pre_checkout_query()
async def on_pre_checkout(q: PreCheckoutQuery):
    """טלגרם שואלת לפני החיוב. חייבים לענות תוך עשר שניות, אחרת
    התשלום נכשל אצל המשלם בלי הסבר."""
    with contextlib.suppress(TelegramAPIError):
        await q.answer(ok=True)


@dp.message(F.successful_payment)
async def on_paid(msg: Message):
    """התשלום עבר. תודה, ושורה ביומן — תרומה היא אירוע שראוי לתעד."""
    pay = msg.successful_payment
    stars = getattr(pay, "total_amount", 0) or 0
    lg = lang_of(msg)
    audit.log(msg.chat.id, "donation", actor_id=msg.from_user.id
              if msg.from_user else None, actor_kind="user",
              after=f"{stars} XTR", source="payment", severity="info")
    log.info("תרומה: %s כוכבים מ-%s", stars,
             msg.from_user.id if msg.from_user else "?")
    await send(msg.chat.id, i18n.t("star.thanks", lg, n=stars),
               is_group=False)


# ── תפריט הפקודות של טלגרם ─────────────────────────────────────────────────
async def publish_commands() -> None:
    """רושם את הפקודות בתפריט ✏️, לכל שפה ולפי היקף.

    טלגרם בוחרת לכל משתמש את הרשימה לפי שפת הממשק שלו, ונופלת לברירת
    המחדל כשאין התאמה. לכן ברירת המחדל נרשמת **בלי** ‎language_code‎,
    ואחריה כל שפה שיש לה מילון.

    **ההיקף הוא החלק החדש.** עד כה נרשמו כל 132 הפקודות לכולם, כלומר
    כל חבר בקבוצה ראה בהשלמה האוטומטית את ‎/ban‎, את ‎/lockdown‎ ואת
    ‎/broadcast‎ — רשימה שרובה תיענה לו ב"אין לך הרשאה", וגם מפרט מלא
    של מה שאפשר לעשות בקבוצה. עכשיו:

        בקבוצות          13 פקודות של חברים
        למנהלי הקבוצה    הכול
        ברירת מחדל       13 — גם מי שפותח שיחה פרטית עם הבוט מהרחוב

    מי שמנהל קבוצה מקבל בפרטי את הרשימה המדויקת שלו ב-‎/start‎, לפי
    ההיקף של אותה שיחה.
    """
    member = set(panel.member_commands())
    for code in [None] + [c for c in i18n.STRINGS if c != i18n.DEFAULT]:
        full = [BotCommand(command=n, description=d[:256])
                for n, d in panel.command_list(code or i18n.DEFAULT)]
        small = [c for c in full if c.command in member]
        for scope, items in ((None, small),
                             (BotCommandScopeAllGroupChats(), small),
                             (BotCommandScopeAllChatAdministrators(), full)):
            try:
                await bot.set_my_commands(items, scope=scope,
                                          language_code=code)
            except TelegramAPIError as e:
                log.warning("רישום פקודות (%s/%s) נכשל: %s",
                            code or "ברירת מחדל",
                            type(scope).__name__ if scope else "default", e)


# מה פורסם לאחרונה לכל אדם, כדי לא לפנות לטלגרם על כלום.
_menu_sent: dict[int, str] = {}


async def publish_personal_commands(user_id: int, lg: str) -> None:
    """הרשימה המדויקת של אדם אחד, בשיחה הפרטית שלו.

    בעל קבוצה שמנהל אותה מכאן צריך לראות בתפריט את מה שהוא יכול,
    ולא את רשימת החברים שנרשמה כברירת מחדל.

    **זה היה נקרא רק מ-‎/start‎**, וטלגרם שומרת רשימה לכל צ'אט
    לנצח — ורשימה כזאת גוברת על כל ברירת מחדל. כלומר מי שהריץ
    ‎/start‎ פעם אחת נשאר עם התפריט של אותו יום: פקודות שכבר אינן
    קיימות המשיכו להופיע, וזה "מדי פעם הוא חוזר לפקודות הישנות".
    עכשיו זה נקרא גם בכל פתיחה של הפאנל, ופונה לטלגרם רק כשהרשימה
    באמת השתנתה."""
    allowed = set(panel.member_commands())
    for chat_id, _t in my_groups(user_id):
        allowed |= _allowed_cmds(chat_id, user_id)
    items = [BotCommand(command=n, description=d[:256])
             for n, d in panel.command_list(lg) if n in allowed]
    mark = f"{lg}|" + ",".join(c.command for c in items)
    if _menu_sent.get(user_id) == mark:
        return
    _menu_sent[user_id] = mark
    # ‎Exception‎ ולא ‎TelegramAPIError‎ בלבד: פרסום תפריט הוא נוחות,
    # ו-‎/start‎ שנכשל בגללו הוא משתמש חדש שלא קיבל שום תשובה.
    try:
        await bot.set_my_commands(
            items, scope=BotCommandScopeChat(chat_id=user_id))
    except Exception as e:                                   # noqa: BLE001
        log.info("פרסום תפריט אישי ל-%s נכשל: %s", user_id, e)


# ── רקע ────────────────────────────────────────────────────────────────────
async def expire_loop():
    """משחרר ענישות שפג תוקפן. טלגרם משחררת לבד לפי until_date, אבל
    המסד צריך לדעת — אחרת /warns ומסכי הפאנל מציגים מצב שאינו קיים."""
    while True:
        await asyncio.sleep(60)
        try:
            for s in mod.expired():
                mod.lift(s["chat_id"], s["user_id"], s["kind"], None)
        except Exception as e:
            log.warning("שחרור ענישות נכשל: %s", e)
        try:
            # אתגר שפג אינו "עוד מעט": הנכנס מושתק כל עוד הוא פתוח,
            # ולכן ההכרעה חייבת לקרות גם אם אף אחד לא לחץ דבר.
            for ch in pending.expired():
                audit.log(ch.chat_id, "captcha.timeout", target_id=ch.user_id,
                          actor_kind="bot", source="policy", severity="low")
                await _captcha_done(ch, False)
        except Exception as e:
            log.warning("סגירת אתגרים שפגו נכשלה: %s", e)


async def upkeep_loop():
    """תחזוקה יומית. כרגע: מחיקת דיווחים סגורים וישנים.

    ‎Reports.prune‎ נכתב, תועד — ולא נקרא מאף מקום. פונקציית תחזוקה
    שאין לה קורא אינה "מוכנה להמשך", היא קוד מת שנראה כמו מנגנון:
    הטבלה הייתה גדלה לנצח ואף אחד לא היה יודע.

    ריצה ראשונה אחרי חמש דקות ולא מיד: העלייה של הבוט היא הרגע העמוס
    ביותר שלו, וסריקת טבלה אינה דחופה אפילו ביום אחד.
    """
    await asyncio.sleep(300)
    while True:
        try:
            n = rpt.prune()
            if n:
                log.info("תחזוקה: נמחקו %d דיווחים סגורים מעל %d יום",
                         n, rpt.KEEP_CLOSED_DAYS)
        except Exception as e:
            log.warning("ניקוי דיווחים נכשל: %s", e)
        try:
            # ראיה בת חצי שנה אינה ראיה, היא מאגר.
            n = proof.prune()
            if n:
                log.info("תחזוקה: נמחקו %d מקרים מיומן האכיפה", n)
        except Exception as e:
            log.warning("ניקוי יומן האכיפה נכשל: %s", e)
        await asyncio.sleep(86400)


async def schedule_loop():
    """שולח מה שהגיע זמנו. סריקה כל 30 שניות.

    שגיאה בתזמון אחד אינה עוצרת את השאר — קבוצה אחת שהבוט הוסר ממנה
    לא אמורה למנוע מתשע האחרות לקבל את ההודעה שלהן."""
    while True:
        await asyncio.sleep(30)
        try:
            rows = sched.due()
        except Exception as e:
            log.warning("שליפת תזמונים נכשלה: %s", e)
            continue
        for row in rows:
            try:
                await send_content(row["chat_id"],
                                   tpl.render_pick(row["content"], tpl.context(
                                       chat_id=row["chat_id"])),
                                   None, None, row["buttons"] or "")
                audit.log(row["chat_id"], "schedule.run", actor_kind="bot",
                          source="automation", after=row["spec"],
                          severity="info")
            except Exception as e:
                log.warning("תזמון %s נכשל: %s", row["id"], e)
            finally:
                # מקדמים גם כשהשליחה נכשלה, אחרת התזמון יירה שוב
                # בכל סריקה עד אין־סוף
                with contextlib.suppress(Exception):
                    sched.mark_ran(row)


async def main() -> int:
    global bot, _me_id, _bot_username, _can_read_all
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not TOKEN:
        log.error("חסר GROUPOS_TOKEN. ערוך את /opt/groupos/.env")
        return EX_CONFIG
    if not re.match(r"^\d{6,}:[A-Za-z0-9_-]{30,}$", TOKEN):
        shown = TOKEN[:12] + "…" if len(TOKEN) > 12 else TOKEN
        log.error("הטוקן ב-GROUPOS_TOKEN אינו בצורה של טוקן טלגרם.")
        log.error("  מה שנמצא: %r (%d תווים)", shown, len(TOKEN))
        log.error("  הצורה הנכונה: 123456789:AA...")
        log.error("  לתיקון:  bash /opt/groupos/install.sh --token <הטוקן>")
        return EX_CONFIG

    kw = {}
    if API_BASE:
        from aiogram.client.session.aiohttp import AiohttpSession
        from aiogram.client.telegram import TelegramAPIServer
        kw["session"] = AiohttpSession(api=TelegramAPIServer.from_base(API_BASE))
        log.info("שרת Bot API מקומי: %s", API_BASE)
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML), **kw)
    me = await bot.get_me()
    _me_id = me.id
    _bot_username = me.username or ""
    _can_read_all = bool(getattr(me, "can_read_all_group_messages", False))
    log.info("מצב פרטיות: %s",
             "כבוי — הבוט רואה את כל ההודעות" if _can_read_all
             else "דלוק — בקבוצה הבוט רואה הכול רק כמנהל")
    log.info("GroupOS עלה כ-@%s · סכימה v%s", me.username, db.version)
    for p in ai.stats():
        log.info("AI %s: %d מפתחות · תקציב %s", p["provider"], p["keys"],
                 p["budget"] or "לא ידוע")
    if not ai.pools:
        log.info("AI: לא הוגדרו מפתחות (GROUPOS_GEMINI_KEYS / GROUPOS_GROQ_KEYS)")
    # ניקוי חד-פעמי: שורת שפה גלובלית שנכתבה בגרסה ישנה. היא גרמה
    # לכל צ'אט חדש לרשת אותה, כלומר לבוט לדבר עברית עם מי שמעולם
    # לא ביקש. הקוד כבר אינו כותב אותה, והשורה הזאת מנקה את מה
    # שנכתב בעבר.
    with contextlib.suppress(Exception):
        if db.change("DELETE FROM settings WHERE chat_id=0 AND key='lang'",
                     ()):
            log.info("נוקתה הגדרת שפה גלובלית ישנה")
    # ── שחזור: קבוצות שהורדו בטעות ────────────────────────────────
    #
    # ‎TelegramBadRequest‎ חולפת הורידה קבוצות מהרשימה, ומשם הן נפלו
    # גם מלולאת התזמון — הפסיקו להיסגר ולהיפתח, ולא התאוששו לבד כי
    # קבוצה שנסגרת בלילה אין בה מי שיכתוב ויחזיר אותה.
    #
    # קבוצה שיש לה לוח שעות או נעילת שבת היא קבוצה שמישהו הגדיר
    # בכוונה. אם הבוט באמת כבר לא שם, הבדיקה הבאה תוריד אותה שוב —
    # הפעם רק אחרי כמה כישלונות ברצף.
    with contextlib.suppress(Exception):
        back = db.change(
            """UPDATE chats SET active=1 WHERE active=0 AND chat_id<0
               AND chat_id IN (SELECT chat_id FROM settings
                               WHERE key IN ('hours','shabbat')
                                 AND value NOT IN ('', '0'))""", ())
        if back:
            log.info("הוחזרו %d קבוצות עם לוח שעות או שבת", back)
    await publish_commands()
    for loop_fn in (expire_loop, schedule_loop, upkeep_loop, autolock_loop):
        _bg.add(asyncio.create_task(_keep_running(loop_fn)))
    # לפני המשיכה: ביטול webhook ישן והשלכת מה שהצטבר.
    #
    # זה מה שמציל החלפת טוקן. בוט שהוגדר פעם ל-webhook, או שרת שרץ
    # במקביל, מחזירים ‎Conflict: terminated by other getUpdates‎ —
    # והבוט פשוט שותק בלי שום שגיאה מובנת. בנוסף, עדכונים שהצטברו
    # בזמן שהשירות היה כבוי אינם היסטוריה שצריך להשלים: הודעה
    # מאתמול שנאכפת היום נראית כמו באג.
    with contextlib.suppress(TelegramAPIError):
        await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for t in list(_bg):
            t.cancel()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
