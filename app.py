from flask import Flask, render_template, request, jsonify, redirect
from pathlib import Path
from datetime import date, timedelta
import sqlite3
import requests
import uuid
import os
import json
from urllib.parse import quote_plus

# HTML files are currently stored in the repository root.
app = Flask(__name__, template_folder=".")

# ---------------- CONFIGURATION ----------------

DATABASE = Path(app.root_path) / "study_tracker.db"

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

def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS study_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT NOT NULL,
                topic TEXT NOT NULL,
                study_date TEXT NOT NULL,
                minutes INTEGER NOT NULL,
                status TEXT NOT NULL,
                notes TEXT DEFAULT ''
            )
        """)


# Initialize the database when Gunicorn imports this application.
init_db()


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- STUDY TRACKER ----------------

@app.route("/tracker", methods=["GET", "POST"])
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
                (subject, topic, study_date, minutes, status, notes)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (subject, topic, study_date, minutes, status, notes))

        return redirect("/tracker")

    today_string = today.isoformat()
    week_start = (today - timedelta(days=today.weekday())).isoformat()

    with get_db() as db:
        total_minutes = db.execute("""
            SELECT COALESCE(SUM(minutes), 0) FROM study_logs
        """).fetchone()[0]

        completed_count = db.execute("""
            SELECT COUNT(*) FROM study_logs WHERE status = 'Completed'
        """).fetchone()[0]

        weekly_minutes = db.execute("""
            SELECT COALESCE(SUM(minutes), 0)
            FROM study_logs
            WHERE study_date >= ? AND study_date <= ?
        """, (week_start, today_string)).fetchone()[0]

        revision_count = db.execute("""
            SELECT COUNT(*) FROM study_logs WHERE status = 'Need revision'
        """).fetchone()[0]

        logs = db.execute("""
            SELECT * FROM study_logs
            ORDER BY study_date DESC, id DESC
        """).fetchall()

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
def delete_study_session(log_id):
    with get_db() as db:
        db.execute("DELETE FROM study_logs WHERE id = ?", (log_id,))
    return redirect("/tracker")


# ---------------- AI TUTOR PAGE ----------------

@app.route("/tutor")
def tutor():
    return render_template("tutor.html")


# ---------------- AI CHAT API ----------------

@app.route("/chat", methods=["POST"])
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
def flashcards():
    return render_template("flashcards.html")


# ---------------- STUDY PLAN ----------------

@app.route("/plan", methods=["GET", "POST"])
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
