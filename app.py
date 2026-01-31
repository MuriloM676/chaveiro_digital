from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
from zoneinfo import ZoneInfo
from flask import Flask, g, redirect, render_template, request, url_for

app = Flask(__name__)
DATABASE = "data.sqlite3"
SAO_PAULO_TZ = ZoneInfo("America/Sao_Paulo")


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception: Exception | None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            technician_name TEXT NOT NULL,
            delivered_by TEXT NOT NULL,
            key_name TEXT NOT NULL,
            withdrawn_at TEXT NOT NULL,
            returned_at TEXT
        );
        """
    )
    db.commit()


@app.before_request
def ensure_db() -> None:
    init_db()


@app.route("/")
def index():
    db = get_db()
    active = db.execute(
        """
        SELECT * FROM withdrawals
        WHERE returned_at IS NULL
        ORDER BY withdrawn_at DESC
        """
    ).fetchall()
    history = db.execute(
        """
        SELECT * FROM withdrawals
        WHERE returned_at IS NOT NULL
        ORDER BY returned_at DESC
        LIMIT 50
        """
    ).fetchall()
    return render_template("index.html", active=active, history=history)


@app.route("/withdraw", methods=["POST"])
def withdraw():
    technician_name = request.form.get("technician_name", "").strip()
    delivered_by = request.form.get("delivered_by", "").strip()
    key_name = request.form.get("key_name", "").strip()

    if not (technician_name and delivered_by and key_name):
        return redirect(url_for("index"))

    db = get_db()
    now_sp = datetime.now(SAO_PAULO_TZ).isoformat()
    db.execute(
        """
        INSERT INTO withdrawals (technician_name, delivered_by, key_name, withdrawn_at)
        VALUES (?, ?, ?, ?)
        """,
        (technician_name, delivered_by, key_name, now_sp),
    )
    db.commit()
    return redirect(url_for("index"))


@app.route("/return/<int:withdrawal_id>", methods=["POST"])
def return_key(withdrawal_id: int):
    db = get_db()
    now_sp = datetime.now(SAO_PAULO_TZ).isoformat()
    db.execute(
        """
        UPDATE withdrawals
        SET returned_at = ?
        WHERE id = ? AND returned_at IS NULL
        """,
        (now_sp, withdrawal_id),
    )
    db.commit()
    return redirect(url_for("index"))


@app.template_filter("duration")
def duration_filter(withdrawn_at: str, returned_at: str | None = None) -> str:
    start = datetime.fromisoformat(withdrawn_at)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    start = start.astimezone(SAO_PAULO_TZ)

    if returned_at:
        end = datetime.fromisoformat(returned_at)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        end = end.astimezone(SAO_PAULO_TZ)
    else:
        end = datetime.now(SAO_PAULO_TZ)
    delta = end - start
    total_minutes = int(delta.total_seconds() // 60)
    hours = total_minutes // 60
    minutes = total_minutes % 60
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


@app.template_filter("format_datetime")
def format_datetime_filter(value: str | None) -> str:
    if not value:
        return ""
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(SAO_PAULO_TZ)
    return dt.strftime("%H:%M %d/%m/%Y")


if __name__ == "__main__":
    app.run(debug=True)
