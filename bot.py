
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
    int(x.strip())
    for x in os.getenv("MANAGER_IDS", "").split(",")
    if x.strip().isdigit()
}

COURIER_IDS = {
    int(x.strip())
    for x in os.getenv("COURIER_IDS", "").split(",")
    if x.strip().isdigit()
}


# ---------------- DATABASE ----------------

def init_db():
    with sqlite3.connect(DB_NAME) as db:

        db.execute("""
            CREATE TABLE IF NOT EXISTS couriers (
                user_id INTEGER PRIMARY KEY,
                status TEXT DEFAULT 'Свободен'
            )
        """)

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
                order_number TEXT
            )
        """)


def set_state(user_id, peer_id, state, order_number=None):
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            INSERT INTO user_states
            (user_id, peer_id, state, order_number)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id)
            DO UPDATE SET
                peer_id = excluded.peer_id,
                state = excluded.state,
                order_number = excluded.order_number
        """, (user_id, peer_id, state, order_number))


def get_state(user_id):
    with sqlite3.connect(DB_NAME) as db:
        return db.execute("""
            SELECT peer_id, state, order_number
            FROM user_states
            WHERE user_id = ?
        """, (user_id,)).fetchone()


def clear_state(user_id):
    with sqlite3.connect(DB_NAME) as db:
        db.execute(
            "DELETE FROM user_states WHERE user_id = ?",
            (user_id,)
        )


# ---------------- KEYBOARDS ----------------

def make_button(label, command, color="secondary", extra=None):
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


def make_keyboard(user_id):
    buttons = []

    if user_id in MANAGER_IDS:
        buttons.extend([
            [
                make_button("➕ Создать заказ", "create_order", "positive"),
                make_button("📋 Все заказы", "all_orders")
            ],
            [
                make_button("📅 График смен", "schedule"),
                make_button("💳 Обновить QR-код", "update_qr")
            ],
            [
                make_button("📊 Отчёты", "reports")
            ]
        ])

    if user_id in COURIER_IDS:
        buttons.extend([
            [
                make_button("🚩 Я на точке", "point", "primary"),
                make_button("🚗 Еду", "drive", "primary")
            ],
            [
                make_button("📦 Мои заказы", "orders"),
                make_button("💳 QR-код оплаты", "show_qr")
            ],
            [
                make_button("⛽ Пробег и бензин", "mileage"),
                make_button("📅 Мой график", "my_schedule")
            ],
            [
                make_button("🌐 Общий график", "all_schedule")
            ]
        ])

    buttons.append([
        make_button("🆔 Мой ID", "id")
    ])

    return json.dumps({
        "one_time": False,
        "inline": False,
        "buttons": buttons
    }, ensure_ascii=False)


def make_courier_keyboard():
    buttons = []
    courier_ids = sorted(COURIER_IDS)

    for i in range(0, len(courier_ids), 2):
        row = []

        for courier_id in courier_ids[i:i + 2]:
            row.append(
                make_button(
                    f"Курьер {courier_id}",
                    "assign_courier",
                    "primary",
                    {"courier_id": courier_id}
                )
            )

        buttons.append(row)

    buttons.append([
        make_button("❌ Отмена", "cancel_flow", "negative")
    ])

    return json.dumps({
        "one_time": True,
        "inline": False,
        "buttons": buttons
    }, ensure_ascii=False)


# ---------------- VK MESSAGES ----------------

def send_message(peer_id, message, user_id, keyboard=None):
    if not VK_TOKEN:
        print("ERROR: VK_TOKEN is not set")
        return False

    if keyboard is None:
        keyboard = make_keyboard(user_id)

    try:
        response = requests.post(
            "https://api.vk.com/method/messages.send",
            data={
                "access_token": VK_TOKEN,
                "v": VK_API_VERSION,
                "peer_id": peer_id,
                "random_id": random.randint(1, 2147483647),
                "message": message,
                "keyboard": keyboard
            },
            timeout=15
        )

        print("VK SEND STATUS:", response.status_code)
        print("VK SEND RESPONSE:", response.text)

        result = response.json()

        if "error" in result:
            return False

        return True

    except Exception as error:
        print("SEND ERROR:", repr(error))
        return False


# ---------------- COMMANDS ----------------

def get_payload(message):
    payload = message.get("payload")

    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}

    if isinstance(payload, dict):
        return payload

    return {}


