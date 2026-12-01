import calendar
from datetime import date
from flask import (
    Flask, render_template, request, redirect,
    session, url_for, send_from_directory, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from functools import wraps
from pathlib import Path
from datetime import datetime
import sqlite3
import os
import uuid


app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent

# On a host with a persistent disk, set DATA_DIR to that disk's path
# so the database and uploaded files survive restarts and redeploys.
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "todo.db"

UPLOAD_FOLDER = DATA_DIR / "uploads"
UPLOAD_FOLDER.mkdir(exist_ok=True)


# SECRET_KEY should be set in production. If it is missing we create one and
# keep it in DATA_DIR so logins survive restarts (never a shared default).
def _load_secret_key():
    key = os.environ.get("SECRET_KEY")
    if key:
        return key

    key_file = DATA_DIR / ".secret_key"
    if key_file.exists():
        return key_file.read_text().strip()

    key = uuid.uuid4().hex + uuid.uuid4().hex
    key_file.write_text(key)
    return key


app.secret_key = _load_secret_key()

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
)

app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024

ALLOWED_EXTENSIONS = {
    "pdf", "doc", "docx", "txt",
    "png", "jpg", "jpeg",
    "xlsx", "pptx"
}


# ==========================================
# DATABASE HELPERS
# ==========================================

def get_db():
    con = sqlite3.connect(DB_PATH)
    return con


def current_time():
    return datetime.now().isoformat(timespec="seconds")


def login_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return route_function(*args, **kwargs)
    return wrapper


# ==========================================
# LINKED ACCOUNTS (switch between accounts)
# ==========================================

MAX_LINKED_ACCOUNTS = 5


def linked_ids():
    """IDs of every account signed in on this browser (current one included)."""
    ids = list(session.get("linked_ids") or [])

    # Sessions created before this feature only know the active account.
    if "user_id" in session and session["user_id"] not in ids:
        ids.insert(0, session["user_id"])

    return ids


def load_linked_accounts():
    """Fresh username/email for each linked account, in the order they were added."""
    ids = linked_ids()

    if not ids:
        return []

    placeholders = ",".join("?" * len(ids))
    con = get_db()

    try:
        rows = con.execute(
            f"SELECT id, username, email FROM users WHERE id IN ({placeholders})",
            ids
        ).fetchall()
    finally:
        con.close()

    by_id = {
        row[0]: {"id": row[0], "username": row[1], "email": row[2]}
        for row in rows
    }

    return [by_id[i] for i in ids if i in by_id]


def activate_account(user_id, username):
    session["user_id"] = user_id
    session["username"] = username


@app.context_processor
def inject_account_switcher():
    """Makes the account list available to every page's profile menu."""
    if "user_id" not in session:
        return {}

    accounts = load_linked_accounts()
    current = next(
        (a for a in accounts if a["id"] == session["user_id"]), None
    )

    return {
        "linked_accounts": accounts,
        "current_account": current,
        "can_add_account": len(accounts) < MAX_LINKED_ACCOUNTS,
        "max_accounts": MAX_LINKED_ACCOUNTS,
    }


