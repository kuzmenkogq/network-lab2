import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET

import requests
from flask import Flask, Response, jsonify, request

app = Flask(__name__)
app.json.ensure_ascii = False

BASE_DIR = Path(__file__).resolve().parent
MESSAGES_FILE = BASE_DIR / "messages.txt"
DB_FILE = BASE_DIR / "messages.db"

NBU_URL = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange"
STATIC_RATE = 41.5


@app.route("/", methods=["GET"])
def hello_world():
    return "Hello World!"


def get_nbu_rate(on_date, valcode="USD"):
    params = {"valcode": valcode, "date": on_date.strftime("%Y%m%d"), "json": ""}
    response = requests.get(NBU_URL, params=params, timeout=10)
    response.raise_for_status()
    data = response.json()
    if not data:
        raise ValueError(f"НБУ не повернув курс {valcode} на {on_date:%d.%m.%Y}")
    item = data[0]
    return {"currency": item["cc"], "rate": item["rate"], "date": item["exchangedate"]}


def make_currency_response(currency, rate, rate_date):
    content_type = request.headers.get("Content-Type", "")

    if "application/json" in content_type:
        body = {"currency": currency, "rate": rate}
        if rate_date:
            body["date"] = rate_date
        return jsonify(body)

    if "application/xml" in content_type:
        root = ET.Element("exchange")
        ET.SubElement(root, "currency").text = currency
        ET.SubElement(root, "rate").text = str(rate)
        if rate_date:
            ET.SubElement(root, "date").text = rate_date
        xml = ET.tostring(root, encoding="unicode", xml_declaration=True)
        return Response(xml, mimetype="application/xml")

    text = f"{currency} - {str(rate).replace('.', ',')}"
    if rate_date:
        text += f" ({rate_date})"
    return Response(text, mimetype="text/plain")


@app.route("/currency", methods=["GET"])
def currency():
    key = request.args.get("key")
    if key is not None:
        app.logger.info("key=%s", key)

    if "today" in request.args:
        rate_day = date.today()
    elif "yesterday" in request.args:
        rate_day = date.today() - timedelta(days=1)
    else:
        return make_currency_response("USD", STATIC_RATE, None)

    try:
        info = get_nbu_rate(rate_day)
    except (requests.RequestException, ValueError, KeyError) as e:
        return Response(f"Помилка отримання курсу від НБУ: {e}", status=502,
                        mimetype="text/plain")

    return make_currency_response(info["currency"], info["rate"], info["date"])


def init_db():
    with sqlite3.connect(DB_FILE) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS messages (
                   id         INTEGER PRIMARY KEY AUTOINCREMENT,
                   text       TEXT NOT NULL,
                   created_at TEXT NOT NULL
               )"""
        )


def save_to_file(text, created_at):
    with open(MESSAGES_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{created_at}] {text}\n")


def save_to_db(text, created_at):
    with sqlite3.connect(DB_FILE) as conn:
        cursor = conn.execute(
            "INSERT INTO messages (text, created_at) VALUES (?, ?)",
            (text, created_at),
        )
        return cursor.lastrowid


@app.route("/messages", methods=["POST"])
def create_message():
    text = request.get_data(as_text=True).strip()
    if not text:
        return Response("Тіло запиту порожнє", status=400, mimetype="text/plain")

    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_to_file(text, created_at)
    message_id = save_to_db(text, created_at)

    return jsonify({
        "status": "saved",
        "id": message_id,
        "text": text,
        "created_at": created_at,
        "file": MESSAGES_FILE.name,
        "database": DB_FILE.name,
    }), 201


@app.route("/messages", methods=["GET"])
def list_messages():
    with sqlite3.connect(DB_FILE) as conn:
        rows = conn.execute(
            "SELECT id, text, created_at FROM messages ORDER BY id"
        ).fetchall()
    return jsonify([{"id": r[0], "text": r[1], "created_at": r[2]} for r in rows])


init_db()

if __name__ == "__main__":
    app.run(port=8000, debug=True)