def get_command(message):
    payload = get_payload(message)

    if payload.get("command"):
        return payload["command"]

    text = (message.get("text") or "").strip().lower()

    commands = {
        "/id": "id",
        "мой id": "id",
        "меню": "menu",
        "тест": "menu",

        "🚩 я на точке": "point",
        "я на точке": "point",

        "🚗 еду": "drive",
        "еду": "drive",

        "📦 мои заказы": "orders",
        "мои заказы": "orders",

        "➕ создать заказ": "create_order",
        "📋 все заказы": "all_orders",

        "📅 график смен": "schedule",
        "💳 обновить qr-код": "update_qr",
        "📊 отчёты": "reports",

        "💳 qr-код оплаты": "show_qr",
        "⛽ пробег и бензин": "mileage",
        "📅 мой график": "my_schedule",
        "🌐 общий график": "all_schedule",

        "отмена": "cancel_flow"
    }

    return commands.get(text)


# ---------------- COURIER STATUS ----------------

def set_status(user_id, status):
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            INSERT INTO couriers (user_id, status)
            VALUES (?, ?)
            ON CONFLICT(user_id)
            DO UPDATE SET status = excluded.status
        """, (user_id, status))


# ---------------- ORDER FUNCTIONS ----------------

def create_order(order_number, courier_id, manager_id, peer_id):
    created_at = datetime.now().strftime("%d.%m.%Y %H:%M")

    with sqlite3.connect(DB_NAME) as db:
        cursor = db.execute("""
            INSERT INTO orders
            (order_number, courier_id, created_by, peer_id,
             status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            order_number,
            courier_id,
            manager_id,
            peer_id,
            "Назначен",
            created_at
        ))

        return cursor.lastrowid


def get_courier_orders(courier_id):
    with sqlite3.connect(DB_NAME) as db:
        return db.execute("""
            SELECT id, order_number, status, created_at
            FROM orders
            WHERE courier_id = ?
            AND status != 'Отменён'
            ORDER BY id DESC
            LIMIT 30
        """, (courier_id,)).fetchall()


def get_all_orders():
    with sqlite3.connect(DB_NAME) as db:
        return db.execute("""
            SELECT id, order_number, courier_id, status, created_at
            FROM orders
            ORDER BY id DESC
            LIMIT 30
        """).fetchall()


# ---------------- MESSAGE HANDLER ----------------

