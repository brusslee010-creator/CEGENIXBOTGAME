#!/usr/bin/env python3
# VEGEX v6 — Telegram vegetable exchange game.
#
# Zero third-party dependencies: only the Python standard library talking to the
# Telegram Bot API over HTTPS (long polling). Works on Python 3.9+.
#
# Features: market with live prices + news events, buy/sell 1/5/10/25/All with
# price-change protection, inventory, daily reward, net-worth leaderboard with
# player levels, price charts, 3 languages (hy/ru/en), coloured buttons,
# Telegram Stars top-ups (duplicate-safe), admin tools, 30-day rounds.

import os
import sys
import json
import time
import math
import html
import random
import sqlite3
import socket
import logging
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_BASE = os.getenv("TELEGRAM_API_BASE", "https://api.telegram.org").rstrip("/")
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().lstrip("-").isdigit()
}
_VOLUME = os.getenv("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
DB_PATH = os.getenv("DB_PATH") or (
    os.path.join(_VOLUME, "vegex.sqlite3") if _VOLUME else "vegex.sqlite3")
BUTTON_COLORS = os.getenv("BUTTON_COLORS", "1") != "0"

ROUND_DAYS = int(os.getenv("ROUND_DAYS", "30"))
PRICE_INTERVAL = int(os.getenv("PRICE_INTERVAL_SECONDS", "300"))
START_BALANCE = 0
DAILY_REWARD = max(1, int(os.getenv("DAILY_REWARD", "200")))  # one claim per 24h
TOPUP_PACKAGES = {10: 1000, 25: 2700, 50: 6000, 100: 13000}   # Stars -> VGC
CURRENCY = "VGC"
HISTORY_KEEP = 60
SPARK_POINTS = 12
EVENT_CHANCE = 0.22

logging.basicConfig(format="%(asctime)s | %(levelname)s | %(message)s", level=logging.INFO)
log = logging.getLogger("VEGEX")

PRODUCTS = {
    "carrot": ("🥕", {"hy": "Գազար", "ru": "Морковь", "en": "Carrot"}, 120),
    "potato": ("🥔", {"hy": "Կարտոֆիլ", "ru": "Картофель", "en": "Potato"}, 85),
    "tomato": ("🍅", {"hy": "Լոլիկ", "ru": "Помидор", "en": "Tomato"}, 160),
    "cucumber": ("🥒", {"hy": "Վարունգ", "ru": "Огурец", "en": "Cucumber"}, 95),
    "onion": ("🧅", {"hy": "Սոխ", "ru": "Лук", "en": "Onion"}, 70),
    "cabbage": ("🥬", {"hy": "Կաղամբ", "ru": "Капуста", "en": "Cabbage"}, 110),
    "pepper": ("🫑", {"hy": "Պղպեղ", "ru": "Перец", "en": "Pepper"}, 145),
    "eggplant": ("🍆", {"hy": "Սմբուկ", "ru": "Баклажан", "en": "Eggplant"}, 130),
    "broccoli": ("🥦", {"hy": "Բրոկկոլի", "ru": "Брокколи", "en": "Broccoli"}, 180),
    "garlic": ("🧄", {"hy": "Սխտոր", "ru": "Чеснок", "en": "Garlic"}, 200),
}

# (minimum net worth, emoji, names)
LEVELS = [
    (0, "🌱", {"hy": "Սաղմ", "ru": "Росток", "en": "Sprout"}),
    (1000, "🥕", {"hy": "Ֆերմեր", "ru": "Фермер", "en": "Farmer"}),
    (5000, "🚜", {"hy": "Առևտրական", "ru": "Торговец", "en": "Trader"}),
    (20000, "💼", {"hy": "Գործարար", "ru": "Бизнесмен", "en": "Merchant"}),
    (100000, "👑", {"hy": "Բորսայի արքա", "ru": "Король биржи", "en": "Exchange King"}),
]

# --------------------------------------------------------------------------- #
# Texts
# --------------------------------------------------------------------------- #
TEXT = {
"hy": {
    "welcome": "Բարի գալուստ <b>VEGEX</b> 🌱\nՎիրտուալ բանջարեղենի բորսա. առևտուր արա, մեծացրու կապիտալդ և դարձիր առաջինը։",
    "home": "🌱 <b>VEGEX v6</b>\n\n🏅 Կոչում՝ <b>{level}</b>\n💰 Բալանս՝ <b>{balance} {currency}</b>\n📦 Ընդհանուր կապիտալ՝ <b>{worth} {currency}</b>\n🏆 Քո տեղը՝ <b>#{rank}</b> / {total}\n⏳ Մրցույթի ավարտին՝ <b>{remaining}</b>\n\nԸնտրիր բաժինը 👇",
    "market": "🥕 <b>ՇՈՒԿԱ</b>\nԳները թարմացվում են յուրաքանչյուր 5 րոպեն մեկ։ Ընտրիր ապրանք 👇\n",
    "news_boom": "📰 <b>Նորություն.</b> 🔥 {emoji} {name}-ի վրա հսկայական պահանջարկ է՝ +{pct}%",
    "news_crash": "📰 <b>Նորություն.</b> 🚛 {emoji} {name}-ի գերառաջարկ՝ −{pct}%",
    "balance": "💰 <b>Քո հաշիվը</b>\n\n🏅 Կոչում՝ <b>{level}</b>\nԲալանս՝ <b>{balance} {currency}</b>\nՊահեստի արժեք՝ <b>{stock} {currency}</b>\nԸնդհանուր կապիտալ՝ <b>{worth} {currency}</b>\n🏆 Տեղ՝ <b>#{rank}</b> / {total}\n\nՕգտանուն՝ {username}\nID՝ <code>{uid}</code>",
    "leader": "🏆 <b>ԱՌԱՋԱՏԱՐՆԵՐ</b>\n<i>Դասակարգումը՝ ըստ ընդհանուր կապիտալի (բալանս + պահեստ)</i>\n",
    "you": "Դու",
    "daily_ok": "🎁 Ստացար <b>{reward} {currency}</b>։ Վերադարձիր 24 ժամ հետո։",
    "daily_wait": "🎁 Այսօրվա նվերն արդեն ստացել ես։ Հաջորդը հասանելի կլինի <b>{time}</b>-ից։ Մեկ նվեր՝ յուրաքանչյուր 24 ժամը մեկ։",
    "choose_lang": "🌐 Ընտրիր լեզուն։",
    "lang_saved": "✅ Լեզուն փոխվեց։",
    "not_enough": "❌ Բալանսը բավարար չէ։ Լիցքավորիր կամ ստացիր ամենօրյա նվերը։",
    "bought": "Գնվեց՝ {qty} հատ։ Ընդհանուր՝ {total} {currency}։",
    "sold": "Վաճառվեց՝ {qty} հատ։ Ստացար՝ {total} {currency}։",
    "no_stock": "❌ Այսքան ապրանք չունես վաճառելու համար։",
    "confirm": "Հաստատե՞լ՝ <b>{action}</b> {qty} հատ {emoji} {name}՝ <b>{total} {currency}</b>։",
    "price_changed": "⚠️ Գինը փոխվեց, նոր գումարը՝ ",
    "yes": "Հաստատել",
    "cancel": "Չեղարկել",
    "history": "📜 <b>Վերջին գործարքները</b>\n",
    "no_history": "Դեռ գործարքներ չկան։",
    "chart": "📊 <b>ԳՆԵՐԻ ԳՐԱՖԻԿ</b>\n<i>Վերջին փոփոխությունները ձախից աջ</i>\n",
    "round": "⏳ Մրցույթի ավարտին մնացել է՝ <b>{remaining}</b>",
    "round_over": "🏁 <b>Մրցույթն ավարտված է</b>\n{winner_line}\nNFT մրցանակը տրամադրվում է ադմինի կողմից։",
    "winner_line": "🏆 Հաղթող՝ {winner}\n🆔 <code>{uid}</code>\n💰 Վերջնական կապիտալ՝ {worth} {currency}",
    "no_winner": "Մասնակիցներ չկան։",
    "admin_only": "Այս բաժինը միայն ադմինի համար է։",
    "admin": "🛠 <b>ԱԴՄԻՆԻ ՎԱՀԱՆԱԿ</b>\nՕգտատերեր՝ {users}\nԳործարքներ՝ {trades}\nՇրջանի կարգավիճակ՝ {status}\nԸնդհանուր VGC՝ {credits}\nՎճարումներ՝ {payments} ({stars} ⭐)\nԲազա՝ <code>{dbpath}</code>\n\n/grant &lt;user_id&gt; &lt;գումար&gt;\n/broadcast &lt;տեքստ&gt;",
    "unknown": "Օգտվիր կոճակներից 👇",
    "inventory": "📦 <b>Քո պահեստը</b>\n",
    "empty": "Պահեստը դատարկ է։ Գնիր ինչ-որ բան շուկայից 🥕",
    "buy": "Գնել",
    "sell": "Վաճառել",
    "sell_all": "Ամբողջը",
    "product": "{emoji} <b>{name}</b>\n\nԳին՝ <b>{price} {currency}</b> {trend}\nՔո պահեստում՝ <b>{stock}</b>\nԲալանս՝ <b>{balance} {currency}</b>",
    "topup_title": "💎 <b>VEGEX BALANCE CENTER</b>\n\nԸնտրիր լիցքավորման փաթեթը։ Վճարումը կատարվում է Telegram Stars-ով։\n⭐ Stars-ը փոխարկվում է խաղային VGC բալանսի։",
    "invoice_title": "VEGEX · {credits} VGC",
    "invoice_desc": "Լիցքավորում՝ {credits} VGC խաղային բալանս։",
    "topup_ok": "🎉 <b>Լիցքավորումը հաջողվեց։</b>\n+{credits} {currency}\n⭐ Վճարված՝ {stars} Stars",
    "topup_dup": "Այս վճարումն արդեն հաշվառված է։",
    "topup_bad": "Վճարումը ստացվել է, բայց տվյալները չհաստատվեցին։ Գրիր ադմինին՝ /paysupport",
    "pay_refused": "Վճարման տվյալները սխալ են կամ մրցույթն ավարտված է։",
    "paysupport": "💬 Վճարումների հետ կապված հարցերով գրիր ադմինին՝ {admins}\nՆշիր քո ID-ն՝ <code>{uid}</code>",
    "error": "⚠️ Ինչ-որ բան սխալ գնաց։ Փորձիր կրկին կամ սեղմիր /start։",
    "help": "📖 <b>VEGEX հրամաններ</b>\n\n/start — գլխավոր մենյու\n/balance — բալանս\n/donate — լիցքավորել բալանսը\n/paysupport — վճարումների օգնություն\n/help — օգնություն\n\n🛡 Ադմին՝ /admin",
    "market_btn": "🥕 Շուկա",
    "balance_btn": "💰 Իմ բալանսը",
    "chart_btn": "📊 Գների գրաֆիկ",
    "leaders_btn": "🏆 Առաջատարներ",
    "daily_btn": "🎁 Ամենօրյա նվեր",
    "inventory_btn": "📦 Իմ պահեստը",
    "history_btn": "📜 Պատմություն",
    "language_btn": "🌐 Լեզու",
    "round_btn": "⏳ Մրցույթի ժամ",
    "admin_btn": "🛠 Ադմին",
    "topup_btn": "💎 Լիցքավորել բալանսը",
    "home_btn": "🏠 Գլխավոր մենյու",
    "back": "⬅️ Հետ",
    "days": "օր", "hours": "ժ", "minutes": "ր",
},
"ru": {
    "welcome": "Добро пожаловать в <b>VEGEX</b> 🌱\nВиртуальная овощная биржа: торгуй, наращивай капитал и стань первым.",
    "home": "🌱 <b>VEGEX v6</b>\n\n🏅 Ранг: <b>{level}</b>\n💰 Баланс: <b>{balance} {currency}</b>\n📦 Общий капитал: <b>{worth} {currency}</b>\n🏆 Твоё место: <b>#{rank}</b> / {total}\n⏳ До конца соревнования: <b>{remaining}</b>\n\nВыбери раздел 👇",
    "market": "🥕 <b>РЫНОК</b>\nЦены обновляются каждые 5 минут. Выбери товар 👇\n",
    "news_boom": "📰 <b>Новости.</b> 🔥 Огромный спрос на {emoji} {name}: +{pct}%",
    "news_crash": "📰 <b>Новости.</b> 🚛 Перепроизводство: {emoji} {name} −{pct}%",
    "balance": "💰 <b>Твой счёт</b>\n\n🏅 Ранг: <b>{level}</b>\nБаланс: <b>{balance} {currency}</b>\nСтоимость склада: <b>{stock} {currency}</b>\nОбщий капитал: <b>{worth} {currency}</b>\n🏆 Место: <b>#{rank}</b> / {total}\n\nИмя: {username}\nID: <code>{uid}</code>",
    "leader": "🏆 <b>ЛИДЕРЫ</b>\n<i>Рейтинг по общему капиталу (баланс + склад)</i>\n",
    "you": "Ты",
    "daily_ok": "🎁 Ты получил <b>{reward} {currency}</b>. Возвращайся через 24 часа.",
    "daily_wait": "🎁 Сегодняшний бонус уже получен. Следующий будет доступен через <b>{time}</b>. Один бонус каждые 24 часа.",
    "choose_lang": "🌐 Выбери язык.",
    "lang_saved": "✅ Язык изменён.",
    "not_enough": "❌ Недостаточно средств. Пополни баланс или забери ежедневный бонус.",
    "bought": "Куплено: {qty} шт. Итого: {total} {currency}.",
    "sold": "Продано: {qty} шт. Получено: {total} {currency}.",
    "no_stock": "❌ Недостаточно товара для продажи.",
    "confirm": "Подтвердить: <b>{action}</b> {qty} шт. {emoji} {name} за <b>{total} {currency}</b>?",
    "price_changed": "⚠️ Цена изменилась, новая сумма: ",
    "yes": "Подтвердить",
    "cancel": "Отмена",
    "history": "📜 <b>Последние сделки</b>\n",
    "no_history": "Сделок пока нет.",
    "chart": "📊 <b>ГРАФИК ЦЕН</b>\n<i>Последние изменения слева направо</i>\n",
    "round": "⏳ До конца соревнования: <b>{remaining}</b>",
    "round_over": "🏁 <b>Соревнование завершено</b>\n{winner_line}\nNFT выдаётся администратором.",
    "winner_line": "🏆 Победитель: {winner}\n🆔 <code>{uid}</code>\n💰 Итоговый капитал: {worth} {currency}",
    "no_winner": "Участников нет.",
    "admin_only": "Этот раздел доступен только администратору.",
    "admin": "🛠 <b>ПАНЕЛЬ АДМИНИСТРАТОРА</b>\nПользователи: {users}\nСделки: {trades}\nСтатус раунда: {status}\nВсего VGC: {credits}\nПлатежи: {payments} ({stars} ⭐)\nБаза: <code>{dbpath}</code>\n\n/grant &lt;user_id&gt; &lt;сумма&gt;\n/broadcast &lt;текст&gt;",
    "unknown": "Используй кнопки 👇",
    "inventory": "📦 <b>Твой склад</b>\n",
    "empty": "Склад пуст. Купи что-нибудь на рынке 🥕",
    "buy": "Купить",
    "sell": "Продать",
    "sell_all": "Всё",
    "product": "{emoji} <b>{name}</b>\n\nЦена: <b>{price} {currency}</b> {trend}\nНа складе: <b>{stock}</b>\nБаланс: <b>{balance} {currency}</b>",
    "topup_title": "💎 <b>VEGEX BALANCE CENTER</b>\n\nВыбери пакет пополнения. Оплата через Telegram Stars.\n⭐ Stars конвертируются в игровой баланс VGC.",
    "invoice_title": "VEGEX · {credits} VGC",
    "invoice_desc": "Пополнение: {credits} VGC игрового баланса.",
    "topup_ok": "🎉 <b>Баланс пополнен.</b>\n+{credits} {currency}\n⭐ Оплачено: {stars} Stars",
    "topup_dup": "Этот платёж уже учтён.",
    "topup_bad": "Платёж получен, но данные не подтвердились. Напиши админу: /paysupport",
    "pay_refused": "Данные платежа неверны или соревнование завершено.",
    "paysupport": "💬 По вопросам оплаты пиши админу: {admins}\nУкажи свой ID: <code>{uid}</code>",
    "error": "⚠️ Что-то пошло не так. Попробуй ещё раз или нажми /start.",
    "help": "📖 <b>Команды VEGEX</b>\n\n/start — главное меню\n/balance — баланс\n/donate — пополнить баланс\n/paysupport — помощь по оплате\n/help — помощь",
    "market_btn": "🥕 Рынок",
    "balance_btn": "💰 Мой баланс",
    "chart_btn": "📊 График цен",
    "leaders_btn": "🏆 Лидеры",
    "daily_btn": "🎁 Ежедневный бонус",
    "inventory_btn": "📦 Мой склад",
    "history_btn": "📜 История",
    "language_btn": "🌐 Язык",
    "round_btn": "⏳ Таймер",
    "admin_btn": "🛠 Админ",
    "topup_btn": "💎 Пополнить баланс",
    "home_btn": "🏠 Главное меню",
    "back": "⬅️ Назад",
    "days": "д", "hours": "ч", "minutes": "м",
},
"en": {
    "welcome": "Welcome to <b>VEGEX</b> 🌱\nThe virtual vegetable exchange: trade, grow your capital and become number one.",
    "home": "🌱 <b>VEGEX v6</b>\n\n🏅 Rank: <b>{level}</b>\n💰 Balance: <b>{balance} {currency}</b>\n📦 Net worth: <b>{worth} {currency}</b>\n🏆 Your place: <b>#{rank}</b> / {total}\n⏳ Round ends in: <b>{remaining}</b>\n\nChoose a section 👇",
    "market": "🥕 <b>MARKET</b>\nPrices update every 5 minutes. Pick a product 👇\n",
    "news_boom": "📰 <b>News.</b> 🔥 Huge demand for {emoji} {name}: +{pct}%",
    "news_crash": "📰 <b>News.</b> 🚛 Oversupply of {emoji} {name}: −{pct}%",
    "balance": "💰 <b>Your account</b>\n\n🏅 Rank: <b>{level}</b>\nBalance: <b>{balance} {currency}</b>\nInventory value: <b>{stock} {currency}</b>\nNet worth: <b>{worth} {currency}</b>\n🏆 Place: <b>#{rank}</b> / {total}\n\nUsername: {username}\nID: <code>{uid}</code>",
    "leader": "🏆 <b>LEADERBOARD</b>\n<i>Ranked by net worth (balance + inventory)</i>\n",
    "you": "You",
    "daily_ok": "🎁 You received <b>{reward} {currency}</b>. Come back in 24 hours.",
    "daily_wait": "🎁 Today’s reward has already been claimed. The next one is available in <b>{time}</b>. One reward every 24 hours.",
    "choose_lang": "🌐 Choose your language.",
    "lang_saved": "✅ Language updated.",
    "not_enough": "❌ Insufficient balance. Top up or claim your daily reward.",
    "bought": "Bought {qty} units. Total: {total} {currency}.",
    "sold": "Sold {qty} units. Received: {total} {currency}.",
    "no_stock": "❌ You do not have enough items to sell.",
    "confirm": "Confirm <b>{action}</b> {qty} × {emoji} {name} for <b>{total} {currency}</b>?",
    "price_changed": "⚠️ The price changed, new total: ",
    "yes": "Confirm",
    "cancel": "Cancel",
    "history": "📜 <b>Recent trades</b>\n",
    "no_history": "No trades yet.",
    "chart": "📊 <b>PRICE CHART</b>\n<i>Latest moves, left to right</i>\n",
    "round": "⏳ Time until the round ends: <b>{remaining}</b>",
    "round_over": "🏁 <b>Round finished</b>\n{winner_line}\nThe admin will deliver the NFT prize.",
    "winner_line": "🏆 Winner: {winner}\n🆔 <code>{uid}</code>\n💰 Final net worth: {worth} {currency}",
    "no_winner": "No participants.",
    "admin_only": "Admin only.",
    "admin": "🛠 <b>ADMIN PANEL</b>\nUsers: {users}\nTrades: {trades}\nRound status: {status}\nTotal VGC: {credits}\nPayments: {payments} ({stars} ⭐)\nDatabase: <code>{dbpath}</code>\n\n/grant &lt;user_id&gt; &lt;amount&gt;\n/broadcast &lt;text&gt;",
    "unknown": "Use the buttons 👇",
    "inventory": "📦 <b>Your inventory</b>\n",
    "empty": "Your inventory is empty. Buy something at the market 🥕",
    "buy": "Buy",
    "sell": "Sell",
    "sell_all": "All",
    "product": "{emoji} <b>{name}</b>\n\nPrice: <b>{price} {currency}</b> {trend}\nIn your inventory: <b>{stock}</b>\nBalance: <b>{balance} {currency}</b>",
    "topup_title": "💎 <b>VEGEX BALANCE CENTER</b>\n\nChoose a top-up package. Payment is made with Telegram Stars.\n⭐ Stars are converted into in-game VGC balance.",
    "invoice_title": "VEGEX · {credits} VGC",
    "invoice_desc": "Top-up: {credits} VGC of in-game balance.",
    "topup_ok": "🎉 <b>Top-up successful.</b>\n+{credits} {currency}\n⭐ Paid: {stars} Stars",
    "topup_dup": "This payment has already been credited.",
    "topup_bad": "Payment received but its data could not be verified. Contact the admin: /paysupport",
    "pay_refused": "Invalid payment data, or the round is over.",
    "paysupport": "💬 For payment questions contact the admin: {admins}\nMention your ID: <code>{uid}</code>",
    "error": "⚠️ Something went wrong. Try again or press /start.",
    "help": "📖 <b>VEGEX commands</b>\n\n/start — main menu\n/balance — balance\n/donate — top up balance\n/paysupport — payment help\n/help — help",
    "market_btn": "🥕 Market",
    "balance_btn": "💰 My balance",
    "chart_btn": "📊 Price chart",
    "leaders_btn": "🏆 Leaders",
    "daily_btn": "🎁 Daily reward",
    "inventory_btn": "📦 Inventory",
    "history_btn": "📜 History",
    "language_btn": "🌐 Language",
    "round_btn": "⏳ Round timer",
    "admin_btn": "🛠 Admin",
    "topup_btn": "💎 Top up balance",
    "home_btn": "🏠 Main menu",
    "back": "⬅️ Back",
    "days": "d", "hours": "h", "minutes": "m",
},
}

# --------------------------------------------------------------------------- #
# Telegram Bot API (stdlib only)
# --------------------------------------------------------------------------- #
class ApiError(Exception):
    def __init__(self, code, desc, retry_after=0):
        super().__init__(f"{code}: {desc}")
        self.code, self.desc, self.retry_after = code, desc or "", retry_after


def api(method, _timeout=20, _retries=3, **params):
    """Call a Bot API method. None values are dropped. Raises ApiError."""
    body = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
    url = f"{API_BASE}/bot{TOKEN}/{method}"
    for attempt in range(_retries):
        try:
            req = urllib.request.Request(url, data=body,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=_timeout) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            try:
                data = json.loads(exc.read())
            except Exception:
                data = {"ok": False, "error_code": exc.code, "description": "HTTP error"}
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError):
            if attempt == _retries - 1:
                raise ApiError(0, f"network error calling {method}")
            time.sleep(1 + attempt * 2)
            continue
        if data.get("ok"):
            return data.get("result")
        code = data.get("error_code", 0)
        retry_after = (data.get("parameters") or {}).get("retry_after", 0)
        if code == 429 and attempt < _retries - 1:
            time.sleep(retry_after + 1)
            continue
        raise ApiError(code, data.get("description", ""), retry_after)