def create_table():
    con = get_db()

    try:
        con.execute("PRAGMA foreign_keys = ON")

        # USERS
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL
            )
        """)

        # PROJECTS
        con.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                description TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # TASKS
        con.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                status TEXT DEFAULT 'Pending'
            )
        """)

        # GOALS
        con.execute("""
            CREATE TABLE IF NOT EXISTS goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                is_completed INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # DOCUMENTS AND NOTES
        con.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                doc_type TEXT NOT NULL,
                file_name TEXT,
                file_path TEXT,
                content TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # SAFE MIGRATION OF EXISTING TASKS TABLE
        columns = {
            row[1] for row in
            con.execute("PRAGMA table_info(tasks)").fetchall()
        }

        migrations = {
            "priority": "ALTER TABLE tasks ADD COLUMN priority TEXT DEFAULT 'Medium'",
            "due_date": "ALTER TABLE tasks ADD COLUMN due_date TEXT",
            "user_id": "ALTER TABLE tasks ADD COLUMN user_id INTEGER REFERENCES users(id)",
            "category": "ALTER TABLE tasks ADD COLUMN category TEXT DEFAULT 'Personal'",
            "description": "ALTER TABLE tasks ADD COLUMN description TEXT",
            "created_at": "ALTER TABLE tasks ADD COLUMN created_at TEXT",
            "completed_at": "ALTER TABLE tasks ADD COLUMN completed_at TEXT",
            "project_id": "ALTER TABLE tasks ADD COLUMN project_id INTEGER REFERENCES projects(id)"
        }

        for column, sql in migrations.items():
            if column not in columns:
                con.execute(sql)

        # Give existing tasks a creation date if they do not have one.
        con.execute("""
            UPDATE tasks
            SET created_at = ?
            WHERE created_at IS NULL
        """, (current_time(),))

        con.commit()

    finally:
        con.close()



# Create / migrate tables on import so it also works under gunicorn.
create_table()


# ==========================================
# PHONE APP (PWA) FILES
# ==========================================

@app.route("/manifest.webmanifest")
def manifest():
    return send_from_directory(
        BASE_DIR / "static", "manifest.webmanifest",
        mimetype="application/manifest+json"
    )


@app.route("/sw.js")
def service_worker():
    # Served from the site root so it can control every page.
    response = send_from_directory(
        BASE_DIR / "static", "sw.js",
        mimetype="application/javascript"
    )
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.route("/offline")
def offline():
    return render_template("offline.html")


@app.route("/healthz")
def healthz():
    return "ok", 200


# ==========================================
# DASHBOARD
# ==========================================

@app.route("/")
@login_required
def home():
    con = get_db()

    try:
        user_id = session["user_id"]

        # Get logged-in user's account details
        user = con.execute("""
            SELECT username, email
            FROM users
            WHERE id = ?
        """, (user_id,)).fetchone()

        profile_email = user[1] if user else ""

        # Get filter and search values
        selected_filter = request.args.get("filter", "all")
        search = request.args.get("search", "").strip()

        # Get user's tasks
        query = """
            SELECT * FROM tasks
            WHERE user_id = ?
        """
        params = [user_id]

        if selected_filter == "pending":
            query += " AND status = 'Pending'"

        elif selected_filter == "completed":
            query += " AND status = 'Completed'"

        if search:
            query += " AND (title LIKE ? OR description LIKE ?)"
            params.extend([
                f"%{search}%",
                f"%{search}%"
            ])

        query += " ORDER BY id DESC"

        tasks = con.execute(query, params).fetchall()

        # Total tasks
        total, = con.execute("""
            SELECT COUNT(*)
            FROM tasks
            WHERE user_id = ?
        """, (user_id,)).fetchone()

        # Pending tasks
        pending, = con.execute("""
            SELECT COUNT(*)
            FROM tasks
            WHERE user_id = ?
            AND status = 'Pending'
        """, (user_id,)).fetchone()

        # Completed tasks
        completed, = con.execute("""
            SELECT COUNT(*)
            FROM tasks
            WHERE user_id = ?
            AND status = 'Completed'
        """, (user_id,)).fetchone()

        # Overall progress
        progress = round(completed / total * 100) if total else 0

        # Get projects
        projects = con.execute("""
            SELECT *
            FROM projects
            WHERE user_id = ?
            ORDER BY id DESC
        """, (user_id,)).fetchall()

        # Get goals
        goals = con.execute("""
            SELECT *
            FROM goals
            WHERE user_id = ?
            ORDER BY id DESC
        """, (user_id,)).fetchall()

        # Weekly completed-task progress
        from datetime import date, timedelta

        weekly_rows = con.execute("""
            SELECT substr(completed_at, 1, 10), COUNT(*)
            FROM tasks
            WHERE user_id = ?
              AND status = 'Completed'
              AND completed_at IS NOT NULL
              AND date(completed_at) >= date('now', '-6 days')
            GROUP BY substr(completed_at, 1, 10)
        """, (user_id,)).fetchall()

        weekly_counts = dict(weekly_rows)

        today = date.today()

        weekly_labels = []
        weekly_values = []

        for offset in range(6, -1, -1):
            day = today - timedelta(days=offset)

            weekly_labels.append(day.strftime("%a"))
            weekly_values.append(
                weekly_counts.get(day.isoformat(), 0)
            )

    finally:
        con.close()

    # Send all dashboard data to index.html
    return render_template(
        "index.html",
        tasks=tasks,
        total=total,
        pending=pending,
        completed=completed,
        search=search,
        progress=progress,
        projects=projects,
        goals=goals,
        weekly_labels=weekly_labels,
        weekly_values=weekly_values,
        profile_email=profile_email
    )

    
# ==========================================
# ADD TASK
# ==========================================

@app.route("/add", methods=["POST"])
@login_required
def add():
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    category = request.form.get("category", "Personal").strip()
    priority = request.form.get("priority", "Medium")
    due_date = request.form.get("due_date") or None
    project_id = request.form.get("project_id") or None

    if priority not in ["High", "Medium", "Low"]:
        priority = "Medium"

    if not title:
        return redirect(url_for("home"))

    con = get_db()

    try:
        # A project must belong to the logged-in user.
        if project_id:
            project = con.execute("""
                SELECT id FROM projects
                WHERE id=? AND user_id=?
            """, (project_id, session["user_id"])).fetchone()

            if not project:
                project_id = None

        con.execute("""
            INSERT INTO tasks
            (title, priority, due_date, user_id, category,
             description, created_at, project_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            title, priority, due_date, session["user_id"],
            category, description, current_time(), project_id
        ))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("home"))


