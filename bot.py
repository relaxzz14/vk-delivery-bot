
import os
import json
import sqlite3
import requests

from flask import Flask, request

app = Flask(__name__)

VK_TOKEN = os.getenv("VK_TOKEN", "")
VK_SECRET = os.getenv("VK_SECRET", "")
VK_CONFIRMATION = os.getenv("VK_CONFIRMATION", "")
VK_API_VERSION = "5.199"

DB_NAME = "delivery.db"


def init_db():
    with sqlite3.connect(DB_NAME) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS couriers (
                user_id INTEGER PRIMARY KEY,
                name TEXT,
                status TEXT DEFAULT 'Свободен'
            )
        """)


def vk_call(method, params):
    params["access_token"] = VK_TOKEN
    params["v"] = VK_API_VERSION

    response = requests.post(
        f"https://api.vk.com/method/{method}",
        data=params,
        timeout=20
    )
    data = response.json()

    if "error" in data:
        print("VK error:", data["error"])
        return None

    return data.get("response")


def get_keyboard():
    keyboard = {
        "one_time": False,
        "buttons": [
            [
                {
                    "action": {
                        "type": "text",
                        "label": "🚩 Я на точке",
                        "payload": json.dumps({"cmd": "point"})
                    },
                    "color": "positive"
                }
            ],
            [
                {
                    "action": {
                        "type": "text",
                        "label": "🚗 Еду",
                        "payload": json.dumps({"cmd": "drive"})
                    },
                    "color": "primary"
                },
                {
                    "action": {
                        "type": "text",
                        "label": "📦 Мои заказы",
                        "payload": json.dumps({"cmd": "orders"})
                    },
                    "color": "secondary"
                }
            ],
            [
                {
                    "action": {
                        "type": "text",
                        "label": "✅ Завершить заказ",
                        "payload": json.dumps({"cmd": "finish"})
                    },
                    "color": "positive"
                }
            ]
        ]
    }
    return json.dumps(keyboard, ensure_ascii=False)


def send_message(peer_id, message):
    if not VK_TOKEN:
        print("VK_TOKEN is not configured")
        return

    vk_call("messages.send", {
        "peer_id": peer_id,
        "random_id": 0,
        "message": message,
        "keyboard": get_keyboard()
    })


def handle_message(event):
    message = event.get("object", {}).get("message", {})

    peer_id = message.get("peer_id")
    user_id = message.get("from_id")
    text = (message.get("text") or "").strip()

    if not peer_id or not user_id:
        return

    if text in ["/start", "Начать", "Помощь"]:
        send_message(
            peer_id,
            "🚚 Бот доставки запущен!\n\n"
            "Выбирай действие с помощью кнопок ниже."
        )
        return

    if text == "🚩 Я на точке":
        with sqlite3.connect(DB_NAME) as db:
            db.execute(
                "INSERT INTO couriers (user_id, status) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET status = ?",
                (user_id, "На точке", "На точке")
            )
        send_message(peer_id, "🚩 Ты отмечен: на точке.")
        return

    if text == "🚗 Еду":
        with sqlite3.connect(DB_NAME) as db:
            db.execute(
                "INSERT INTO couriers (user_id, status) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET status = ?",
                (user_id, "Едет", "Едет")
            )
        send_message(peer_id, "🚗 Статус изменён: едешь.")
        return

    if text == "📦 Мои заказы":
        send_message(peer_id, "Пока у тебя нет назначенных заказов.")
        return

    if text == "✅ Завершить заказ":
        send_message(
            peer_id,
            "Функцию завершения заказа подключим на следующем этапе."
        )
        return

    send_message(
        peer_id,
        "Не понял команду. Нажми одну из кнопок меню."
    )


@app.route("/", methods=["GET"])
def home():
    return "VK Delivery Bot is running!"


@app.route("/callback", methods=["POST"])
def callback():
    event = request.get_json(silent=True) or {}

    if VK_SECRET and event.get("secret") != VK_SECRET:
        return "Invalid secret", 403

    event_type = event.get("type")

    if event_type == "confirmation":
        return VK_CONFIRMATION

    if event_type == "message_new":
        handle_message(event)

    return "ok"


init_db()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 10000)))
