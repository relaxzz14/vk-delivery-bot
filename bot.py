
import os
import json
import sqlite3
import random
import requests
from datetime import datetime
from flask import Flask, request

app = Flask(__name__)

VK_TOKEN = os.getenv("VK_TOKEN")
VK_SECRET = os.getenv("VK_SECRET")
VK_CONFIRMATION = os.getenv("VK_CONFIRMATION")
VK_API_VERSION = "5.199"
DB_NAME = "bot.db"

MANAGER_IDS = {
    int(x.strip()) for x in os.getenv("MANAGER_IDS", "").split(",")
    if x.strip().isdigit()
}
COURIER_IDS = {
    int(x.strip()) for x in os.getenv("COURIER_IDS", "").split(",")
    if x.strip().isdigit()
}


# ================= DATABASE =================

def db_connect():
    db = sqlite3.connect(DB_NAME)
    db.row_factory = sqlite3.Row
    return db


def init_db():
    with db_connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_number TEXT NOT NULL,
                courier_id INTEGER NOT NULL,
                created_by INTEGER NOT NULL,
                peer_id INTEGER NOT NULL,
                status TEXT DEFAULT 'Назначен',
                created_at TEXT NOT NULL
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS user_states (
                user_id INTEGER PRIMARY KEY,
                peer_id INTEGER NOT NULL,
                state TEXT NOT NULL,
                data TEXT DEFAULT '{}'
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                name TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS mileage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                courier_id INTEGER NOT NULL,
                start_km REAL NOT NULL,
                end_km REAL,
                date TEXT NOT NULL,
                status TEXT DEFAULT 'Открыта'
            )
        """)

        columns = {
            row["name"] for row in db.execute("PRAGMA table_info(orders)")
        }

        additions = {
            "payment_method": "TEXT",
            "paid": "INTEGER DEFAULT 0",
            "cancel_reason": "TEXT",
            "receipt": "TEXT",
            "completed_at": "TEXT"
        }

        for name, definition in additions.items():
            if name not in columns:
                db.execute(
                    f"ALTER TABLE orders ADD COLUMN {name} {definition}"
                )


def set_state(uid, peer, state, data=None):
    with db_connect() as db:
        db.execute("""
            INSERT INTO user_states(user_id, peer_id, state, data)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                peer_id=excluded.peer_id,
                state=excluded.state,
                data=excluded.data
        """, (uid, peer, state, json.dumps(data or {}, ensure_ascii=False)))


def get_state(uid):
    with db_connect() as db:
        row = db.execute(
            "SELECT * FROM user_states WHERE user_id=?", (uid,)
        ).fetchone()

    if not row:
        return None

    return {
        "state": row["state"],
        "data": json.loads(row["data"] or "{}")
    }


def clear_state(uid):
    with db_connect() as db:
        db.execute("DELETE FROM user_states WHERE user_id=?", (uid,))


def get_setting(name):
    with db_connect() as db:
        row = db.execute(
            "SELECT value FROM settings WHERE name=?", (name,)
        ).fetchone()
    return row["value"] if row else None


def save_setting(name, value):
    with db_connect() as db:
        db.execute("""
            INSERT INTO settings(name, value) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET value=excluded.value
        """, (name, value))


# ================= BUTTONS =================

def btn(label, command, color="secondary", extra=None):
    payload = {"command": command}
    if extra:
        payload.update(extra)

    return {
        "action": {
            "type": "text",
            "label": label,
            "payload": json.dumps(payload, ensure_ascii=False)
        },
        "color": color
    }


def kb(rows, one_time=False):
    return json.dumps({
        "one_time": one_time,
        "inline": False,
        "buttons": rows
    }, ensure_ascii=False)


def main_keyboard(uid):
    rows = []

    if uid in MANAGER_IDS:
        rows += [
            [
                btn("➕ Создать заказ", "create_order", "positive"),
                btn("📋 Все заказы", "all_orders")
            ],
            [
                btn("💳 Загрузить QR", "upload_qr"),
                btn("📅 Загрузить график", "upload_schedule")
            ],
            [
                btn("📊 Отчёты", "reports")
            ]
        ]

    if uid in COURIER_IDS:
        rows += [
            [
                btn("📦 Мои заказы", "orders"),
                btn("🚗 Еду", "drive", "primary")
            ],
            [
                btn("🚩 Я на точке", "point", "primary"),
                btn("💳 QR оплаты", "show_qr")
            ],
            [
                btn("📅 Мой график", "my_schedule"),
                btn("⛽ Пробег", "mileage")
            ]
        ]

    rows.append([btn("🆔 Мой ID", "id")])
    return kb(rows)


# ================= VK API =================

def send(peer, message, uid, keyboard=None, attachment=None):
    if not VK_TOKEN:
        print("VK_TOKEN MISSING")
        return False

    data = {
        "access_token": VK_TOKEN,
        "v": VK_API_VERSION,
        "peer_id": peer,
        "random_id": random.randint(1, 2147483647),
        "message": message,
        "keyboard": keyboard or main_keyboard(uid)
    }

    if attachment:
        data["attachment"] = attachment

    try:
        r = requests.post(
            "https://api.vk.com/method/messages.send",
            data=data,
            timeout=20
        )
        result = r.json()
        print("VK SEND RESPONSE:", result)
        return "error" not in result
    except Exception as e:
        print("SEND ERROR:", repr(e))
        return False


def notify_managers(message):
    for uid in MANAGER_IDS:
        send(uid, message, uid)


def get_payload(message):
    p = message.get("payload")
    if isinstance(p, str):
        try:
            p = json.loads(p)
        except Exception:
            return {}
    return p if isinstance(p, dict) else {}


def get_command(message):
    p = get_payload(message)
    if p.get("command"):
        return p["command"]

    text = (message.get("text") or "").strip().lower()
    aliases = {
        "меню": "menu",
        "тест": "menu",
        "отмена": "cancel_flow",
        "мой id": "id"
    }
    return aliases.get(text)


def get_photo_attachment(message):
    for item in message.get("attachments", []):
        photo = item.get("photo")
        if photo:
            return (
                f"photo{photo['owner_id']}_{photo['id']}"
                + (
                    f"_{photo['access_key']}"
                    if photo.get("access_key") else ""
                )
            )
        doc = item.get("doc")
        if doc:
            return f"doc{doc['owner_id']}_{doc['id']}"
    return None


# ================= ORDERS =================

def create_order(number, courier, manager, peer):
    with db_connect() as db:
        cur = db.execute("""
            INSERT INTO orders(
                order_number, courier_id, created_by,
                peer_id, status, created_at
            )
            VALUES (?, ?, ?, ?, 'Назначен', ?)
        """, (
            number, courier, manager, peer,
            datetime.now().strftime("%d.%m.%Y %H:%M")
        ))
        return cur.lastrowid


def get_order(oid):
    with db_connect() as db:
        return db.execute(
            "SELECT * FROM orders WHERE id=?", (oid,)
        ).fetchone()


def update_order(oid, **fields):
    allowed = {
        "status", "payment_method", "paid",
        "cancel_reason", "receipt", "completed_at", "courier_id"
    }
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return

    sql = ", ".join(f"{k}=?" for k in fields)
    with db_connect() as db:
        db.execute(
            f"UPDATE orders SET {sql} WHERE id=?",
            (*fields.values(), oid)
        )


def order_buttons(order, manager=False):
    oid = order["id"]
    rows = []

    if manager:
        rows.append([
            btn("🔄 Переназначить", "reassign", extra={"oid": oid}),
            btn("❌ Отменить", "cancel_order", "negative", {"oid": oid})
        ])

        if order["status"] == "Отменён":
            rows.append([
                btn("↩️ Клиент забрал", "client_received",
                    "positive", {"oid": oid})
            ])

    else:
        if order["status"] == "Назначен":
            rows.append([
                btn("🚗 Забрать заказ", "take_order",
                    "primary", {"oid": oid})
            ])
        elif order["status"] == "В пути":
            rows.append([
                btn("🚩 Я на точке", "arrived",
                    "primary", {"oid": oid})
            ])

        if order["status"] in ("На точке", "Отменён"):
            rows.append([
                btn("✅ Клиент забрал", "client_received",
                    "positive", {"oid": oid})
            ])

    rows.append([btn("🏠 Меню", "menu")])
    return kb(rows, True)


def show_order(peer, uid, oid):
    order = get_order(oid)
    if not order:
        send(peer, "Заказ не найден.", uid)
        return

    manager = uid in MANAGER_IDS
    if not manager and order["courier_id"] != uid:
        send(peer, "Нет доступа к заказу.", uid)
        return

    text = (
        f"📦 Заказ №{order['order_number']}\n"
        f"ID: {order['id']}\n"
        f"Курьер: {order['courier_id']}\n"
        f"Статус: {order['status']}\n"
        f"Оплата: {order['payment_method'] or 'Не выбрана'}\n"
        f"Оплачено: {'Да' if order['paid'] else 'Нет'}\n"
        f"Создан: {order['created_at']}"
    )

    if order["cancel_reason"]:
        text += f"\nПричина отмены: {order['cancel_reason']}"

    send(peer, text, uid, order_buttons(order, manager))


def list_orders(peer, uid, manager=False):
    with db_connect() as db:
        if manager:
            orders = db.execute(
                "SELECT * FROM orders ORDER BY id DESC LIMIT 10"
            ).fetchall()
        else:
            orders = db.execute(
                "SELECT * FROM orders WHERE courier_id=? "
                "ORDER BY id DESC LIMIT 10", (uid,)
            ).fetchall()

    if not orders:
        send(peer, "Заказов пока нет.", uid)
        return

    rows = []
    for order in orders:
        rows.append([
            btn(
                f"№{order['order_number']} · {order['status']}",
                "open_order", extra={"oid": order["id"]}
            )
        ])

    rows.append([btn("🏠 Меню", "menu")])
    send(peer, "📋 Выбери заказ:", uid, kb(rows, True))


# ================= MILEAGE =================

def mileage_start(uid, peer):
    with db_connect() as db:
        active = db.execute("""
            SELECT id FROM mileage
            WHERE courier_id=? AND status='Открыта'
        """, (uid,)).fetchone()

    if active:
        set_state(uid, peer, "mileage_end", {"mid": active["id"]})
        send(peer, "Введи конечный пробег одометра.", uid)
    else:
        set_state(uid, peer, "mileage_start")
        send(peer, "Введи начальный пробег одометра в километрах.", uid)


def mileage_end(uid, peer, mid, end):
    with db_connect() as db:
        row = db.execute(
            "SELECT * FROM mileage WHERE id=? AND courier_id=?",
            (mid, uid)
        ).fetchone()

        if not row:
            send(peer, "Запись не найдена.", uid)
            return

        if end < row["start_km"]:
            send(peer, "Конечный пробег меньше начального. Повтори ввод.", uid)
            return

        distance = end - row["start_km"]
        db.execute("""
            UPDATE mileage SET end_km=?, status='Закрыта'
            WHERE id=?
        """, (end, mid))

    send(
        peer,
        f"✅ Смена закрыта.\n"
        f"Начало: {row['start_km']} км\n"
        f"Конец: {end} км\n"
        f"Пробег: {distance:.1f} км\n"
        f"Начисление по 8 ₽/км: {distance * 8:.2f} ₽",
        uid
    )

    notify_managers(
        f"⛽ Курьер {uid}: {distance:.1f} км, "
        f"начисление {distance * 8:.2f} ₽."
    )


# ================= REPORTS =================

def report():
    with db_connect() as db:
        total = db.execute(
            "SELECT COUNT(*) n FROM orders"
        ).fetchone()["n"]

        active = db.execute("""
            SELECT COUNT(*) n FROM orders
            WHERE status NOT IN ('Завершён', 'Отменён')
        """).fetchone()["n"]

        done = db.execute("""
            SELECT COUNT(*) n FROM orders WHERE status='Завершён'
        """).fetchone()["n"]

        cancelled = db.execute("""
            SELECT COUNT(*) n FROM orders WHERE status='Отменён'
        """).fetchone()["n"]

        paid = db.execute(
            "SELECT COUNT(*) n FROM orders WHERE paid=1"
        ).fetchone()["n"]

        km = db.execute("""
            SELECT COALESCE(SUM(end_km-start_km), 0) km
            FROM mileage WHERE status='Закрыта'
        """).fetchone()["km"]

    return (
        "📊 ОТЧЁТЫ\n\n"
        f"Всего заказов: {total}\n"
        f"Активных: {active}\n"
        f"Завершено: {done}\n"
        f"Отменено: {cancelled}\n"
        f"Оплачено: {paid}\n"
        f"Общий пробег: {km:.1f} км\n"
        f"Начисление: {km * 8:.2f} ₽"
    )


# ================= MESSAGE HANDLER =================

def handle_message(message):
    uid = message.get("from_id")
    peer = message.get("peer_id")
    text = (message.get("text") or "").strip()
    command = get_command(message)
    payload = get_payload(message)
    attachment = get_photo_attachment(message)

    if not uid or not peer:
        return

    manager = uid in MANAGER_IDS
    courier = uid in COURIER_IDS

    print("USER:", uid, "COMMAND:", command, "TEXT:", text)

    if command == "id":
        send(peer, f"Твой VK ID: {uid}", uid)
        return

    if command == "menu":
        clear_state(uid)
        send(peer, "Главное меню. Выбери раздел.", uid)
        return

    if command == "cancel_flow":
        clear_state(uid)
        send(peer, "❌ Действие отменено.", uid)
        return

    if not manager and not courier:
        send(peer, "⛔ У тебя нет доступа к боту.", uid)
        return

    state = get_state(uid)

    # ---------- TEXT INPUT ----------

    if state:
        current = state["state"]
        data = state["data"]

        if current == "order_number" and manager:
            if not text or len(text) > 50:
                send(peer, "Введи корректный номер заказа.", uid)
                return

            if not COURIER_IDS:
                clear_state(uid)
                send(peer, "Список курьеров пуст.", uid)
                return

            set_state(uid, peer, "choose_courier", {"number": text})
            ids = sorted(COURIER_IDS)
            rows = []

            for i in range(0, len(ids), 2):
                rows.append([
                    btn(f"Курьер {cid}", "assign_courier",
                        "primary", {"cid": cid})
                    for cid in ids[i:i+2]
                ])

            rows.append([btn("❌ Отмена", "cancel_flow", "negative")])
            send(peer, f"Заказ №{text}. Выбери курьера:", uid,
                 kb(rows, True))
            return

        if current == "choose_courier" and manager and command != "assign_courier":
            send(peer, "Выбери курьера кнопкой выше.", uid)
            return

        if current == "cancel_reason" and manager:
            oid = data["oid"]
            order = get_order(oid)
            reason = text or "Не указана"

            if order:
                update_order(oid, status="Отменён", cancel_reason=reason)
                send(peer, f"❌ Заказ №{order['order_number']} отменён.", uid)
                send(
                    order["courier_id"],
                    f"❌ Заказ №{order['order_number']} отменён.\nПричина: {reason}",
                    order["courier_id"]
                )
                notify_managers(
                    f"❌ Заказ №{order['order_number']} отменён. Причина: {reason}"
                )

            clear_state(uid)
            return

        if current == "payment_choice" and command not in ("pay_cash", "pay_qr"):
            send(peer, "Выбери наличные или QR кнопкой.", uid)
            return

        if current == "payment_receipt" and command not in (
            "skip_receipt", "confirm_paid", "not_paid"
        ):
            if attachment:
                update_order(data["oid"], receipt=attachment)
                send(peer, "📸 Чек получен.", uid)
            else:
                send(peer, "Пришли фотографию чека или нажми «Пропустить».", uid,
                     kb([
                         [btn("Пропустить", "skip_receipt")],
                         [btn("❌ Отмена", "cancel_flow", "negative")]
                     ], True))
            return

        if current == "mileage_start":
            try:
                km = float(text.replace(",", "."))
                if km < 0:
                    raise ValueError()
            except ValueError:
                send(peer, "Введи пробег числом.", uid)
                return

            with db_connect() as db:
                cur = db.execute("""
                    INSERT INTO mileage(courier_id, start_km, date)
                    VALUES (?, ?, ?)
                """, (uid, km, datetime.now().strftime("%d.%m.%Y")))
                mid = cur.lastrowid

            clear_state(uid)
            send(peer, f"✅ Начальный пробег записан: {km} км.", uid)
            notify_managers(f"⛽ Курьер {uid} начал смену. Одометр: {km} км.")
            return

        if current == "mileage_end":
            try:
                end = float(text.replace(",", "."))
                if end < 0:
                    raise ValueError()
            except ValueError:
                send(peer, "Введи пробег числом.", uid)
                return

            mileage_end(uid, peer, data["mid"], end)
            clear_state(uid)
            return

        if current in ("qr_upload", "schedule_upload") and manager:
            if not attachment:
                send(peer, "Пришли фотографию или документ.", uid)
                return

            name = "qr" if current == "qr_upload" else "schedule"
            save_setting(name, attachment)
            save_setting(
                name + "_date",
                datetime.now().strftime("%d.%m.%Y %H:%M")
            )
            clear_state(uid)
            send(peer, "✅ Файл сохранён.", uid)
            return

        if current == "reassign" and manager and command != "reassign_to":
            send(peer, "Выбери нового курьера кнопкой.", uid)
            return

    # ---------- MANAGER ----------

    if command == "create_order" and manager:
        set_state(uid, peer, "order_number")
        send(peer, "➕ Введи номер нового заказа.", uid)
        return

    if command == "assign_courier" and manager:
        if not state or state["state"] != "choose_courier":
            send(peer, "Сначала создай заказ заново.", uid)
            return

        try:
            cid = int(payload.get("cid"))
        except (TypeError, ValueError):
            send(peer, "Некорректный курьер.", uid)
            return

        if cid not in COURIER_IDS:
            send(peer, "Курьер не найден.", uid)
            return

        number = state["data"]["number"]
        oid = create_order(number, cid, uid, peer)
        clear_state(uid)

        send(peer, f"✅ Заказ №{number} назначен курьеру {cid}.", uid)
        send(
            cid,
            f"📦 Тебе назначен новый заказ №{number}!",
            cid,
            kb([[btn("📦 Открыть заказ", "open_order", extra={"oid": oid})]], True)
        )
        return

    if command == "all_orders" and manager:
        list_orders(peer, uid, True)
        return

    if command == "reports" and manager:
        send(peer, report(), uid)
        return

    if command == "upload_qr" and manager:
        set_state(uid, peer, "qr_upload")
        send(peer, "💳 Пришли фотографию общего QR-кода.", uid)
        return

    if command == "upload_schedule" and manager:
        set_state(uid, peer, "schedule_upload")
        send(peer, "📅 Пришли фотографию графика смен.", uid)
        return

    if command == "reassign" and manager:
        oid = int(payload.get("oid", 0))
        order = get_order(oid)
        if not order:
            send(peer, "Заказ не найден.", uid)
            return

        set_state(uid, peer, "reassign", {"oid": oid})
        ids = sorted(COURIER_IDS)
        rows = []

        for i in range(0, len(ids), 2):
            rows.append([
                btn(f"Курьер {cid}", "reassign_to",
                    extra={"cid": cid})
                for cid in ids[i:i+2]
            ])

        rows.append([btn("❌ Отмена", "cancel_flow", "negative")])
        send(peer, "Выбери нового курьера:", uid, kb(rows, True))
        return

    if command == "reassign_to" and manager:
        if not state or state["state"] != "reassign":
            send(peer, "Сначала выбери заказ.", uid)
            return

        cid = int(payload.get("cid", 0))
        oid = state["data"]["oid"]

        if cid not in COURIER_IDS:
            send(peer, "Курьер не найден.", uid)
            return

        old = get_order(oid)
        update_order(oid, courier_id=cid, status="Назначен")
        clear_state(uid)

        send(peer, "✅ Заказ переназначен.", uid)
        send(
            old["courier_id"],
            f"Заказ №{old['order_number']} переназначен.",
            old["courier_id"]
        )
        send(cid, f"📦 Тебе назначен заказ №{old['order_number']}.", cid)
        return

    if command == "cancel_order" and manager:
        oid = int(payload.get("oid", 0))
        order = get_order(oid)

        if not order:
            send(peer, "Заказ не найден.", uid)
            return

        set_state(uid, peer, "cancel_reason", {"oid": oid})
        send(peer, f"Напиши причину отмены заказа №{order['order_number']}.", uid)
        return

    # ---------- COURIER ----------

    if command == "orders" and courier:
        list_orders(peer, uid)
        return

    if command == "open_order":
        show_order(peer, uid, int(payload.get("oid", 0)))
        return

    if command == "drive" and courier:
        notify_managers(f"🚗 Курьер {uid}: еду.")
        send(peer, "🚗 Статус изменён: ты едешь.", uid)
        return

    if command == "point" and courier:
        notify_managers(f"🚩 Курьер {uid}: на точке.")
        send(peer, "🚩 Отметка принята.", uid)
        return

    if command == "take_order" and courier:
        oid = int(payload.get("oid", 0))
        order = get_order(oid)

        if order and order["courier_id"] == uid and order["status"] == "Назначен":
            update_order(oid, status="В пути")
            send(peer, "🚗 Ты забрал заказ и едешь.", uid)
            notify_managers(f"🚗 Курьер {uid} забрал заказ №{order['order_number']}.")
        return

    if command == "arrived" and courier:
        oid = int(payload.get("oid", 0))
        order = get_order(oid)

        if order and order["courier_id"] == uid and order["status"] == "В пути":
            update_order(oid, status="На точке")
            send(peer, "🚩 Ты на точке.", uid)
            notify_managers(f"🚩 Курьер {uid} на точке по заказу №{order['order_number']}.")
        return

    if command == "client_received" and (courier or manager):
        oid = int(payload.get("oid", 0))
        order = get_order(oid)

        if not order or (courier and order["courier_id"] != uid):
            send(peer, "Нет доступа к заказу.", uid)
            return

        if order["status"] == "Завершён":
            send(peer, "Заказ уже завершён.", uid)
            return

        set_state(uid, peer, "payment_choice", {"oid": oid})
        send(
            peer,
            "Выбери способ оплаты:",
            uid,
            kb([
                [
                    btn("💵 Наличные", "pay_cash", "primary", {"oid": oid}),
                    btn("💳 QR", "pay_qr", "primary", {"oid": oid})
                ],
                [btn("❌ Отмена", "cancel_flow", "negative")]
            ], True)
        )
        return

    # ---------- PAYMENT ----------

    if command in ("pay_cash", "pay_qr") and (courier or manager):
        oid = int(payload.get("oid", 0))
        order = get_order(oid)

        if not order or (courier and order["courier_id"] != uid):
            send(peer, "Заказ не найден.", uid)
            return

        method = "Наличные" if command == "pay_cash" else "QR"
        update_order(oid, payment_method=method, status="Ожидает оплату")
        set_state(uid, peer, "payment_receipt", {"oid": oid})

        send(
            peer,
            f"Способ оплаты: {method}.\nПришли фото чека или нажми «Пропустить».",
            uid,
            kb([
                [btn("Пропустить", "skip_receipt")],
                [btn("❌ Отмена", "cancel_flow", "negative")]
            ], True)
        )
        return

    if command == "skip_receipt":
        if not state or state["state"] != "payment_receipt":
            send(peer, "Нет активной оплаты.", uid)
            return

        oid = state["data"]["oid"]
        clear_state(uid)
        send(
            peer,
            "Подтверди оплату:",
            uid,
            kb([
                [btn("✅ Оплачено", "confirm_paid", "positive", {"oid": oid})],
                [btn("❌ Не оплачено", "not_paid", "negative", {"oid": oid})]
            ], True)
        )
        return

    if command in ("confirm_paid", "not_paid") and (courier or manager):
        oid = int(payload.get("oid", 0))
        order = get_order(oid)

        if not order or (courier and order["courier_id"] != uid):
            send(peer, "Нет доступа к заказу.", uid)
            return

        clear_state(uid)

        if command == "confirm_paid":
            update_order(
                oid,
                paid=1,
                status="Завершён",
                completed_at=datetime.now().strftime("%d.%m.%Y %H:%M")
            )
            send(peer, f"✅ Заказ №{order['order_number']} завершён.", uid)
            notify_managers(
                f"✅ Заказ №{order['order_number']} оплачен.\n"
                f"Курьер: {order['courier_id']}\n"
                f"Способ: {order['payment_method']}"
            )
        else:
            update_order(oid, paid=0, status="Ожидает оплату")
            send(peer, "⚠️ Оплата не получена. Заказ открыт.", uid)
            notify_managers(
                f"⚠️ Заказ №{order['order_number']} ожидает оплату.\n"
                f"Курьер: {order['courier_id']}"
            )
        return

    # ---------- QR / SCHEDULE ----------

    if command == "show_qr" and courier:
        value = get_setting("qr")
        if value:
            send(peer, "💳 Общий QR-код:", uid, attachment=value)
        else:
            send(peer, "QR-код пока не загружен.", uid)
        return

    if command == "my_schedule" and courier:
        value = get_setting("schedule")
        if value:
            date = get_setting("schedule_date") or ""
            send(peer, f"📅 График смен. Обновлён: {date}",
                 uid, attachment=value)
        else:
            send(peer, "График пока не загружен.", uid)
        return

    if command == "mileage" and courier:
        mileage_start(uid, peer)
        return

    send(peer, "Выбери действие в меню.", uid)


# ================= CALLBACK =================

@app.route("/", methods=["GET"])
def home():
    return "VK delivery bot is running"


@app.route("/callback", methods=["POST"])
def callback():
    data = request.get_json(silent=True) or {}
    event = data.get("type")

    print("CALLBACK EVENT:", event)

    if event == "confirmation":
        return VK_CONFIRMATION or "Confirmation code is missing"

    if data.get("secret") != VK_SECRET:
        print("INVALID CALLBACK SECRET")
        return "Invalid secret", 403

    if event == "message_new":
        message = data.get("object", {}).get("message", {})
        handle_message(message)

    return "ok"


init_db()

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000))
    )
