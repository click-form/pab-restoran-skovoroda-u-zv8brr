#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"Сирна тарілка · 270 грн","1":"М'ясна тарілка · ковбаса с/к, бастурма, бекон, балик. 200г · 250 грн","2":"Овочева тарілка · 300г · 100 грн","3":"Помідори під сиром · помідори, соус, сир. 300г · 80 грн","4":"Бургер · 140 грн","5":"Овочевий · цибуля, огірок, помідор, зелень. 250г · 75 грн","6":"Цезар · 180 грн","7":"Грецький · 100 грн","8":"Салат зі свіжої капусти · капуста, цибуля, морква, зелень. 200г · 60 грн","9":"Салат з куркою · 140 грн","10":"М'ясо по-татарськи · 300г · 180 грн","11":"Салат з грушею та з сиром Дор Блю · 200 грн","12":"Салат з телятини · овочі-гриль, телятина. 350г · 170 грн","13":"Картопля по селянськи · 250г · 70 грн","14":"Картопля смажена з грибами · 300г · 70 грн","15":"Картопля смажена зі шкварками · 300г · 70 грн","16":"Картопля пюре · 200г · 50 грн","17":"Картопля «Фрі» · 250г · 80 грн","18":"Гречана каша · 200г · 60 грн","19":"Рис з овочами · 250г · 65 грн","20":"Бульйон курячий · курка, овочі, лапша, яйце. 350г · 65 грн","21":"Суп з фрикадельками · фрикадельки, овочі. 350г · 65 грн","22":"Солянка · м'ясне асорті, овочі. 400г · 100 грн","23":"Борщ · свинино, овочі. 400г · 90 грн","24":"Крем-суп грибний · гриби вершки, сир твердий. 350г · 100 грн","25":"Вершковий суп з копченими ковбасками · 350г · 100 грн","26":"Паста «Карбонара» · 120 грн","27":"Паста «болоньєзе» · 120 грн","28":"Пельмені · тісто, фарш з свинини + сметана. 200/50г · 70 грн","29":"Вареники в асортименті: - з картоплею/капустою · 200/50г · 65 грн","30":"Вареники в асортименті: - з м'ясом · 200/50г · 70 грн","31":"Відбивна куряча · 150г · 70 грн","32":"Піджарка зі свинини · свинина, цибуля, прянощі. 200г · 100 грн","33":"Телятина в медово-гірчичному соусі · 160 грн","34":"Медальйони з вишневим соусом · 250г · 200 грн","35":"Скумбрія запечена з овочами · 55 грн","36":"Короп смажений · 100г · 60 грн","37":"Карась смажений · 100г · 45 грн","38":"Деруни зі сметаною · 90 грн","39":"Моцарелла «Фрі» · 200г · 100 грн","40":"Сковорідка з куркою та грибами · курка, гриби, вершки, цибуля. 300г · 180 грн","41":"Сковорідка з пельменями · пельмені, гриби, цибуля, вершки. 300г · 110 грн","42":"Дерун по-гуцульськи · 200 · 155 грн","43":"Шашлик зі свинини · 100г · 90 грн","44":"Шашлик з курятини · 100г · 85 грн","45":"Стейк зі свинини (чалачач) · 100г · 90 грн","46":"Крила курячі · 100г · 60 грн","47":"Овочі гриль · 90 грн","48":"Лаваш з сиром та помідорами · 250г · 55 грн","49":"Баварські ковбаски · 100г · 70 грн","50":"Скумбрія запечена з цибулею «фрі» · 100г · 55 грн","51":"Перепілка · 100г · 80 грн","52":"Морозиво · 100г · 60 грн","53":"Сирники · 150г · 80 грн","54":"Млинці з вишнею · 150/50г · 80 грн","55":"Млинці з маком · 150/50г · 80 грн","56":"Млинці з кисломолочним сиром · 150/50г · 80 грн","57":"Штрудель · 200/50г · 130 грн","58":"Фруктова тарілка · 200г · 150 грн","59":"Шоколадний фондан · подається з морозивом. 100/50г · 100 грн","60":"Потрійний налисник · 170 грн","61":"Сирна тарілка · 250 грн","62":"М’ясна тарілка · ковбаса с/к, бастурма, бекон, балик, 200г · 240 грн","63":"Овочева тарілка · 300г · 90 грн","64":"Овочевий · цибуля, огірок, помідор, зелень, 250г · 60 грн","65":"Цезар · 170 грн","66":"Грецький · 95 грн","67":"Салат зі свіжої капусти · капуста, цибуля, морква, зелень, 200г · 55 грн","68":"Салат з куркою · 130 грн","69":"М’ясо по-татарськи · 300г · 170 грн","70":"Салат з грушею та з сиром Дор Блю · 190 грн","71":"Сковорідка «Язик у вершковому соусі» · 300г · 190 грн","72":"Шашлик з курятини · 100г · 75 грн","73":"Стейк зі свинини (чалагач) · 100г · 85 грн","74":"Крила курячі · 100г · 55 грн"}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        if guests < 1 or guests > MAX_GUESTS or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        text = (
            "<b>Нове бронювання столика</b>\n"
            "%s\n\n"
            "Ім'я: %s\n"
            "Телефон: %s\n"
            "Дата: %s\n"
            "Час: %s\n"
            "Гостей: %s\n"
            "Коментар: %s"
        ) % tuple(html.escape(str(v)) for v in (SITE_NAME, name, phone, date, time_, guests, comment or "-"))
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
