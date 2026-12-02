
import os
import json
import sqlite3
import requests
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


def init_db():
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS couriers (
                user_id INTEGER PRIMARY KEY,
                status TEXT DEFAULT 'Свободен'
            )
        """)


def make_button(label, command, color="secondary"):
    return {
        "action": {
            "type": "text",
            "label": label,
            "payload": json.dumps(
                {"command": command},
                ensure_ascii=False
            )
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


def send_message(peer_id, message, user_id):
    if not VK_TOKEN:
        print("ERROR: VK_TOKEN is not set")
        return

    try:
        response = requests.post(
            "https://api.vk.com/method/messages.send",
            data={
                "access_token": VK_TOKEN,
                "v": VK_API_VERSION,
                "peer_id": peer_id,
                "random_id": 0,
                "message": message,
                "keyboard": make_keyboard(user_id)
            },
            timeout=15
        )

        print("VK SEND STATUS:", response.status_code)
        print("VK SEND RESPONSE:", response.text)

    except Exception as error:
        print("SEND ERROR:", repr(error))


def get_command(message):
    payload = message.get("payload")

    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}

    if isinstance(payload, dict) and payload.get("command"):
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
        "🌐 общий график": "all_schedule"
    }

    return commands.get(text)


def set_status(user_id, status):
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            INSERT INTO couriers (user_id, status)
            VALUES (?, ?)
            ON CONFLICT(user_id)
            DO UPDATE SET status = excluded.status
        """, (user_id, status))


def handle_message(message):
    peer_id = message.get("peer_id")
    user_id = message.get("from_id")

    print("MESSAGE RECEIVED:", message)

    if not peer_id or not user_id:
        print("ERROR: peer_id or from_id is missing")
        return

    command = get_command(message)

    is_manager = user_id in MANAGER_IDS
    is_courier = user_id in COURIER_IDS

    print(
        "USER:", user_id,
        "COMMAND:", command,
        "MANAGER:", is_manager,
        "COURIER:", is_courier
    )

    if command == "id":
        answer = f"Твой VK ID: {user_id}"

    elif command == "menu":
        answer = "Привет! Бот работает. Выбери нужный раздел в меню."

    elif not is_manager and not is_courier:
        answer = "⛔ У тебя пока нет доступа к боту."

    elif command == "point" and is_courier:
        set_status(user_id, "На точке")
        answer = "🚩 Отметка принята! Ты на точке."

    elif command == "drive" and is_courier:
        set_status(user_id, "Еду")
        answer = "🚗 Статус изменён: ты едешь."

    elif command == "orders" and is_courier:
        answer = "📦 Твои заказы пока не назначены."

    elif command == "create_order" and is_manager:
        answer = "➕ Создание заказов подключим следующим этапом."

    elif command == "all_orders" and is_manager:
        answer = "📋 Пока заказов нет."

    elif command == "schedule" and is_manager:
        answer = "📅 Загрузка графика подключим следующим этапом."

    elif command == "update_qr" and is_manager:
        answer = "💳 Общий QR-код пока не загружен."

    elif command == "reports" and is_manager:
        answer = "📊 Отчёты подключим следующим этапом."

    elif command == "show_qr" and is_courier:
        answer = "💳 Общий QR-код пока не загружен."

    elif command == "mileage" and is_courier:
        answer = "⛽ Учёт пробега подключим следующим этапом."

    elif command == "my_schedule" and is_courier:
        answer = "📅 Твой график пока не загружен."

    elif command == "all_schedule" and is_courier:
        answer = "🌐 Общий график пока не опубликован."

    else:
        answer = "Выбери доступный раздел в меню."

    send_message(peer_id, answer, user_id)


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
