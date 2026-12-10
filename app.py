from flask import Flask, render_template, request, jsonify, redirect, url_for, flash
from pathlib import Path
from datetime import date, timedelta
import sqlite3
import psycopg
import requests
import uuid
import os
import json
import re
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from urllib.parse import quote_plus

# HTML files are currently stored in the repository root.
app = Flask(__name__, template_folder=".")
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-this-secret-key")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RENDER") == "true"
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Please log in to access your learning workspace."
login_manager.init_app(app)

class User(UserMixin):
    def __init__(self, user_id, name, email):
        self.id = str(user_id)
        self.name = name
        self.email = email

@login_manager.user_loader
def load_user(user_id):
    with get_db() as db:
        row = db.execute("SELECT id, name, email FROM users WHERE id = ?", (user_id,)).fetchone()
    return User(row["id"], row["name"], row["email"]) if row else None

# ---------------- CONFIGURATION ----------------

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATABASE = Path(os.environ.get("DATABASE_PATH", str(Path(app.root_path) / "study_tracker.db")))
if not DATABASE_URL:
    DATABASE.parent.mkdir(parents=True, exist_ok=True)

OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "llama3.2:3b"

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")


def get_ai_response(messages, json_mode=False, timeout=120):
    """Use Groq when configured on the host; otherwise keep local Ollama."""
    groq_api_key = os.environ.get("GROQ_API_KEY")

    if groq_api_key:
        payload = {
            "model": GROQ_MODEL,
            "messages": messages,
            "temperature": 0.4,
            "max_completion_tokens": 2048
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        response = requests.post(
            GROQ_API_URL,
            headers={
                "Authorization": f"Bearer {groq_api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=timeout
        )
        response.raise_for_status()
        result = response.json()
        return result.get("choices", [{}])[0].get("message", {}).get("content", "")

    # Local development continues to use the existing Ollama setup.
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False
    }
    if json_mode:
        payload["format"] = "json"

    response = requests.post(OLLAMA_URL, json=payload, timeout=timeout)
    response.raise_for_status()
    return response.json().get("message", {}).get("content", "")


# ---------------- DATABASE ----------------

class HybridRow(dict):
    """A database row accessible by both column name and numeric position."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def hybrid_row(cursor):
    column_names = [column.name for column in cursor.description]
    def make_row(values):
        return HybridRow(zip(column_names, values))
    return make_row


class DatabaseConnection:
    """Small compatibility layer so existing ?-placeholder queries work on both databases."""
    def __init__(self, connection, is_postgres):
        self.connection = connection
        self.is_postgres = is_postgres

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            if exc_type is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            self.connection.close()
        return False

    def execute(self, query, parameters=()):
        if self.is_postgres:
            query = query.replace("?", "%s")
        return self.connection.execute(query, parameters)


def get_db():
    if DATABASE_URL:
        connection = psycopg.connect(
            DATABASE_URL,
            row_factory=hybrid_row,
            sslmode="require",
            connect_timeout=15
        )
        return DatabaseConnection(connection, is_postgres=True)

    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return DatabaseConnection(connection, is_postgres=False)


def init_db():
    with get_db() as db:
        if DATABASE_URL:
            db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id BIGSERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS study_logs (
                    id BIGSERIAL PRIMARY KEY,
                    user_id BIGINT REFERENCES users(id),
                    subject TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    study_date TEXT NOT NULL,
                    minutes INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    notes TEXT DEFAULT ''
                )
            """)
            db.execute("""
                ALTER TABLE study_logs
                ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES users(id)
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_study_logs_user_id
                ON study_logs(user_id)
            """)
        else:
            db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS study_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    subject TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    study_date TEXT NOT NULL,
                    minutes INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    notes TEXT DEFAULT '',
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(study_logs)").fetchall()}
            if "user_id" not in columns:
                db.execute("ALTER TABLE study_logs ADD COLUMN user_id INTEGER REFERENCES users(id)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_study_logs_user_id ON study_logs(user_id)")


# Initialize the database when Gunicorn imports this application.
init_db()