# ==========================================
# COMPLETE TASK
# ==========================================

@app.route("/complete/<int:id>")
@login_required
def complete(id):
    con = get_db()

    try:
        con.execute("""
            UPDATE tasks
            SET status='Completed', completed_at=?
            WHERE id=? AND user_id=?
        """, (current_time(), id, session["user_id"]))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("home"))


# ==========================================
# DELETE TASK
# ==========================================

@app.route("/delete/<int:id>")
@login_required
def delete(id):
    con = get_db()

    try:
        con.execute("""
            DELETE FROM tasks
            WHERE id=? AND user_id=?
        """, (id, session["user_id"]))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("home"))


# ==========================================
# EDIT TASK
# ==========================================

@app.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit(id):
    con = get_db()

    try:
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            category = request.form.get("category", "Personal").strip()
            priority = request.form.get("priority", "Medium")
            due_date = request.form.get("due_date") or None
            project_id = request.form.get("project_id") or None

            if not title:
                return "Task title cannot be empty", 400

            if priority not in ["High", "Medium", "Low"]:
                priority = "Medium"

            if project_id:
                project = con.execute("""
                    SELECT id FROM projects
                    WHERE id=? AND user_id=?
                """, (project_id, session["user_id"])).fetchone()

                if not project:
                    project_id = None

            con.execute("""
                UPDATE tasks
                SET title=?, priority=?, due_date=?,
                    category=?, description=?, project_id=?
                WHERE id=? AND user_id=?
            """, (
                title, priority, due_date, category,
                description, project_id, id, session["user_id"]
            ))

            con.commit()
            return redirect(url_for("home"))

        task = con.execute("""
            SELECT * FROM tasks
            WHERE id=? AND user_id=?
        """, (id, session["user_id"])).fetchone()

        projects = con.execute("""
            SELECT * FROM projects WHERE user_id=?
        """, (session["user_id"],)).fetchall()

    finally:
        con.close()

    if task is None:
        return "Task not found", 404

    return render_template(
        "edit.html",
        task=task,
        projects=projects
    )


# ==========================================
# PROJECTS
# ==========================================

@app.route("/projects/create", methods=["POST"])
@login_required
def create_project():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()

    if name:
        con = get_db()
        try:
            con.execute("""
                INSERT INTO projects (user_id, name, description, created_at)
                VALUES (?, ?, ?, ?)
            """, (
                session["user_id"], name,
                description, current_time()
            ))
            con.commit()
        finally:
            con.close()

    return redirect(url_for("home"))