# --------------------------------------------------------------------------- #
# Time + database
# --------------------------------------------------------------------------- #
def now():
    return datetime.now(timezone.utc)


def stamp(dt):
    return dt.isoformat()


def parse_dt(value):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def tx():
    """BEGIN IMMEDIATE ... COMMIT; ROLLBACK on any error. No network calls inside!"""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        else:
            c.execute("COMMIT")


def init_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            uid INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            lang TEXT DEFAULT 'hy', balance INTEGER NOT NULL DEFAULT 0,
            joined_at TEXT NOT NULL, last_daily TEXT
        );
        CREATE TABLE IF NOT EXISTS inventory(
            uid INTEGER NOT NULL, product TEXT NOT NULL, qty INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(uid, product)
        );
        CREATE TABLE IF NOT EXISTS prices(
            product TEXT PRIMARY KEY, price REAL NOT NULL, change REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS trades(
            id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL,
            product TEXT NOT NULL, side TEXT NOT NULL, qty INTEGER NOT NULL,
            unit_price REAL NOT NULL, total INTEGER NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS payments(
            id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL,
            telegram_charge_id TEXT NOT NULL UNIQUE, stars INTEGER NOT NULL,
            credits INTEGER NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS price_history(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product TEXT NOT NULL, price REAL NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_hist_product ON price_history(product, id);
        CREATE INDEX IF NOT EXISTS idx_trades_uid ON trades(uid, id);
        """)
    with tx() as c:
        # Older databases: add any column that is missing, repair NULLs.
        existing = {r["name"] for r in c.execute("PRAGMA table_info(users)").fetchall()}
        for column, definition in {
            "username": "TEXT DEFAULT ''", "first_name": "TEXT DEFAULT ''",
            "lang": "TEXT DEFAULT 'hy'", "balance": "INTEGER NOT NULL DEFAULT 0",
            "joined_at": "TEXT NOT NULL DEFAULT ''", "last_daily": "TEXT",
        }.items():
            if column not in existing:
                c.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
        c.execute("UPDATE users SET balance=0 WHERE balance IS NULL")
        c.execute("UPDATE users SET lang='hy' WHERE lang IS NULL OR lang=''")
        c.execute("UPDATE users SET joined_at=? WHERE joined_at IS NULL OR joined_at=''",
                  (stamp(now()),))
        for key, (_, _, price) in PRODUCTS.items():
            c.execute("INSERT OR IGNORE INTO prices(product,price,change) VALUES(?,?,0)", (key, price))
            if not c.execute("SELECT 1 FROM price_history WHERE product=? LIMIT 1", (key,)).fetchone():
                cur = c.execute("SELECT price FROM prices WHERE product=?", (key,)).fetchone()
                c.execute("INSERT INTO price_history(product,price,created_at) VALUES(?,?,?)",
                          (key, cur["price"], stamp(now())))
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('round_start',?)", (stamp(now()),))
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('round_ended','0')")


def setting(key, default=None):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    with tx() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def round_ended():
    return setting("round_ended") == "1"


def get_round_end():
    return parse_dt(setting("round_start")) + timedelta(days=ROUND_DAYS)


# --------------------------------------------------------------------------- #
# Users + language
# --------------------------------------------------------------------------- #
_LANG = {}
_LANG_LOCK = threading.Lock()


def get_lang(uid):
    with _LANG_LOCK:
        if uid in _LANG:
            return _LANG[uid]
    with db() as c:
        row = c.execute("SELECT lang FROM users WHERE uid=?", (uid,)).fetchone()
    lang = row["lang"] if row and row["lang"] in TEXT else "hy"
    with _LANG_LOCK:
        _LANG[uid] = lang
    return lang


def set_lang(uid, lang):
    with tx() as c:
        c.execute("UPDATE users SET lang=? WHERE uid=?", (lang, uid))
    with _LANG_LOCK:
        _LANG[uid] = lang


def tr(user_id, key, /, **kwargs):
    # positional-only so templates can use a {uid} placeholder
    template = TEXT[get_lang(user_id)].get(key) or TEXT["en"].get(key, key)
    return template.format(**kwargs) if kwargs else template


def register_user(user):
    uid = user["id"]
    code = (user.get("language_code") or "").lower()
    lang = "ru" if code.startswith("ru") else "en" if code.startswith("en") else "hy"
    with tx() as c:
        c.execute("""INSERT OR IGNORE INTO users(uid,username,first_name,joined_at,balance,lang)
                     VALUES(?,?,?,?,?,?)""",
                  (uid, user.get("username") or "", user.get("first_name") or "",
                   stamp(now()), START_BALANCE, lang))
        c.execute("UPDATE users SET username=?, first_name=? WHERE uid=?",
                  (user.get("username") or "", user.get("first_name") or "", uid))


# --------------------------------------------------------------------------- #
# Formatting helpers
# --------------------------------------------------------------------------- #
def fmt(n):
    return f"{int(n):,}".replace(",", " ")


def remaining_text(delta, lang):
    t = TEXT[lang]
    seconds = max(0, int(delta.total_seconds()))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes = seconds // 60
    return f"{days}{t['days']} {hours}{t['hours']} {minutes}{t['minutes']}"


def trend(change):
    if change > 0.05:
        return f"🟢▲ +{change:.1f}%"
    if change < -0.05:
        return f"🔴▼ {change:.1f}%"
    return "⚪ 0.0%"


def spark(values):
    bars = "▁▂▃▄▅▆▇█"
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return bars[3] * len(values)
    return "".join(bars[min(7, int((v - lo) / (hi - lo) * 7.999))] for v in values)


def display_name(row):
    if row["username"]:
        return "@" + html.escape(row["username"])
    if row["first_name"]:
        return html.escape(row["first_name"])
    return str(row["uid"])


def level_text(uid, worth):
    lvl = LEVELS[0]
    for item in LEVELS:
        if worth >= item[0]:
            lvl = item
    return f"{lvl[1]} {lvl[2][get_lang(uid)]}"


def standings():
    """All players ordered by net worth = balance + inventory at current prices."""
    with db() as c:
        rows = c.execute("""
            SELECT u.uid, u.username, u.first_name, u.balance,
                   COALESCE(SUM(i.qty * p.price), 0) AS stock
            FROM users u
            LEFT JOIN inventory i ON i.uid = u.uid AND i.qty > 0
            LEFT JOIN prices p ON p.product = i.product
            GROUP BY u.uid""").fetchall()
    table = []
    for r in rows:
        bal, stock = int(r["balance"] or 0), int(r["stock"] or 0)
        table.append({"uid": r["uid"], "username": r["username"], "first_name": r["first_name"],
                      "balance": bal, "stock": stock, "worth": bal + stock})
    table.sort(key=lambda x: (-x["worth"], x["uid"]))
    return table


def player_stats(uid):
    table = standings()
    for i, row in enumerate(table, 1):
        if row["uid"] == uid:
            return row, i, len(table)
    return {"balance": 0, "stock": 0, "worth": 0}, len(table) + 1, len(table)


# --------------------------------------------------------------------------- #
# Keyboards (raw JSON; `style`: primary=blue, success=green, danger=red)
# --------------------------------------------------------------------------- #
def B(text, data, style=None):
    button = {"text": text, "callback_data": data}
    if style and BUTTON_COLORS:
        button["style"] = style
    return button


def KB(rows):
    return {"inline_keyboard": rows}


def main_kb(uid):
    rows = [
        [B(tr(uid, "market_btn"), "market", "primary"), B(tr(uid, "balance_btn"), "balance", "success")],
        [B(tr(uid, "chart_btn"), "chart", "primary"), B(tr(uid, "leaders_btn"), "leaders", "primary")],
        [B(tr(uid, "daily_btn"), "daily", "success"), B(tr(uid, "inventory_btn"), "inventory")],
        [B(tr(uid, "history_btn"), "history"), B(tr(uid, "round_btn"), "round")],
        [B(tr(uid, "topup_btn"), "donate", "success")],
        [B(tr(uid, "language_btn"), "language")],
    ]
    if uid in ADMIN_IDS:
        rows.append([B(tr(uid, "admin_btn"), "admin", "danger")])
    return KB(rows)


def back_kb(uid, target="home"):
    return KB([[B(tr(uid, "back"), target)]])


def funds_kb(uid, key):
    return KB([
        [B(tr(uid, "topup_btn"), "donate", "success"), B(tr(uid, "daily_btn"), "daily", "success")],
        [B(tr(uid, "back"), f"product:{key}")],
    ])


# --------------------------------------------------------------------------- #
# Screens: each returns (text, keyboard)
# --------------------------------------------------------------------------- #
def home_view(uid):
    stats, rank, total = player_stats(uid)
    remaining = "🏁" if round_ended() else remaining_text(get_round_end() - now(), get_lang(uid))
    text = tr(uid, "home", level=level_text(uid, stats["worth"]), balance=fmt(stats["balance"]),
              worth=fmt(stats["worth"]), rank=rank, total=total, remaining=remaining, currency=CURRENCY)
    return text, main_kb(uid)


def round_over_view(uid):
    winner_uid = setting("winner_uid")
    row = None
    if winner_uid and winner_uid.isdigit():
        with db() as c:
            row = c.execute("SELECT uid,username,first_name FROM users WHERE uid=?",
                            (int(winner_uid),)).fetchone()
    if row:
        line = tr(uid, "winner_line", winner=display_name(row), uid=row["uid"],
                  worth=fmt(int(setting("winner_worth", "0"))), currency=CURRENCY)
    else:
        line = tr(uid, "no_winner")
    return tr(uid, "round_over", winner_line=line), back_kb(uid)


def news_line(uid):
    raw = setting("news")
    if not raw:
        return ""
    try:
        ev = json.loads(raw)
        emoji, names, _ = PRODUCTS[ev["key"]]
        return "\n" + tr(uid, "news_" + ev["kind"], emoji=emoji, name=names[get_lang(uid)],
                         pct=ev["pct"]) + "\n"
    except Exception:
        return ""


def market_view(uid):
    lang = get_lang(uid)
    with db() as c:
        rows = {r["product"]: r for r in c.execute("SELECT product,price,change FROM prices")}
    lines = [tr(uid, "market") + news_line(uid)]
    kb = []
    for key, (emoji, names, _) in PRODUCTS.items():
        r = rows[key]
        lines.append(f"{emoji} <b>{names[lang]}</b> — {r['price']:.2f} {CURRENCY}  {trend(r['change'])}")
        up = r["change"] >= 0
        kb.append([B(f"{emoji} {names[lang]} · {r['price']:.0f} {CURRENCY} {'▲' if up else '▼'}",
                     f"product:{key}", "success" if up else "danger")])
    kb.append([B(tr(uid, "chart_btn"), "chart", "primary"), B(tr(uid, "back"), "home")])
    return "\n".join(lines), KB(kb)


def chart_view(uid):
    lang = get_lang(uid)
    lines = [tr(uid, "chart")]
    with db() as c:
        for key, (emoji, names, _) in PRODUCTS.items():
            hist = [r["price"] for r in c.execute(
                "SELECT price FROM price_history WHERE product=? ORDER BY id DESC LIMIT ?",
                (key, SPARK_POINTS)).fetchall()][::-1]
            cur = c.execute("SELECT price,change FROM prices WHERE product=?", (key,)).fetchone()
            lines.append(f"{emoji} <b>{names[lang]}</b> {cur['price']:.2f}  {trend(cur['change'])}\n"
                         f"<code>{spark(hist)}</code>")
    return "\n".join(lines), KB([[B(tr(uid, "market_btn"), "market", "primary")],
                                 [B(tr(uid, "back"), "home")]])


def balance_view(uid):
    stats, rank, total = player_stats(uid)
    with db() as c:
        row = c.execute("SELECT username FROM users WHERE uid=?", (uid,)).fetchone()
    username = "@" + html.escape(row["username"]) if row and row["username"] else "—"
    text = tr(uid, "balance", level=level_text(uid, stats["worth"]), balance=fmt(stats["balance"]),
              stock=fmt(stats["stock"]), worth=fmt(stats["worth"]), rank=rank, total=total,
              username=username, uid=uid, currency=CURRENCY)
    return text, KB([
        [B(tr(uid, "topup_btn"), "donate", "success")],
        [B(tr(uid, "market_btn"), "market", "primary"), B(tr(uid, "daily_btn"), "daily", "success")],
        [B(tr(uid, "back"), "home")],
    ])


def donate_view(uid):
    return tr(uid, "topup_title"), KB([
        [B("⭐ 10 Stars → 1 000 VGC", "topup:10", "primary")],
        [B("🌟 25 Stars → 2 700 VGC  (+8%)", "topup:25", "success")],
        [B("💫 50 Stars → 6 000 VGC  (+20%)", "topup:50", "success")],
        [B("🚀 100 Stars → 13 000 VGC  (+30%)", "topup:100", "danger")],
        [B(tr(uid, "back"), "balance")],
    ])


def leaders_view(uid):
    table = standings()
    medals = ["🥇", "🥈", "🥉"]
    lines = [tr(uid, "leader")]
    for i, r in enumerate(table[:10], 1):
        mark = medals[i - 1] if i <= 3 else f"{i}."
        me = f" ← {tr(uid, 'you')}" if r["uid"] == uid else ""
        lines.append(f"{mark} {display_name(r)} — <b>{fmt(r['worth'])} {CURRENCY}</b>{me}")
    mine = next(((i, r) for i, r in enumerate(table, 1) if r["uid"] == uid), None)
    if mine and mine[0] > 10:
        lines.append(f"…\n{mine[0]}. {tr(uid, 'you')} — <b>{fmt(mine[1]['worth'])} {CURRENCY}</b>")
    return "\n".join(lines), back_kb(uid)


def inventory_view(uid):
    lang = get_lang(uid)
    with db() as c:
        rows = c.execute("SELECT i.product,i.qty,p.price FROM inventory i "
                         "JOIN prices p ON p.product=i.product WHERE i.uid=? AND i.qty>0",
                         (uid,)).fetchall()
    rows = [r for r in rows if r["product"] in PRODUCTS]
    if not rows:
        text = tr(uid, "empty")
    else:
        lines, total = [tr(uid, "inventory")], 0
        for r in rows:
            emoji, names, _ = PRODUCTS[r["product"]]
            value = int(r["qty"] * r["price"])
            total += value
            lines.append(f"{emoji} {names[lang]}: <b>{r['qty']}</b> ≈ {fmt(value)} {CURRENCY}")
        lines.append(f"\n💼 Σ <b>{fmt(total)} {CURRENCY}</b>")
        text = "\n".join(lines)
    return text, KB([[B(tr(uid, "market_btn"), "market", "primary")], [B(tr(uid, "back"), "home")]])


def history_view(uid):
    lang = get_lang(uid)
    with db() as c:
        rows = c.execute("SELECT product,side,qty,total FROM trades WHERE uid=? "
                         "ORDER BY id DESC LIMIT 10", (uid,)).fetchall()
    rows = [r for r in rows if r["product"] in PRODUCTS]
    if not rows:
        return tr(uid, "no_history"), back_kb(uid)
    lines = [tr(uid, "history")]
    for r in rows:
        emoji, names, _ = PRODUCTS[r["product"]]
        buy = r["side"] == "buy"
        lines.append(f"{'🟢' if buy else '🔴'} {tr(uid, 'buy' if buy else 'sell')} · "
                     f"{emoji} {names[lang]} ×{r['qty']} · {fmt(r['total'])} {CURRENCY}")
    return "\n".join(lines), back_kb(uid)


def admin_text(uid):
    with db() as c:
        users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        trades = c.execute("SELECT COUNT(*) n FROM trades").fetchone()["n"]
        credits = c.execute("SELECT COALESCE(SUM(balance),0) n FROM users").fetchone()["n"]
        pay = c.execute("SELECT COUNT(*) n, COALESCE(SUM(stars),0) s FROM payments").fetchone()
        today = stamp(now().replace(hour=0, minute=0, second=0, microsecond=0))
        today_users = c.execute("SELECT COUNT(*) n FROM users WHERE joined_at>=?", (today,)).fetchone()["n"]
        today_trades = c.execute("SELECT COUNT(*) n FROM trades WHERE created_at>=?", (today,)).fetchone()["n"]
    status = "🏁 ԱՎԱՐՏՎԱԾ" if round_ended() else "🟢 ԱԿՏԻՎ"
    return (
        "🛡 <b>VEGEX CONTROL CENTER</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👥 Օգտատերեր՝ <b>{fmt(users)}</b>  (+{fmt(today_users)} այսօր)\n"
        f"🔄 Գործարքներ՝ <b>{fmt(trades)}</b>  (+{fmt(today_trades)} այսօր)\n"
        f"💰 Շրջանառվող բալանս՝ <b>{fmt(credits)} {CURRENCY}</b>\n"
        f"💎 Վճարումներ՝ <b>{fmt(pay['n'])}</b> / ⭐ <b>{fmt(pay['s'])}</b>\n"
        f"⏱ Մրցույթի կարգավիճակ՝ <b>{status}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Ընտրիր կառավարման բաժինը 👇"
    )


def admin_kb(uid):
    return KB([
        [B("📊 Վիճակագրություն", "admin_stats", "primary"),
         B("👥 Օգտատերեր", "admin_users", "primary")],
        [B("🏆 Թոփ խաղացողներ", "admin_top", "success"),
         B("💎 Վճարումներ", "admin_payments", "success")],
        [B("🧾 Վերջին գործարքներ", "admin_trades"),
         B("⚙️ Համակարգ", "admin_system")],
        [B("🔄 Թարմացնել", "admin", "primary"),
         B("🏠 Գլխավոր", "home")]
    ])


def admin_detail(uid, section):
    if uid not in ADMIN_IDS:
        return tr(uid, "admin_only"), back_kb(uid)
    if section == "stats":
        return admin_text(uid), admin_kb(uid)
    if section == "users":
        with db() as c:
            rows = c.execute(
                "SELECT uid,username,first_name,balance,joined_at FROM users "
                "ORDER BY joined_at DESC LIMIT 12"
            ).fetchall()
            total = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        lines = ["👥 <b>ՎԵՐՋԻՆ ՕԳՏԱՏԵՐԵՐ</b>", f"Ընդամենը՝ <b>{fmt(total)}</b>", ""]
        for r in rows:
            name = html.escape((r["first_name"] or "Անանուն")[:24])
            username = (" @" + html.escape(r["username"])) if r["username"] else ""
            lines.append(f"• {name}{username}\n  <code>{r['uid']}</code> · {fmt(r['balance'])} VGC")
        lines += ["", "Օգտատիրոջ բալանսը փոխելու համար՝", "<code>/grant USER_ID AMOUNT</code>"]
        return "\n".join(lines), admin_kb(uid)
    if section == "top":
        rows = standings()[:10]
        lines = ["🏆 <b>ԹՈՓ 10 ԽԱՂԱՑՈՂՆԵՐ</b>", ""]
        if not rows:
            lines.append("Դեռ մասնակիցներ չկան։")
        for i, r in enumerate(rows, 1):
            name = html.escape(display_name(r))
            lines.append(f"{i}. {name} — <b>{fmt(r['worth'])} VGC</b>")
        return "\n".join(lines), admin_kb(uid)
    if section == "payments":
        with db() as c:
            rows = c.execute(
                "SELECT uid,stars,credits,created_at FROM payments ORDER BY id DESC LIMIT 10"
            ).fetchall()
        lines = ["💎 <b>ՎԵՐՋԻՆ ՎՃԱՐՈՒՄՆԵՐ</b>", ""]
        if not rows:
            lines.append("Վճարումներ դեռ չկան։")
        for r in rows:
            lines.append(
                f"⭐ {r['stars']} → <b>+{fmt(r['credits'])} VGC</b>\n"
                f"👤 <code>{r['uid']}</code> · {html.escape(r['created_at'])}"
            )
        return "\n".join(lines), admin_kb(uid)
    if section == "trades":
        with db() as c:
            rows = c.execute(
                "SELECT uid,product,side,qty,total,created_at FROM trades ORDER BY id DESC LIMIT 10"
            ).fetchall()
        lines = ["🧾 <b>ՎԵՐՋԻՆ ԳՈՐԾԱՐՔՆԵՐ</b>", ""]
        if not rows:
            lines.append("Գործարքներ դեռ չկան։")
        for r in rows:
            emoji = PRODUCTS.get(r["product"], ("📦",))[0]
            side = "ԳՆՈՒՄ" if r["side"] == "buy" else "ՎԱՃԱՌՔ"
            lines.append(
                f"{emoji} {side} · {r['qty']} հատ · {fmt(r['total'])} VGC\n"
                f"👤 <code>{r['uid']}</code> · {html.escape(r['created_at'])}"
            )
        return "\n".join(lines), admin_kb(uid)
    if section == "system":
        with db() as c:
            db_users = c.execute("PRAGMA user_version").fetchone()[0]
            db_size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0
        volume = "Միացված" if _VOLUME else "Չի հայտնաբերվել"
        return (
            "⚙️ <b>ՀԱՄԱԿԱՐԳԻ ՎԻՃԱԿ</b>\n\n"
            f"🐍 Python՝ {sys.version.split()[0]}\n"
            f"💾 DB՝ {html.escape(os.path.basename(DB_PATH))}\n"
            f"📦 DB չափ՝ {fmt(db_size)} bytes\n"
            f"🚂 Railway Volume՝ {volume}\n"
            f"🧩 DB schema՝ {db_users}\n"
            f"⏱ Գնի թարմացում՝ ամեն {max(1, PRICE_INTERVAL // 60)} րոպեն մեկ\n"
            f"🏁 Շրջանի տևողություն՝ {ROUND_DAYS} օր"
        ), admin_kb(uid)
    return admin_text(uid), admin_kb(uid)


# --------------------------------------------------------------------------- #
# Trading
# --------------------------------------------------------------------------- #
def calc_total(side, price, qty):
    raw = round(price * qty, 6)
    return math.ceil(raw) if side == "buy" else math.floor(raw)


def get_stock(uid, key):
    with db() as c:
        row = c.execute("SELECT qty FROM inventory WHERE uid=? AND product=?", (uid, key)).fetchone()
    return row["qty"] if row else 0


def product_view(uid, key):
    emoji, names, _ = PRODUCTS[key]
    with db() as c:
        p = c.execute("SELECT price,change FROM prices WHERE product=?", (key,)).fetchone()
        u = c.execute("SELECT balance FROM users WHERE uid=?", (uid,)).fetchone()
    text = tr(uid, "product", emoji=emoji, name=names[get_lang(uid)], price=f"{p['price']:.2f}",
              trend=trend(p["change"]), stock=get_stock(uid, key),
              balance=fmt(u["balance"] if u else 0), currency=CURRENCY)
    return text, KB([
        [B(f"🟢 {tr(uid, 'buy')} 1", f"trade:buy:{key}:1", "success"),
         B("5", f"trade:buy:{key}:5", "success"), B("10", f"trade:buy:{key}:10", "success"),
         B("25", f"trade:buy:{key}:25", "success")],
        [B(f"🔴 {tr(uid, 'sell')} 1", f"trade:sell:{key}:1", "danger"),
         B("5", f"trade:sell:{key}:5", "danger"), B("10", f"trade:sell:{key}:10", "danger"),
         B(tr(uid, "sell_all"), f"trade:sell:{key}:all", "danger")],
        [B(tr(uid, "back"), "market")],
    ])


def confirm_view(uid, side, key, qty, total, note=""):
    emoji, names, _ = PRODUCTS[key]
    text = note + tr(uid, "confirm", action=tr(uid, side), qty=qty, emoji=emoji,
                     name=names[get_lang(uid)], total=fmt(total), currency=CURRENCY)
    return text, KB([
        [B("✅ " + tr(uid, "yes"), f"confirm:{side}:{key}:{qty}:{total}", "success")],
        [B("❌ " + tr(uid, "cancel"), f"product:{key}", "danger")],
    ])


def execute_trade(uid, side, key, qty, expected_total):
    """Returns (status, value): ok | closed | funds | stock | changed."""
    if round_ended():
        return "closed", 0
    with tx() as c:
        p = c.execute("SELECT price FROM prices WHERE product=?", (key,)).fetchone()
        u = c.execute("SELECT balance FROM users WHERE uid=?", (uid,)).fetchone()
        inv = c.execute("SELECT qty FROM inventory WHERE uid=? AND product=?", (uid, key)).fetchone()
        if not p or not u:
            return "stock", 0
        total = calc_total(side, p["price"], qty)
        if total != expected_total:
            return "changed", total
        if side == "buy":
            if u["balance"] < total:
                return "funds", total
            c.execute("UPDATE users SET balance=balance-? WHERE uid=?", (total, uid))
            c.execute("""INSERT INTO inventory(uid,product,qty) VALUES(?,?,?)
                         ON CONFLICT(uid,product) DO UPDATE SET qty=qty+excluded.qty""",
                      (uid, key, qty))
        else:
            if (inv["qty"] if inv else 0) < qty:
                return "stock", 0
            c.execute("UPDATE users SET balance=balance+? WHERE uid=?", (total, uid))
            c.execute("UPDATE inventory SET qty=qty-? WHERE uid=? AND product=?", (qty, uid, key))
        c.execute("""INSERT INTO trades(uid,product,side,qty,unit_price,total,created_at)
                     VALUES(?,?,?,?,?,?,?)""", (uid, key, side, qty, p["price"], total, stamp(now())))
    return "ok", total


def claim_daily(uid):
    """Atomically add one daily reward; repeated/parallel taps cannot double-credit."""
    current = now()
    with tx() as c:
        row = c.execute("SELECT last_daily FROM users WHERE uid=?", (uid,)).fetchone()
        if row is None:
            return tr(uid, "error")
        last = None
        if row["last_daily"]:
            try:
                last = parse_dt(row["last_daily"])
            except (TypeError, ValueError):
                # Repair a malformed legacy timestamp instead of blocking the player forever.
                log.warning("Invalid last_daily timestamp for user %s; resetting timer", uid)
        if last and current < last + timedelta(hours=24):
            remaining = last + timedelta(hours=24) - current
            return tr(uid, "daily_wait",
                      time=remaining_text(remaining, get_lang(uid)))
        # No upper balance cap is applied: balance grows cumulatively.
        c.execute("UPDATE users SET balance=balance+?,last_daily=? WHERE uid=?",
                  (DAILY_REWARD, stamp(current), uid))
    return tr(uid, "daily_ok", reward=fmt(DAILY_REWARD), currency=CURRENCY)


# --------------------------------------------------------------------------- #
# Telegram plumbing
# --------------------------------------------------------------------------- #
def send(chat_id, text, kb=None):
    return api("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML",
               reply_markup=kb, disable_web_page_preview=True)


def show(cq, text, kb):
    """Edit the screen the button lives on; send a fresh one if editing is impossible."""
    msg = cq.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id") or cq["from"]["id"]
    message_id = msg.get("message_id")
    try:
        if message_id is None:
            raise ApiError(400, "no message to edit")
        api("editMessageText", chat_id=chat_id, message_id=message_id, text=text,
            parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)
    except ApiError as exc:
        if "not modified" in exc.desc.lower():
            return
        log.warning("edit failed (%s); sending a new message", exc)
        send(chat_id, text, kb)


def route(user, cq, data):
    """Map a button press to a screen. Returns (text, kb) or None."""
    uid = user["id"]
    action, _, rest = data.partition(":")
    lang = get_lang(uid)

    if action == "home":
        return home_view(uid)
    if action == "balance":
        return balance_view(uid)
    if action == "donate":
        return donate_view(uid)
    if action == "chart":
        return chart_view(uid)
    if action == "leaders":
        return leaders_view(uid)
    if action == "inventory":
        return inventory_view(uid)
    if action == "history":
        return history_view(uid)
    if action == "market":
        return round_over_view(uid) if round_ended() else market_view(uid)
    if action == "round":
        if round_ended():
            return round_over_view(uid)
        return tr(uid, "round", remaining=remaining_text(get_round_end() - now(), lang)), back_kb(uid)
    if action == "daily":
        if round_ended():
            return round_over_view(uid)
        text = claim_daily(uid)
        return text + "\n\n" + home_view(uid)[0], main_kb(uid)
    if action == "language":
        return tr(uid, "choose_lang"), KB([
            [B("🇦🇲 Հայերեն", "lang:hy", "primary")], [B("🇷🇺 Русский", "lang:ru", "primary")],
            [B("🇬🇧 English", "lang:en", "primary")], [B(tr(uid, "back"), "home")]])
    if action == "lang":
        if rest in TEXT:
            set_lang(uid, rest)
            return tr(uid, "lang_saved") + "\n\n" + home_view(uid)[0], main_kb(uid)
        return home_view(uid)
    if action == "admin":
        if uid not in ADMIN_IDS:
            return tr(uid, "admin_only"), back_kb(uid)
        return admin_text(uid), admin_kb(uid)
    if action.startswith("admin_"):
        if uid not in ADMIN_IDS:
            return tr(uid, "admin_only"), back_kb(uid)
        return admin_detail(uid, action[6:])
    if action == "product":
        if rest not in PRODUCTS:
            return home_view(uid)
        return round_over_view(uid) if round_ended() else product_view(uid, rest)

    if action == "topup":
        if not rest.isdigit() or int(rest) not in TOPUP_PACKAGES:
            return home_view(uid)
        if round_ended():
            return round_over_view(uid)
        stars = int(rest)
        credits = TOPUP_PACKAGES[stars]
        chat_id = ((cq.get("message") or {}).get("chat") or {}).get("id") or uid
        api("sendInvoice", chat_id=chat_id,
            title=tr(uid, "invoice_title", credits=fmt(credits)),
            description=tr(uid, "invoice_desc", credits=fmt(credits)),
            payload=f"vegex_topup:{uid}:{stars}:{credits}",
            currency="XTR", prices=[{"label": f"{fmt(credits)} VGC", "amount": stars}])
        return None

    if action == "trade":
        parts = rest.split(":")
        if len(parts) != 3 or parts[0] not in ("buy", "sell") or parts[1] not in PRODUCTS:
            return home_view(uid)
        side, key, qty_s = parts
        if round_ended():
            return round_over_view(uid)
        stock = get_stock(uid, key)
        qty = stock if qty_s == "all" else (int(qty_s) if qty_s.isdigit() else 0)
        if side == "sell" and (qty < 1 or stock < qty):
            return tr(uid, "no_stock"), back_kb(uid, f"product:{key}")
        if qty < 1 or qty > 10000:
            return home_view(uid)
        with db() as c:
            price = c.execute("SELECT price FROM prices WHERE product=?", (key,)).fetchone()["price"]
            row = c.execute("SELECT balance FROM users WHERE uid=?", (uid,)).fetchone()
        total = calc_total(side, price, qty)
        if side == "buy" and (row["balance"] if row else 0) < total:
            return tr(uid, "not_enough"), funds_kb(uid, key)
        return confirm_view(uid, side, key, qty, total)

    if action == "confirm":
        parts = rest.split(":")
        try:
            side, key, qty, expected = parts[0], parts[1], int(parts[2]), int(parts[3])
        except (IndexError, ValueError):
            return home_view(uid)
        if len(parts) != 4 or side not in ("buy", "sell") or key not in PRODUCTS or not 1 <= qty <= 10000:
            return home_view(uid)
        status, value = execute_trade(uid, side, key, qty, expected)
        if status == "ok":
            emoji, names, _ = PRODUCTS[key]
            msg = tr(uid, "bought" if side == "buy" else "sold", qty=qty, total=fmt(value), currency=CURRENCY)
            return "✅ " + msg, KB([
                [B(f"{emoji} {names[lang]}", f"product:{key}", "primary"),
                 B(tr(uid, "market_btn"), "market", "primary")],
                [B(tr(uid, "home_btn"), "home")]])
        if status == "changed":
            return confirm_view(uid, side, key, qty, value,
                                note=tr(uid, "price_changed") + f"{fmt(value)} {CURRENCY}\n\n")
        if status == "funds":
            return tr(uid, "not_enough"), funds_kb(uid, key)
        if status == "closed":
            return round_over_view(uid)
        return tr(uid, "no_stock"), back_kb(uid, f"product:{key}")

    return home_view(uid)


def handle_callback(cq):
    user = cq["from"]
    register_user(user)
    try:
        api("answerCallbackQuery", callback_query_id=cq["id"], _retries=1, _timeout=10)
    except ApiError:
        pass        # query too old: still process the press
    result = route(user, cq, cq.get("data") or "")
    if result:
        show(cq, *result)


# ----- payments ------------------------------------------------------------- #
def parse_topup_payload(payload):
    parts = (payload or "").split(":")
    if len(parts) != 4 or parts[0] != "vegex_topup":
        raise ValueError("bad payload")
    uid, stars, credits = (int(x) for x in parts[1:])
    if TOPUP_PACKAGES.get(stars) != credits:
        raise ValueError("unknown package")
    return uid, stars, credits


def handle_precheckout(pq):
    user = pq["from"]
    register_user(user)
    try:
        target, stars, _ = parse_topup_payload(pq.get("invoice_payload"))
        if target != user["id"] or pq.get("currency") != "XTR" or pq.get("total_amount") != stars:
            raise ValueError("mismatch")
        if round_ended():
            raise ValueError("round ended")
    except Exception:
        api("answerPreCheckoutQuery", pre_checkout_query_id=pq["id"], ok=False,
            error_message=tr(user["id"], "pay_refused")[:200])
        return
    api("answerPreCheckoutQuery", pre_checkout_query_id=pq["id"], ok=True)


def handle_payment(user, chat_id, pay):
    uid = user["id"]
    try:
        target, stars, credits = parse_topup_payload(pay.get("invoice_payload"))
        if target != uid or pay.get("currency") != "XTR" or pay.get("total_amount") != stars:
            raise ValueError("mismatch")
    except Exception:
        log.error("Invalid successful_payment from %s: %r", uid, pay)
        send(chat_id, tr(uid, "topup_bad"))
        return
    try:
        with tx() as c:
            c.execute("INSERT INTO payments(uid,telegram_charge_id,stars,credits,created_at) "
                      "VALUES(?,?,?,?,?)",
                      (uid, pay["telegram_payment_charge_id"], stars, credits, stamp(now())))
            c.execute("UPDATE users SET balance=balance+? WHERE uid=?", (credits, uid))
    except sqlite3.IntegrityError:
        send(chat_id, tr(uid, "topup_dup"))
        return
    log.info("Top-up: user %s paid %s stars -> %s %s", uid, stars, credits, CURRENCY)
    send(chat_id, tr(uid, "topup_ok", credits=fmt(credits), stars=stars, currency=CURRENCY), main_kb(uid))
    for admin in ADMIN_IDS:
        try:
            send(admin, f"💎 Top-up: {uid} (@{html.escape(user.get('username') or '—')}) "
                        f"paid {stars} ⭐ → +{fmt(credits)} {CURRENCY}")
        except ApiError:
            pass


# ----- messages ------------------------------------------------------------- #
def admin_links(uid):
    if not ADMIN_IDS:
        return "—"
    return ", ".join(f'<a href="tg://user?id={a}">admin</a>' for a in sorted(ADMIN_IDS))


def broadcast(text):
    with db() as c:
        ids = [r["uid"] for r in c.execute("SELECT uid FROM users")]
    sent = 0
    for uid in ids:
        try:
            send(uid, text)
            sent += 1
        except ApiError:
            pass
        time.sleep(0.05)
    log.info("Broadcast delivered to %s/%s users", sent, len(ids))
    return sent


def handle_message(msg):
    user = msg.get("from")
    chat = msg.get("chat") or {}
    if not user or user.get("is_bot") or chat.get("type") != "private":
        return
    register_user(user)
    uid, chat_id = user["id"], chat["id"]

    if msg.get("successful_payment"):
        handle_payment(user, chat_id, msg["successful_payment"])
        return

    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        send(chat_id, tr(uid, "unknown") + "\n\n" + home_view(uid)[0], main_kb(uid))
        return

    parts = text.split()
    cmd, args = parts[0][1:].split("@")[0].lower(), parts[1:]
    if cmd in ("start", "menu"):
        t, kb = home_view(uid)
        send(chat_id, (tr(uid, "welcome") + "\n\n" if cmd == "start" else "") + t, kb)
    elif cmd == "balance":
        send(chat_id, *balance_view(uid))
    elif cmd in ("donate", "topup"):
        send(chat_id, *donate_view(uid))
    elif cmd == "help":
        send(chat_id, tr(uid, "help"), main_kb(uid))
    elif cmd == "paysupport":
        send(chat_id, tr(uid, "paysupport", admins=admin_links(uid), uid=uid))
    elif cmd == "admin":
        if uid in ADMIN_IDS:
            send(chat_id, admin_text(uid), admin_kb(uid))
        else:
            send(chat_id, tr(uid, "admin_only"))
    elif cmd in ("stats", "users", "top", "payments", "trades", "system"):
        if uid not in ADMIN_IDS:
            send(chat_id, tr(uid, "admin_only"))
            return
        send(chat_id, *admin_detail(uid, {
            "stats": "stats", "users": "users", "top": "top",
            "payments": "payments", "trades": "trades", "system": "system"
        }[cmd]))
    elif cmd == "grant":
        if uid not in ADMIN_IDS:
            send(chat_id, tr(uid, "admin_only"))
            return
        try:
            target, amount = int(args[0]), int(args[1])
            if target <= 0 or amount == 0 or abs(amount) > 9_000_000_000_000_000_000:
                raise ValueError("out of range")
        except (IndexError, ValueError):
            send(chat_id, "Օգտագործում՝ <code>/grant USER_ID AMOUNT</code>\nՕրինակ՝ <code>/grant 123456789 500</code>")
            return
        with tx() as c:
            found = c.execute("SELECT 1 FROM users WHERE uid=?", (target,)).fetchone() is not None
            if found:
                old_balance = int(c.execute("SELECT balance FROM users WHERE uid=?", (target,)).fetchone()["balance"] or 0)
                # SQLite INTEGER is signed 64-bit; clamp only at its technical storage limit,
                # never at the old 200 VGC daily-reward amount.
                new_balance = min(9_000_000_000_000_000_000, max(0, old_balance + amount))
                c.execute("UPDATE users SET balance=? WHERE uid=?", (new_balance, target))
        send(chat_id, f"✅ <code>{target}</code>\nՓոփոխություն՝ {amount:+d} {CURRENCY}\nՆոր բալանս՝ <b>{fmt(new_balance)} {CURRENCY}</b>"
             if found else f"❌ Օգտատեր <code>{target}</code> չի գտնվել։")
    elif cmd == "broadcast":
        if uid not in ADMIN_IDS:
            send(chat_id, tr(uid, "admin_only"))
            return
        body = text.split(None, 1)[1] if len(parts) > 1 else ""
        if not body:
            send(chat_id, "Usage: /broadcast &lt;text&gt;")
            return
        threading.Thread(target=broadcast, args=(html.escape(body),), daemon=True).start()
        send(chat_id, "📣 <b>Հայտարարությունն ուղարկվում է։</b>\nՈւղարկումը կատարվում է բոլոր գրանցված օգտատերերին։")
    else:
        send(chat_id, tr(uid, "unknown"), main_kb(uid))


# --------------------------------------------------------------------------- #
# Dispatch (thread pool, one update at a time per user)
# --------------------------------------------------------------------------- #
_user_locks = {}
_user_locks_guard = threading.Lock()


def _lock_for(uid):
    with _user_locks_guard:
        return _user_locks.setdefault(uid, threading.Lock())


def handle_update(update):
    obj = update.get("callback_query") or update.get("message")
    if not obj or not obj.get("from"):
        return
    uid = obj["from"]["id"]
    try:
        with _lock_for(uid):
            if "callback_query" in update:
                handle_callback(update["callback_query"])
            else:
                handle_message(update["message"])
    except Exception:
        log.exception("Error while handling update %s", update.get("update_id"))
        try:
            chat_id = ((obj.get("message") or obj).get("chat") or {}).get("id") or uid
            send(chat_id, tr(uid, "error"))
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Background: price ticks, news events, round end
# --------------------------------------------------------------------------- #
def update_prices():
    event = None
    if random.random() < EVENT_CHANCE:
        event = {"kind": random.choice(["boom", "crash"]),
                 "key": random.choice(list(PRODUCTS)), "pct": random.randint(10, 20)}
    with tx() as c:
        for row in c.execute("SELECT product,price FROM prices").fetchall():
            key, old = row["product"], row["price"]
            base = PRODUCTS[key][2] if key in PRODUCTS else old
            move = random.uniform(-0.08, 0.08) + (base - old) / base * 0.05
            if event and event["key"] == key:
                move += event["pct"] / 100 * (1 if event["kind"] == "boom" else -1)
            new = min(base * 2.5, max(base * 0.4, round(old * (1 + move), 2)))
            change = (new / old - 1) * 100 if old else 0
            c.execute("UPDATE prices SET price=?,change=? WHERE product=?", (new, change, key))
            c.execute("INSERT INTO price_history(product,price,created_at) VALUES(?,?,?)",
                      (key, new, stamp(now())))
            c.execute("DELETE FROM price_history WHERE product=? AND id NOT IN "
                      "(SELECT id FROM price_history WHERE product=? ORDER BY id DESC LIMIT ?)",
                      (key, key, HISTORY_KEEP))
    if event:
        set_setting("news", json.dumps(event))


def end_round():
    table = standings()
    set_setting("round_ended", "1")
    if table:
        set_setting("winner_uid", table[0]["uid"])
        set_setting("winner_worth", table[0]["worth"])
    log.info("Round finished; winner=%s", table[0]["uid"] if table else None)
    for row in table:
        try:
            send(row["uid"], round_over_view(row["uid"])[0])
        except ApiError:
            pass
        time.sleep(0.05)


def scheduler():
    while True:
        try:
            if not round_ended():
                if now() >= get_round_end():
                    end_round()
                elif time.time() - float(setting("last_tick", "0")) >= PRICE_INTERVAL:
                    update_prices()
                    set_setting("last_tick", time.time())
        except Exception:
            log.exception("Scheduler error")
        time.sleep(5)


# --------------------------------------------------------------------------- #
# Main loop
# --------------------------------------------------------------------------- #
def publish_commands():
    cmds = {
        "hy": [("start", "🚀 Սկսել"), ("balance", "💰 Իմ բալանսը"),
               ("donate", "💎 Լիցքավորել բալանսը"), ("paysupport", "💬 Վճարման օգնություն"),
               ("help", "❓ Օգնություն")],
        "ru": [("start", "🚀 Старт"), ("balance", "💰 Мой баланс"),
               ("donate", "💎 Пополнить баланс"), ("paysupport", "💬 Помощь по оплате"),
               ("help", "❓ Помощь")],
        "en": [("start", "🚀 Start"), ("balance", "💰 My balance"),
               ("donate", "💎 Top up balance"), ("paysupport", "💬 Payment help"),
               ("help", "❓ Help")],
    }
    try:
        as_json = lambda lst: [{"command": c, "description": d} for c, d in lst]
        api("setMyCommands", commands=as_json(cmds["hy"]))
        for code in ("ru", "en"):
            api("setMyCommands", commands=as_json(cmds[code]), language_code=code)
        admin_commands = [
            {"command": "admin", "description": "🛡 Admin control panel"},
            {"command": "stats", "description": "📊 Statistics"},
            {"command": "users", "description": "👥 Recent users"},
            {"command": "top", "description": "🏆 Top players"},
            {"command": "payments", "description": "💎 Recent payments"},
            {"command": "trades", "description": "🧾 Recent trades"},
            {"command": "system", "description": "⚙️ System status"},
            {"command": "grant", "description": "➕ Adjust player balance"},
            {"command": "broadcast", "description": "📣 Send announcement"},
        ]
        for admin_id in ADMIN_IDS:
            api("setMyCommands", commands=admin_commands,
                scope={"type": "chat", "chat_id": admin_id})
    except ApiError as exc:
        log.warning("Could not publish commands: %s", exc)


def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN is not set. Add it in Railway → Variables.")
    init_db()
    log.info("Database: %s", os.path.abspath(DB_PATH))
    if not _VOLUME and not os.getenv("DB_PATH"):
        log.warning("No Railway Volume detected: the database will be LOST on every redeploy.")
    try:
        me = api("getMe")
    except ApiError as exc:
        raise SystemExit(f"Cannot log in to Telegram ({exc}). Check BOT_TOKEN.")
    log.info("Logged in as @%s", me.get("username"))
    try:
        api("deleteWebhook", drop_pending_updates=False)
    except ApiError as exc:
        log.warning("deleteWebhook failed: %s", exc)
    publish_commands()
    threading.Thread(target=scheduler, daemon=True).start()

    pool = ThreadPoolExecutor(max_workers=8)
    offset, backoff = None, 1
    log.info("VEGEX v6 is running (long polling).")
    while True:
        try:
            updates = api("getUpdates", _timeout=45, _retries=1, offset=offset, timeout=30,
                          allowed_updates=["message", "callback_query", "pre_checkout_query"])
            backoff = 1
        except ApiError as exc:
            if exc.code == 409:
                log.error("Conflict: another instance uses this BOT_TOKEN (webhook or second "
                          "process). Retrying...")
            elif exc.code == 401:
                raise SystemExit("BOT_TOKEN was rejected by Telegram (401).")
            else:
                log.warning("getUpdates failed: %s", exc)
            time.sleep(min(backoff, 30))
            backoff = min(backoff * 2, 30)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            if "pre_checkout_query" in update:       # must be answered within 10 s
                try:
                    handle_precheckout(update["pre_checkout_query"])
                except Exception:
                    log.exception("pre_checkout failed")
            else:
                pool.submit(handle_update, update)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