# ---------------- HOME ----------------

@app.route("/")
def home():
    if current_user.is_authenticated:
        return redirect(url_for("tracker"))
    return redirect(url_for("login"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("tracker"))
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        if not name or len(name) > 80:
            flash("Please enter your name (up to 80 characters).", "error")
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 254:
            flash("Please enter a valid email address.", "error")
        elif len(password) < 8 or len(password) > 128:
            flash("Your password must be between 8 and 128 characters.", "error")
        elif password != confirm_password:
            flash("The passwords do not match.", "error")
        else:
            from werkzeug.security import generate_password_hash
            try:
                with get_db() as db:
                    cursor = db.execute(
                        "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?) RETURNING id",
                        (name, email, generate_password_hash(password))
                    )
                    user_id = cursor.fetchone()[0]
                login_user(User(user_id, name, email))
                flash("Your account has been created. Welcome to TutorAI!", "success")
                return redirect(url_for("tracker"))
            except (sqlite3.IntegrityError, psycopg.IntegrityError):
                flash("An account with this email already exists. Please log in.", "error")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("tracker"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        with get_db() as db:
            row = db.execute(
                "SELECT id, name, email, password_hash FROM users WHERE LOWER(email) = LOWER(?)",
                (email,)
            ).fetchone()
        from werkzeug.security import check_password_hash
        if row and check_password_hash(row["password_hash"], password):
            login_user(User(row["id"], row["name"], row["email"]))
            next_url = request.args.get("next", "")
            if next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("tracker"))
        flash("Incorrect email or password. Please try again.", "error")
    return render_template("login.html")

@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# ---------------- STUDY TRACKER ----------------

@app.route("/tracker", methods=["GET", "POST"])
@login_required
def tracker():
    today = date.today()

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        topic = request.form.get("topic", "").strip()
        study_date = request.form.get("study_date", "").strip()
        minutes_input = request.form.get("minutes", "").strip()
        status = request.form.get("status", "")
        notes = request.form.get("notes", "").strip()

        try:
            minutes = int(minutes_input)
        except (ValueError, TypeError):
            return "Please enter valid study minutes.", 400

        try:
            selected_date = date.fromisoformat(study_date)
        except (ValueError, TypeError):
            return "Please enter a valid study date.", 400

        if (
            not subject
            or len(subject) > 100
            or not topic
            or len(topic) > 200
            or not 1 <= minutes <= 1440
            or selected_date > today
            or status not in ["Completed", "In progress", "Need revision"]
            or len(notes) > 2000
        ):
            return "Please check your study session details.", 400

        with get_db() as db:
            db.execute("""
                INSERT INTO study_logs
                (user_id, subject, topic, study_date, minutes, status, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (current_user.id, subject, topic, study_date, minutes, status, notes))

        return redirect("/tracker")

    today_string = today.isoformat()
    week_start = (today - timedelta(days=today.weekday())).isoformat()

    with get_db() as db:
        total_minutes = db.execute("""
            SELECT COALESCE(SUM(minutes), 0) FROM study_logs WHERE user_id = ?
        """, (current_user.id,)).fetchone()[0]

        completed_count = db.execute("""
            SELECT COUNT(*) FROM study_logs WHERE user_id = ? AND status = 'Completed'
        """, (current_user.id,)).fetchone()[0]

        weekly_minutes = db.execute("""
            SELECT COALESCE(SUM(minutes), 0)
            FROM study_logs
            WHERE user_id = ? AND study_date >= ? AND study_date <= ?
        """, (current_user.id, week_start, today_string)).fetchone()[0]

        revision_count = db.execute("""
            SELECT COUNT(*) FROM study_logs WHERE user_id = ? AND status = 'Need revision'
        """, (current_user.id,)).fetchone()[0]

        logs = db.execute("""
            SELECT * FROM study_logs
            WHERE user_id = ?
            ORDER BY study_date DESC, id DESC
        """, (current_user.id,)).fetchall()

    return render_template(
        "tracker.html",
        today=today_string,
        total_minutes=total_minutes,
        completed_count=completed_count,
        weekly_minutes=weekly_minutes,
        revision_count=revision_count,
        logs=logs
    )


# ---------------- DELETE STUDY SESSION ----------------

@app.route("/tracker/delete/<int:log_id>", methods=["POST"])
@login_required
def delete_study_session(log_id):
    with get_db() as db:
        db.execute("DELETE FROM study_logs WHERE id = ? AND user_id = ?", (log_id, current_user.id))
    return redirect("/tracker")


# ---------------- AI TUTOR PAGE ----------------

@app.route("/tutor")
@login_required
def tutor():
    return render_template("tutor.html")


# ---------------- AI CHAT API ----------------

@app.route("/chat", methods=["POST"])
@login_required
def chat():
    data = request.get_json(silent=True) or {}
    question = data.get("question", "")

    if not isinstance(question, str) or not question.strip():
        return jsonify({"error": "Please enter a valid question."}), 400

    question = question.strip()

    try:
        reply = get_ai_response(
            [
                {
                    "role": "system",
                    "content": (
                        "You are TutorAI, a helpful and friendly "
                        "study assistant. Explain concepts clearly "
                        "and simply."
                    )
                },
                {"role": "user", "content": question}
            ],
            timeout=120
        )

        if not reply:
            return jsonify({"error": "The AI returned an empty response."}), 502

        return jsonify({"reply": reply})

    except requests.exceptions.ConnectionError:
        return jsonify({
            "error": "Cannot connect to Ollama. The online deployment needs a hosted AI service; local Ollama is not available on this server."
        }), 503
    except requests.exceptions.Timeout:
        return jsonify({
            "error": "The AI took too long to respond. Please try again."
        }), 504
    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Something went wrong while contacting the AI."
        }), 502


def get_learning_resources(subject):
    query = quote_plus(subject)

    return [
        {
            "name": "YouTube Tutorials",
            "description": f"Watch video tutorials and lectures about {subject}.",
            "url": f"https://www.youtube.com/results?search_query={query}+tutorial"
        },
        {
            "name": "GeeksforGeeks",
            "description": f"Explore articles, explanations and examples related to {subject}.",
            "url": f"https://www.google.com/search?q=site%3Ageeksforgeeks.org+{query}"
        },
        {
            "name": "Coursera",
            "description": f"Find online courses and guided learning about {subject}.",
            "url": f"https://www.coursera.org/search?query={query}"
        },
        {
            "name": "Khan Academy",
            "description": f"Find educational lessons and explanations about {subject}.",
            "url": f"https://www.google.com/search?q=site%3Akhanacademy.org+{query}"
        },
        {
            "name": "Official Documentation",
            "description": f"Find official documentation and technical guides for {subject}.",
            "url": f"https://www.google.com/search?q={query}+official+documentation"
        }
    ]


# ---------------- LEARNING RESOURCES ----------------

@app.route("/resources", methods=["GET", "POST"])
@login_required
def resources():
    subject = ""
    resources_list = []

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        if subject and len(subject) <= 100:
            resources_list = get_learning_resources(subject)

    return render_template(
        "resources.html",
        subject=subject,
        resources=resources_list
    )


# ---------------- SMART FLASHCARDS ----------------

@app.route("/flashcards")
@login_required
def flashcards():
    return render_template("flashcards.html")


# ---------------- STUDY PLAN ----------------

@app.route("/plan", methods=["GET", "POST"])
@login_required
def create_plan():
    if request.method == "GET":
        return render_template("study_plan.html")

    goal = request.form.get("goal", "").strip()
    level = request.form.get("level", "")
    duration_input = request.form.get("duration", "").strip()

    try:
        duration_days = int(duration_input)
    except (ValueError, TypeError):
        return "Please enter a valid number of days.", 400

    if (
        not goal
        or len(goal) > 200
        or level not in ["Beginner", "Intermediate", "Advanced"]
        or duration_days < 1
        or duration_days > 3650
    ):
        return "Please enter a valid goal, level, and duration.", 400

    duration = f"{duration_days} days"

    phases = [
        {
            "title": "Understand the Foundations",
            "description": (
                f"Learn the essential concepts of {goal} "
                f"at your {level.lower()} level."
            )
        },
        {
            "title": "Learn Through Examples",
            "description": f"Explore practical examples and applications of {goal}."
        },
        {
            "title": "Practice and Improve",
            "description": (
                f"Solve exercises, complete practical tasks, "
                f"and strengthen your understanding of {goal}."
            )
        },
        {
            "title": "Revise and Test Yourself",
            "description": (
                f"Revise {goal}, identify weak areas, "
                f"and complete a final practice assessment."
            )
        }
    ]

    lesson_count = min(len(phases), duration_days)
    base_days, extra_days = divmod(duration_days, lesson_count)

    lessons = []
    current_day = 1

    for index in range(lesson_count):
        days_for_phase = base_days + (1 if index < extra_days else 0)
        end_day = current_day + days_for_phase - 1
        day_range = (
            f"Day {current_day}"
            if current_day == end_day
            else f"Days {current_day}-{end_day}"
        )

        lessons.append({
            "title": phases[index]["title"],
            "description": phases[index]["description"],
            "day_range": day_range
        })
        current_day = end_day + 1

    plan_id = uuid.uuid4().hex

    return render_template(
        "plan.html",
        goal=goal,
        level=level,
        duration=duration,
        lessons=lessons,
        plan_id=plan_id
    )


# ---------------- FLASHCARD GENERATION API ----------------

@app.route("/generate-flashcards", methods=["POST"])
@login_required
def generate_flashcards():
    data = request.get_json(silent=True) or {}

    topic = data.get("topic", "")
    notes = data.get("notes", "")
    count = data.get("count", 5)

    if not isinstance(topic, str) or not topic.strip():
        return jsonify({"error": "Please enter a study topic."}), 400
    if not isinstance(notes, str):
        return jsonify({"error": "Invalid study notes."}), 400

    topic = topic.strip()
    notes = notes.strip()

    if len(topic) > 200 or len(notes) > 6000:
        return jsonify({"error": "The topic or notes are too long."}), 400

    try:
        count = int(count)
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid card count."}), 400

    if count < 3 or count > 10:
        return jsonify({"error": "Choose between 3 and 10 cards."}), 400

    prompt = f"""
Create exactly {count} educational flashcards about: {topic}.

Study notes:
{notes if notes else "No notes provided. Use your knowledge of the topic."}

Return ONLY valid JSON in this exact structure:
{{
    "cards": [
        {{
            "question": "A clear question",
            "answer": "A correct and simple answer"
        }}
    ]
}}

Do not include markdown or explanations outside the JSON.
"""

    try:
        content = get_ai_response(
            [
                {
                    "role": "system",
                    "content": "You are TutorAI. Create accurate, clear educational flashcards."
                },
                {"role": "user", "content": prompt}
            ],
            json_mode=True,
            timeout=180
        )
        flashcard_data = json.loads(content)
        cards = flashcard_data.get("cards", [])

        if not isinstance(cards, list) or len(cards) != count:
            return jsonify({
                "error": "The AI did not generate the requested number of cards. Please try again."
            }), 502

        for card in cards:
            if (
                not isinstance(card, dict)
                or not isinstance(card.get("question"), str)
                or not isinstance(card.get("answer"), str)
            ):
                return jsonify({"error": "Invalid flashcard format from AI."}), 502

        return jsonify({"cards": cards})

    except requests.exceptions.ConnectionError:
        return jsonify({
            "error": "Cannot connect to Ollama. The online deployment needs a hosted AI service; local Ollama is not available on this server."
        }), 503
    except requests.exceptions.Timeout:
        return jsonify({
            "error": "Flashcard generation took too long. Please try again."
        }), 504
    except (requests.exceptions.RequestException, ValueError, TypeError):
        return jsonify({
            "error": "Something went wrong while generating flashcards."
        }), 502


if __name__ == "__main__":
    app.run(debug=True)
