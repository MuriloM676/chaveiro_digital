from __future__ import annotations

from datetime import datetime, timezone
import os
import sqlite3
from zoneinfo import ZoneInfo
from flask import Flask, flash, g, redirect, render_template, request, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-me")
DATABASE = os.getenv("DATABASE_PATH", "data.sqlite3")
SAO_PAULO_TZ = ZoneInfo("America/Sao_Paulo")
HIGHLIGHT_MINUTES = 120
HISTORY_PAGE_SIZE = 20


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
        CREATE INDEX IF NOT EXISTS idx_withdrawals_withdrawn_at
            ON withdrawals(withdrawn_at);
        CREATE INDEX IF NOT EXISTS idx_withdrawals_returned_at
            ON withdrawals(returned_at);
        """
    )
    db.commit()


@app.before_request
def ensure_db() -> None:
    init_db()


@app.route("/")
def index():
    db = get_db()
    search = request.args.get("q", "").strip()
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()
    page = max(int(request.args.get("page", "1") or "1"), 1)

    active = db.execute(
        """
        SELECT * FROM withdrawals
        WHERE returned_at IS NULL
        ORDER BY withdrawn_at DESC
        """
    ).fetchall()

    history_where = ["returned_at IS NOT NULL"]
    history_params: list[str] = []
    if search:
        history_where.append("(technician_name LIKE ? OR key_name LIKE ?)")
        like_term = f"%{search}%"
        history_params.extend([like_term, like_term])

    if start_date:
        start_dt = datetime.fromisoformat(start_date).replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=SAO_PAULO_TZ
        )
        history_where.append("returned_at >= ?")
        history_params.append(start_dt.isoformat())

    if end_date:
        end_dt = datetime.fromisoformat(end_date).replace(
            hour=23, minute=59, second=59, microsecond=999999, tzinfo=SAO_PAULO_TZ
        )
        history_where.append("returned_at <= ?")
        history_params.append(end_dt.isoformat())

    history_where_sql = " AND ".join(history_where)
    count = db.execute(
        f"SELECT COUNT(*) FROM withdrawals WHERE {history_where_sql}",
        history_params,
    ).fetchone()[0]
    total_pages = max((count + HISTORY_PAGE_SIZE - 1) // HISTORY_PAGE_SIZE, 1)
    page = min(page, total_pages)
    offset = (page - 1) * HISTORY_PAGE_SIZE

    history = db.execute(
        f"""
        SELECT * FROM withdrawals
        WHERE {history_where_sql}
        ORDER BY returned_at DESC
        LIMIT ? OFFSET ?
        """,
        (*history_params, HISTORY_PAGE_SIZE, offset),
    ).fetchall()

    return render_template(
        "index.html",
        active=active,
        history=history,
        search=search,
        start_date=start_date,
        end_date=end_date,
        page=page,
        total_pages=total_pages,
        highlight_minutes=HIGHLIGHT_MINUTES,
    )


@app.route("/withdraw", methods=["POST"])
def withdraw():
    technician_name = request.form.get("technician_name", "").strip()
    delivered_by = request.form.get("delivered_by", "").strip()
    key_name = request.form.get("key_name", "").strip()

    if not (technician_name and delivered_by and key_name):
        flash("Preencha todos os campos obrigatórios.", "error")
        return redirect(url_for("index"))

    db = get_db()
    existing = db.execute(
        """
        SELECT 1 FROM withdrawals
        WHERE key_name = ? AND returned_at IS NULL
        """,
        (key_name,),
    ).fetchone()
    if existing:
        flash("Essa chave já está em uso.", "error")
        return redirect(url_for("index"))

    now_sp = datetime.now(SAO_PAULO_TZ).isoformat()
    db.execute(
        """
        INSERT INTO withdrawals (technician_name, delivered_by, key_name, withdrawn_at)
        VALUES (?, ?, ?, ?)
        """,
        (technician_name, delivered_by, key_name, now_sp),
    )
    db.commit()
    flash("Retirada registrada com sucesso.", "success")
    return redirect(url_for("index"))


@app.route("/return/<int:withdrawal_id>", methods=["POST"])
def return_key(withdrawal_id: int):
    db = get_db()
    now_sp = datetime.now(SAO_PAULO_TZ).isoformat()
    cursor = db.execute(
        """
        UPDATE withdrawals
        SET returned_at = ?
        WHERE id = ? AND returned_at IS NULL
        """,
        (now_sp, withdrawal_id),
    )
    db.commit()
    if cursor.rowcount:
        flash("Devolução registrada.", "success")
    else:
        flash("Não foi possível registrar a devolução.", "error")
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


@app.template_filter("duration_minutes")
def duration_minutes_filter(withdrawn_at: str, returned_at: str | None = None) -> int:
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
    return int(delta.total_seconds() // 60)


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
    debug_mode = os.getenv("FLASK_DEBUG", "") == "1"
    app.run(debug=debug_mode)