@app.route("/projects/delete/<int:id>", methods=["POST"])
@login_required
def delete_project(id):
    con = get_db()

    try:
        # Unlink tasks before deleting the project.
        con.execute("""
            UPDATE tasks SET project_id=NULL
            WHERE project_id=? AND user_id=?
        """, (id, session["user_id"]))

        con.execute("""
            DELETE FROM projects
            WHERE id=? AND user_id=?
        """, (id, session["user_id"]))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("home"))


# ==========================================
# GOALS
# ==========================================

@app.route("/goals/create", methods=["POST"])
@login_required
def create_goal():
    title = request.form.get("title", "").strip()

    if title:
        con = get_db()
        try:
            con.execute("""
                INSERT INTO goals (user_id, title, is_completed, created_at)
                VALUES (?, ?, 0, ?)
            """, (session["user_id"], title, current_time()))
            con.commit()
        finally:
            con.close()

    return redirect(url_for("home"))


@app.route("/goals/toggle/<int:id>", methods=["POST"])
@login_required
def toggle_goal(id):
    con = get_db()

    try:
        con.execute("""
            UPDATE goals
            SET is_completed = CASE
                WHEN is_completed=1 THEN 0 ELSE 1
            END
            WHERE id=? AND user_id=?
        """, (id, session["user_id"]))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("home"))


@app.route("/goals/delete/<int:id>", methods=["POST"])
@login_required
def delete_goal(id):
    con = get_db()

    try:
        con.execute("""
            DELETE FROM goals
            WHERE id=? AND user_id=?
        """, (id, session["user_id"]))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("home"))


# ==========================================
# DOCUMENTS: FILE UPLOADS AND NOTES
# ==========================================

def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


@app.route("/documents")
@login_required
def documents():
    search = request.args.get("search", "").strip()

    con = get_db()

    try:
        query = """
            SELECT * FROM documents
            WHERE user_id=?
        """
        params = [session["user_id"]]

        if search:
            query += """
                AND (
                    title LIKE ?
                    OR file_name LIKE ?
                    OR content LIKE ?
                )
            """
            search_value = f"%{search}%"
            params.extend([search_value] * 3)

        query += " ORDER BY id DESC"

        items = con.execute(query, params).fetchall()

    finally:
        con.close()

    return render_template(
        "documents.html",
        documents=items,
        search=search
    )
    
@app.route("/documents/upload", methods=["POST"])
@login_required
def upload_document():
    uploaded_file = request.files.get("file")
    title = request.form.get("title", "").strip()

    if not uploaded_file or not uploaded_file.filename:
        return "Please select a file.", 400

    if not allowed_file(uploaded_file.filename):
        return "This file type is not supported.", 400

    original_name = secure_filename(uploaded_file.filename)

    if not original_name:
        return "Invalid filename.", 400

    user_folder = UPLOAD_FOLDER / str(session["user_id"])
    user_folder.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid.uuid4().hex}_{original_name}"
    uploaded_file.save(user_folder / stored_name)

    con = get_db()

    try:
        con.execute("""
            INSERT INTO documents
            (user_id, title, doc_type, file_name, file_path, content, created_at)
            VALUES (?, ?, 'file', ?, ?, NULL, ?)
        """, (
            session["user_id"],
            title or original_name,
            original_name,
            stored_name,
            current_time()
        ))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("documents"))


@app.route("/documents/note", methods=["POST"])
@login_required
def create_note():
    title = request.form.get("title", "").strip()
    content = request.form.get("content", "").strip()

    if not title or not content:
        return "Please enter a note title and content.", 400

    con = get_db()

    try:
        con.execute("""
            INSERT INTO documents
            (user_id, title, doc_type, file_name, file_path, content, created_at)
            VALUES (?, ?, 'note', NULL, NULL, ?, ?)
        """, (
            session["user_id"], title, content, current_time()
        ))

        con.commit()

    finally:
        con.close()

    return redirect(url_for("documents"))