def handle_message(message):
    peer_id = message.get("peer_id")
    user_id = message.get("from_id")

    print("MESSAGE RECEIVED:", message)

    if not peer_id or not user_id:
        print("ERROR: peer_id or from_id is missing")
        return

    command = get_command(message)
    payload = get_payload(message)

    is_manager = user_id in MANAGER_IDS
    is_courier = user_id in COURIER_IDS

    print(
        "USER:", user_id,
        "COMMAND:", command,
        "MANAGER:", is_manager,
        "COURIER:", is_courier
    )

    state_data = get_state(user_id)

    # Отмена текущего действия
    if command == "cancel_flow":
        clear_state(user_id)
        send_message(peer_id, "❌ Действие отменено.", user_id)
        return

    # Показать ID
    if command == "id":
        send_message(
            peer_id,
            f"Твой VK ID: {user_id}",
            user_id
        )
        return

    # Главное меню
    if command == "menu":
        send_message(
            peer_id,
            "Привет! Бот работает. Выбери нужный раздел.",
            user_id
        )
        return

    if not is_manager and not is_courier:
        send_message(
            peer_id,
            "⛔ У тебя пока нет доступа к боту.",
            user_id
        )
        return

    # Менеджер вводит номер заказа
    if (
        is_manager
        and state_data
        and state_data[1] == "awaiting_order_number"
        and not command
    ):
        order_number = (message.get("text") or "").strip()

        if not order_number or len(order_number) > 50:
            send_message(
                peer_id,
                "Введи корректный номер заказа (до 50 символов).",
                user_id
            )
            return

        set_state(
            user_id,
            peer_id,
            "choosing_courier",
            order_number
        )

        if not COURIER_IDS:
            clear_state(user_id)
            send_message(
                peer_id,
                "❌ Список курьеров пока пуст. Добавь VK ID курьеров в COURIER_IDS в Render.",
                user_id
            )
            return

        send_message(
            peer_id,
            f"Заказ №{order_number}\n\nВыбери курьера:",
            user_id,
            make_courier_keyboard()
        )
        return

    # Менеджер назначает курьера
    if command == "assign_courier" and is_manager:
        if not state_data or state_data[1] != "choosing_courier":
            send_message(
                peer_id,
                "Сначала создай заказ заново.",
                user_id
            )
            return

        courier_id = payload.get("courier_id")

        try:
            courier_id = int(courier_id)
        except (TypeError, ValueError):
            send_message(peer_id, "Некорректный курьер.", user_id)
            return

        if courier_id not in COURIER_IDS:
            send_message(peer_id, "Этого курьера нет в списке.", user_id)
            return

        order_number = state_data[2]
        order_id = create_order(
            order_number,
            courier_id,
            user_id,
            peer_id
        )

        clear_state(user_id)

        confirmation = (
            f"✅ Заказ №{order_number} создан!\n"
            f"Номер записи: {order_id}\n"
            f"Назначен курьеру: {courier_id}"
        )

        send_message(peer_id, confirmation, user_id)

        # Уведомление в личные сообщения курьеру
        notification = (
            f"📦 Тебе назначен новый заказ!\n\n"
            f"Номер заказа: {order_number}\n"
            f"Статус: Назначен"
        )

        send_message(courier_id, notification, courier_id)

        return

    # Начать создание заказа
    if command == "create_order" and is_manager:
        set_state(
            user_id,
            peer_id,
            "awaiting_order_number"
        )

        send_message(
            peer_id,
            "➕ Создание заказа\n\nВведи номер заказа:",
            user_id
        )
        return

    # Все заказы для менеджера
    if command == "all_orders" and is_manager:
        orders = get_all_orders()

        if not orders:
            answer = "📋 Заказов пока нет."
        else:
            lines = ["📋 Последние заказы:\n"]

            for order in orders:
                lines.append(
                    f"№{order[0]} — заказ {order[1]}\n"
                    f"Курьер: {order[2]}\n"
                    f"Статус: {order[3]}\n"
                    f"Создан: {order[4]}\n"
                )

            answer = "\n".join(lines)

        send_message(peer_id, answer, user_id)
        return

    # Заказы конкретного курьера
    if command == "orders" and is_courier:
        orders = get_courier_orders(user_id)

        if not orders:
            answer = "📦 У тебя пока нет назначенных заказов."
        else:
            lines = ["📦 Твои заказы:\n"]

            for order in orders:
                lines.append(
                    f"№{order[0]} — заказ {order[1]}\n"
                    f"Статус: {order[2]}\n"
                    f"Создан: {order[3]}\n"
                )

            answer = "\n".join(lines)

        send_message(peer_id, answer, user_id)
        return

    # Статусы курьера
    if command == "point" and is_courier:
        set_status(user_id, "На точке")
        send_message(peer_id, "🚩 Отметка принята! Ты на точке.", user_id)
        return

    if command == "drive" and is_courier:
        set_status(user_id, "Еду")
        send_message(peer_id, "🚗 Статус изменён: ты едешь.", user_id)
        return

    # Остальные разделы пока будут добавлены позже
    placeholders = {
        "schedule": "📅 Загрузку графика смен добавим следующим этапом.",
        "update_qr": "💳 Загрузку общего QR-кода добавим следующим этапом.",
        "reports": "📊 Отчёты добавим следующим этапом.",
        "show_qr": "💳 Общий QR-код пока не загружен.",
        "mileage": "⛽ Учёт пробега добавим следующим этапом.",
        "my_schedule": "📅 Твой график пока не загружен.",
        "all_schedule": "🌐 Общий график пока не опубликован."
    }

    if command in placeholders:
        send_message(peer_id, placeholders[command], user_id)
        return

    send_message(
        peer_id,
        "Выбери доступный раздел в меню.",
        user_id
    )


# ---------------- CALLBACK API ----------------

@app.route("/", methods=["GET"])
def home():
    return "VK bot is running"


@app.route("/callback", methods=["POST"])
def callback():
    data = request.get_json(silent=True) or {}

    safe_data = dict(data)

    if "secret" in safe_data:
        safe_data["secret"] = "СКРЫТО"

    print("CALLBACK DATA:", safe_data)

    event_type = data.get("type")

    if event_type == "confirmation":
        print("CONFIRMATION REQUEST")
        return VK_CONFIRMATION or "Confirmation code is missing"

    if data.get("secret") != VK_SECRET:
        print("ERROR: INVALID CALLBACK SECRET")
        return "Invalid secret", 403

    if event_type == "message_new":
        message = data.get("object", {}).get("message", {})
        handle_message(message)

    else:
        print("OTHER EVENT:", event_type)

    return "ok"


init_db()


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 10000))
    )
