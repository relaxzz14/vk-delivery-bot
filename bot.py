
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


def init_db():
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS couriers (
                user_id INTEGER PRIMARY KEY,
                status TEXT DEFAULT 'Свободен'
            )
        """)


def make_keyboard():
    buttons = [
        [
            {"action": {"type": "text", "label": "🚩 Я на точке",
                        "payload": json.dumps({"command": "point"})},
             "color": "primary"},
            {"action": {"type": "text", "label": "🚗 Еду",
                        "payload": json.dumps({"command": "drive"})},
             "color": "primary"}
        ],
        [
            {"action": {"type": "text", "label": "📦 Мои заказы",
                        "payload": json.dumps({"command": "orders"})},
             "color": "secondary"},
            {"action": {"type": "text", "label": "✅ Завершить заказ",
                        "payload": json.dumps({"command": "finish"})},
             "color": "positive"}
        ]
    ]

    return json.dumps({
        "one_time": False,
        "inline": False,
        "buttons": buttons
    }, ensure_ascii=False)


def send_message(peer_id, message):
    if not VK_TOKEN:
        print("Ошибка: VK_TOKEN не задан")
        return

    try:
        requests.post(
            "https://api.vk.com/method/messages.send",
            data={
                "access_token": VK_TOKEN,
                "v": VK_API_VERSION,
                "peer_id": peer_id,
                "random_id": 0,
                "message": message,
                "keyboard": make_keyboard()
            },
            timeout=15
        )
    except Exception as error:
        print("Ошибка отправки сообщения:", error)


def get_command(message):
    payload = message.get("payload")

    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except Exception:
            payload = {}

    if isinstance(payload, dict):
        command = payload.get("command")
        if command:
            return command

    text = (message.get("text") or "").strip().lower()

    commands = {
        "/id": "id",
        "мой id": "id",
        "мой айди": "id",
        "🚩 я на точке": "point",
        "я на точке": "point",
        "🚗 еду": "drive",
        "еду": "drive",
        "📦 мои заказы": "orders",
        "мои заказы": "orders",
        "✅ завершить заказ": "finish",
        "завершить заказ": "finish"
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


def get_status(user_id):
    with sqlite3.connect(DB_NAME) as db:
        result = db.execute(
            "SELECT status FROM couriers WHERE user_id = ?",
            (user_id,)
        ).fetchone()

    return result[0] if result else "Свободен"


def handle_message(message):
    peer_id = message.get("peer_id")
    user_id = message.get("from_id")

    if not peer_id or not user_id:
        return

    command = get_command(message)

    if command == "id":
        answer = f"Твой VK ID: {user_id}"

    elif command == "point":
        set_status(user_id, "На точке")
        answer = "🚩 Отметка принята! Ты на точке."

    elif command == "drive":
        set_status(user_id, "Еду")
        answer = "🚗 Статус изменён: ты едешь."

    elif command == "orders":
        answer = "📦 Твои заказы пока не назначены."

    elif command == "finish":
        set_status(user_id, "Свободен")
        answer = "✅ Заказ отмечен как завершённый. Ты свободен."

    else:
        answer = "Не совсем понял команду. Нажми одну из кнопок ниже."

    send_message(peer_id, answer)


@app.route("/", methods=["GET"])
def home():
    return "VK bot is running"


@app.route("/callback", methods=["POST"])
def callback():
    data = request.get_json(silent=True) or {}

    if data.get("secret") != VK_SECRET:
        return "Invalid secret", 403

    event_type = data.get("type")

    if event_type == "confirmation":
        return VK_CONFIRMATION or "Confirmation code is missing"

    if event_type == "message_new":
        message = data.get("object", {}).get("message", {})
        handle_message(message)

    return "ok"


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