@app.route("/documents/note/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit_note(id):
    con = get_db()

    try:
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            content = request.form.get("content", "").strip()

            if not title or not content:
                return "Please enter a note title and content.", 400

            cursor = con.execute("""
                UPDATE documents
                SET title=?, content=?
                WHERE id=? AND user_id=? AND doc_type='note'
            """, (
                title,
                content,
                id,
                session["user_id"]
            ))

            con.commit()

            if cursor.rowcount == 0:
                abort(404)

            return redirect(url_for("documents"))

        note = con.execute("""
            SELECT id, title, content
            FROM documents
            WHERE id=? AND user_id=? AND doc_type='note'
        """, (
            id,
            session["user_id"]
        )).fetchone()

    finally:
        con.close()

    if not note:
        abort(404)

    return render_template("edit_note.html", note=note)


@app.route("/documents/download/<int:id>")
@login_required
def download_document(id):
    con = get_db()

    try:
        document = con.execute("""
            SELECT file_path, file_name, doc_type
            FROM documents
            WHERE id=? AND user_id=?
        """, (id, session["user_id"])).fetchone()

    finally:
        con.close()

    if not document or document[2] != "file":
        abort(404)

    user_folder = UPLOAD_FOLDER / str(session["user_id"])

    return send_from_directory(
        user_folder,
        document[0],
        as_attachment=True,
        download_name=document[1]
    )


@app.route("/documents/delete/<int:id>", methods=["POST"])
@login_required
def delete_document(id):
    con = get_db()

    try:
        document = con.execute("""
            SELECT file_path, doc_type
            FROM documents
            WHERE id=? AND user_id=?
        """, (id, session["user_id"])).fetchone()

        if document:
            if document[1] == "file" and document[0]:
                file_path = (
                    UPLOAD_FOLDER
                    / str(session["user_id"])
                    / document[0]
                )

                if file_path.is_file():
                    file_path.unlink()

            con.execute("""
                DELETE FROM documents
                WHERE id=? AND user_id=?
            """, (id, session["user_id"]))

            con.commit()

    finally:
        con.close()

    return redirect(url_for("documents"))


# ==========================================
# REGISTRATION
# ==========================================

@app.route("/register", methods=["GET", "POST"])
def register():
    # Opened from "Add another account" -> "Create a new account"
    add_mode = request.values.get("add") == "1" and "user_id" in session

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            return render_template(
                "register.html",
                error="Please fill in all fields.",
                add_mode=add_mode
            )

        if len(password) < 8:
            return render_template(
                "register.html",
                error="Password must contain at least 8 characters.",
                add_mode=add_mode
            )

        con = get_db()

        try:
            hashed_password = generate_password_hash(password)

            cursor = con.execute("""
                INSERT INTO users (username, email, password)
                VALUES (?, ?, ?)
            """, (username, email, hashed_password))

            new_user_id = cursor.lastrowid

            user_count = con.execute(
                "SELECT COUNT(*) FROM users"
            ).fetchone()[0]

            if user_count == 1:
                con.execute("""
                    UPDATE tasks SET user_id=?
                    WHERE user_id IS NULL
                """, (new_user_id,))

            con.commit()

        except sqlite3.IntegrityError:
            return render_template(
                "register.html",
                error="Username or email already exists.",
                add_mode=add_mode
            )

        finally:
            con.close()

        # Created from the account menu: link it and switch straight to it.
        if add_mode:
            ids = linked_ids()

            if len(ids) < MAX_LINKED_ACCOUNTS:
                ids.append(new_user_id)
                session["linked_ids"] = ids
                activate_account(new_user_id, username)
                return redirect(url_for("home"))

        return redirect(url_for("login"))

    return render_template("register.html", add_mode=add_mode)


# ==========================================
# LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        con = get_db()

        try:
            user = con.execute("""
                SELECT * FROM users WHERE email=?
            """, (email,)).fetchone()

        finally:
            con.close()

        if user and check_password_hash(user[3], password):
            session.clear()
            session.permanent = True
            session["user_id"] = user[0]
            session["username"] = user[1]
            session["linked_ids"] = [user[0]]
            return redirect(url_for("home"))

        return render_template(
            "login.html",
            error="Invalid email or password."
        )

    return render_template("login.html")

# ==========================================
# CALENDAR
# ==========================================


@app.route("/calendar")
@login_required
def calendar_page():

    today = date.today()

    # Get selected month and year
    try:
        year = int(request.args.get("year", today.year))
        month = int(request.args.get("month", today.month))

        if month < 1 or month > 12:
            raise ValueError

        if year < 2000 or year > 2100:
            raise ValueError

    except (ValueError, TypeError):
        year = today.year
        month = today.month

    # Previous month
    if month == 1:
        prev_month = 12
        prev_year = year - 1
    else:
        prev_month = month - 1
        prev_year = year

    # Next month
    if month == 12:
        next_month = 1
        next_year = year + 1
    else:
        next_month = month + 1
        next_year = year

    # Build calendar weeks (Monday to Sunday)
    calendar_data = calendar.Calendar(
        firstweekday=calendar.MONDAY
    ).monthdayscalendar(year, month)

    # Get first and last date of selected month
    first_day = f"{year}-{month:02d}-01"
    last_day_number = calendar.monthrange(year, month)[1]
    last_day = f"{year}-{month:02d}-{last_day_number:02d}"

    con = get_db()

    try:
        # Fetch ALL scheduled tasks for the logged-in user
        tasks = con.execute("""
            SELECT id, title, status, priority, due_date
            FROM tasks
            WHERE user_id = ?
            AND due_date IS NOT NULL
            AND due_date != ''
            ORDER BY due_date ASC, id DESC
        """, (session["user_id"],)).fetchall()

        # Group tasks by date
        tasks_by_date = {}

        for task in tasks:
            task_date = task[4]

            if task_date not in tasks_by_date:
                tasks_by_date[task_date] = []

            tasks_by_date[task_date].append(task)

        # Tasks for selected date
        selected_day = request.args.get("day", "")

        selected_tasks = []

        if selected_day:
            try:
                parsed_day = date.fromisoformat(selected_day)

                if parsed_day.year == year and parsed_day.month == month:
                    selected_day = parsed_day.isoformat()
                    selected_tasks = tasks_by_date.get(
                        selected_day, []
                    )
                else:
                    selected_day = ""

            except ValueError:
                selected_day = ""

    finally:
        con.close()

    return render_template(
        "calendar.html",
        calendar_data=calendar_data,
        tasks_by_date=tasks_by_date,
        year=year,
        month=month,
        month_name=calendar.month_name[month],
        today=today.isoformat(),
        prev_month=prev_month,
        prev_year=prev_year,
        next_month=next_month,
        next_year=next_year,
        selected_day=selected_day,
        selected_tasks=selected_tasks
    )



# ==========================================
# MY TASKS
# ==========================================


@app.route("/my-tasks")
@login_required
def my_tasks():
    search = request.args.get("search", "").strip()
    status_filter = request.args.get("status", "All")
    priority_filter = request.args.get("priority", "All")
    sort = request.args.get("sort", "priority")

    con = get_db()

    try:
        query = """
            SELECT * FROM tasks
            WHERE user_id = ?
        """
        params = [session["user_id"]]

        # Search by task title
        if search:
            query += " AND title LIKE ?"
            params.append(f"%{search}%")

        # Filter by status
        if status_filter in ("Pending", "Completed"):
            query += " AND status = ?"
            params.append(status_filter)

        # Filter by priority
        if priority_filter in ("High", "Medium", "Low"):
            query += " AND priority = ?"
            params.append(priority_filter)

        # Sorting
        if sort == "due_date":
            query += """
                ORDER BY
                    CASE WHEN due_date IS NULL OR due_date = ''
                    THEN 1 ELSE 0 END,
                    due_date ASC
            """
        elif sort == "newest":
            query += " ORDER BY id DESC"
        elif sort == "oldest":
            query += " ORDER BY id ASC"
        else:
            query += """
                ORDER BY
                    CASE priority
                        WHEN 'High' THEN 1
                        WHEN 'Medium' THEN 2
                        ELSE 3
                    END,
                    id DESC
            """

        tasks = con.execute(query, params).fetchall()

    finally:
        con.close()

    return render_template(
        "my_tasks.html",
        tasks=tasks,
        search=search,
        status_filter=status_filter,
        priority_filter=priority_filter,
        sort=sort
    )


# ==========================================
# STATISTICS
# ==========================================


# ==========================================
# STATISTICS
# ==========================================

@app.route("/statistics")
@login_required
def statistics():
    from datetime import date, timedelta

    con = get_db()

    try:
        user_id = session["user_id"]

        # Overall task counts
        total = con.execute("""
            SELECT COUNT(*) FROM tasks
            WHERE user_id=?
        """, (user_id,)).fetchone()[0]

        completed = con.execute("""
            SELECT COUNT(*) FROM tasks
            WHERE user_id=? AND status='Completed'
        """, (user_id,)).fetchone()[0]

        pending = total - completed
        monthly_progress = round(completed / total * 100) if total else 0

        # Priority breakdown
        priority_rows = con.execute("""
            SELECT priority, COUNT(*)
            FROM tasks
            WHERE user_id=?
            GROUP BY priority
        """, (user_id,)).fetchall()

        priority_counts = {
            "High": 0,
            "Medium": 0,
            "Low": 0
        }

        for priority, count in priority_rows:
            if priority in priority_counts:
                priority_counts[priority] = count

        # Category breakdown
        category_rows = con.execute("""
            SELECT
                COALESCE(NULLIF(category, ''), 'Personal'),
                COUNT(*)
            FROM tasks
            WHERE user_id=?
            GROUP BY COALESCE(NULLIF(category, ''), 'Personal')
            ORDER BY COUNT(*) DESC
        """, (user_id,)).fetchall()

        category_stats = []
        for category, count in category_rows:
            percentage = round(count / total * 100) if total else 0
            category_stats.append({
                "name": category,
                "count": count,
                "percentage": percentage
            })

        # Last seven days of completed tasks
        weekly_rows = con.execute("""
            SELECT substr(completed_at, 1, 10), COUNT(*)
            FROM tasks
            WHERE user_id=?
              AND status='Completed'
              AND completed_at IS NOT NULL
              AND date(completed_at) >= date('now', '-6 days')
            GROUP BY substr(completed_at, 1, 10)
        """, (user_id,)).fetchall()

        weekly_counts = dict(weekly_rows)

        today = date.today()
        weekly_labels = []
        weekly_values = []

        for offset in range(6, -1, -1):
            day = today - timedelta(days=offset)
            weekly_labels.append(day.strftime("%a"))
            weekly_values.append(weekly_counts.get(day.isoformat(), 0))

        weekly_max = max(weekly_values, default=0)

    finally:
        con.close()

    return render_template(
        "statistics.html",
        total=total,
        completed=completed,
        pending=pending,
        monthly_progress=monthly_progress,
        weekly_labels=weekly_labels,
        weekly_values=weekly_values,
        weekly_max=weekly_max,
        priority_counts=priority_counts,
        category_stats=category_stats
    )


# ==========================================

# ==========================================
# SETTINGS
# ==========================================

@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    message = None
    message_type = "success"

    if request.method == "POST":
        action = request.form.get("action", "profile")

        con = get_db()

        try:
            if action == "profile":
                username = request.form.get("username", "").strip()
                email = request.form.get("email", "").strip().lower()

                if not username or not email:
                    message = "Username and email are required."
                    message_type = "error"
                else:
                    con.execute("""
                        UPDATE users
                        SET username=?, email=?
                        WHERE id=?
                    """, (username, email, session["user_id"]))

                    con.commit()
                    session["username"] = username
                    message = "Your profile has been updated."

            elif action == "password":
                current_password = request.form.get("current_password", "")
                new_password = request.form.get("new_password", "")
                confirm_password = request.form.get("confirm_password", "")

                user = con.execute("""
                    SELECT password FROM users WHERE id=?
                """, (session["user_id"],)).fetchone()

                if not check_password_hash(user[0], current_password):
                    message = "Your current password is incorrect."
                    message_type = "error"

                elif len(new_password) < 8:
                    message = "New password must contain at least 8 characters."
                    message_type = "error"

                elif new_password != confirm_password:
                    message = "New passwords do not match."
                    message_type = "error"

                else:
                    hashed_password = generate_password_hash(new_password)

                    con.execute("""
                        UPDATE users
                        SET password=?
                        WHERE id=?
                    """, (hashed_password, session["user_id"]))

                    con.commit()
                    message = "Your password has been changed successfully."

        except sqlite3.IntegrityError:
            message = "That username or email is already in use."
            message_type = "error"

        finally:
            con.close()

    con = get_db()

    try:
        user = con.execute("""
            SELECT username, email FROM users WHERE id=?
        """, (session["user_id"],)).fetchone()

    finally:
        con.close()

    return render_template(
        "settings.html",
        user=user,
        message=message,
        message_type=message_type
    )

    
    
# ==========================================
# ADD / SWITCH / REMOVE ACCOUNTS
# ==========================================

@app.route("/accounts/add", methods=["GET", "POST"])
@login_required
def add_account():
    error = None
    ids = linked_ids()

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        con = get_db()

        try:
            user = con.execute("""
                SELECT * FROM users WHERE email=?
            """, (email,)).fetchone()
        finally:
            con.close()

        if user and check_password_hash(user[3], password):
            if user[0] not in ids and len(ids) >= MAX_LINKED_ACCOUNTS:
                error = (
                    f"You can link up to {MAX_LINKED_ACCOUNTS} accounts. "
                    "Remove one first."
                )
            else:
                if user[0] not in ids:
                    ids.append(user[0])

                session["linked_ids"] = ids
                activate_account(user[0], user[1])
                return redirect(url_for("home"))
        else:
            error = "Invalid email or password."

    return render_template("add_account.html", error=error)


@app.route("/accounts/switch/<int:id>", methods=["POST"])
@login_required
def switch_account(id):
    ids = linked_ids()

    # Only accounts that were signed in with a password on this browser.
    if id not in ids:
        abort(403)

    con = get_db()

    try:
        user = con.execute("""
            SELECT id, username FROM users WHERE id=?
        """, (id,)).fetchone()
    finally:
        con.close()

    if not user:
        session["linked_ids"] = [i for i in ids if i != id]
        return redirect(url_for("home"))

    session["linked_ids"] = ids
    activate_account(user[0], user[1])
    return redirect(url_for("home"))


@app.route("/accounts/remove/<int:id>", methods=["POST"])
@login_required
def remove_account(id):
    # Removing the active account is the same as signing out of it.
    if id == session["user_id"]:
        return redirect(url_for("logout"))

    session["linked_ids"] = [i for i in linked_ids() if i != id]
    return redirect(url_for("home"))


# ==========================================
# LOGOUT
# ==========================================

@app.route("/logout")
def logout():
    """Sign out of the active account.

    If other accounts are still linked, switch to the next one (like Google).
    With a single account this behaves exactly like a normal logout.
    """
    current = session.get("user_id")
    remaining = [i for i in linked_ids() if i != current]

    if current and remaining:
        con = get_db()

        try:
            for next_id in remaining:
                user = con.execute("""
                    SELECT id, username FROM users WHERE id=?
                """, (next_id,)).fetchone()

                if user:
                    session["linked_ids"] = [
                        i for i in remaining if i != next_id
                    ]
                    session["linked_ids"].insert(0, user[0])
                    activate_account(user[0], user[1])
                    return redirect(url_for("home"))
        finally:
            con.close()

    session.clear()
    return redirect(url_for("login"))


@app.route("/logout/all")
def logout_all():
    session.clear()
    return redirect(url_for("login"))


# ==========================================
# FILE SIZE ERROR
# ==========================================

@app.errorhandler(413)
def file_too_large(error):
    return "File is too large. Maximum allowed size is 10 MB.", 413


# ==========================================
# RUN APPLICATION
# ==========================================

if __name__ == "__main__":
    print("TaskMentor database is ready!")
    # host 0.0.0.0 lets your phone reach it over Wi-Fi while testing.
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("FLASK_DEBUG") == "1"
    )
