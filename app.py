
from flask import Flask, render_template, request, redirect, jsonify
from urllib.parse import quote_plus
from pathlib import Path
from datetime import date, timedelta
import sqlite3
import requests
import json

app = Flask(__name__)

# Database configuration
DATABASE = Path(app.root_path) / "study_tracker.db"

# Ollama configuration
OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "llama3.2:3b"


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


# ---------------- HOME ----------------

@app.route("/")
def home():
    return render_template("index.html")


# ---------------- STUDY PLAN ----------------

@app.route("/plan", methods=["POST"])
def create_plan():
    goal = request.form.get("goal", "").strip()
    level = request.form.get("level", "")
    duration = request.form.get("duration", "")

    if (
        not goal
        or level not in ["Beginner", "Intermediate", "Advanced"]
        or duration not in ["7 days", "30 days", "60 days", "90 days"]
    ):
        return "Please enter a valid goal, level, and duration.", 400

    lessons = [
        {
            "title": "Step 1: Understand the foundations",
            "description": (
                f"Learn the essential concepts of {goal} "
                f"at your {level.lower()} level."
            )
        },
        {
            "title": "Step 2: Learn through examples",
            "description": (
                f"Study practical examples and exercises related to {goal}."
            )
        },
        {
            "title": "Step 3: Practice what you learned",
            "description": (
                "Solve exercises, review mistakes, and strengthen "
                "your understanding."
            )
        },
        {
            "title": "Step 4: Test your knowledge",
            "description": (
                f"Complete a practice assessment on {goal} "
                "and revise topics you find difficult."
            )
        }
    ]

    return render_template(
        "plan.html",
        goal=goal,
        level=level,
        duration=duration,
        lessons=lessons
    )


# ---------------- AI TUTOR PAGE ----------------

@app.route("/tutor")
def tutor():
    return render_template("tutor.html")


# ---------------- SMART FLASHCARDS PAGE ----------------

@app.route("/flashcards")
def flashcards():
    return render_template("flashcards.html")


# ---------------- GENERATE SMART FLASHCARDS ----------------

@app.route("/generate-flashcards", methods=["POST"])
def generate_flashcards():
    data = request.get_json(silent=True) or {}

    topic = data.get("topic", "")
    notes = data.get("notes", "")
    count = data.get("count", 5)

    if not isinstance(topic, str) or not topic.strip():
        return jsonify({"error": "Please enter a topic."}), 400

    if not isinstance(notes, str):
        notes = ""

    try:
        count = int(count)
    except (ValueError, TypeError):
        count = 5

    count = max(3, min(count, 10))
    topic = topic.strip()
    notes = notes.strip()

    prompt = f"""
Create exactly {count} study flashcards about: {topic}

Additional notes:
{notes if notes else "No additional notes provided."}

Make questions clear and answers concise.
Return a JSON array containing objects with exactly these keys:
"question" and "answer".
Do not include markdown or explanations outside the JSON.
"""

    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You create accurate educational flashcards. "
                            "Follow the requested JSON structure exactly."
                        )
                    },
                    {
                        "role": "user",
                        "content": prompt
                    }
                ],
                "stream": False,
                "keep_alive": "10m",
                "format": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string"},
                            "answer": {"type": "string"}
                        },
                        "required": ["question", "answer"]
                    }
                },
                "options": {
                    "num_predict": 700
                }
            },
            timeout=180
        )

        response.raise_for_status()

        result = response.json()
        content = result.get("message", {}).get("content", "")

        if not content:
            raise ValueError("Ollama returned an empty response.")

        parsed = json.loads(content)

        # Accept either a JSON array or an object containing "cards".
        if isinstance(parsed, dict):
            cards = parsed.get("cards", [])
        elif isinstance(parsed, list):
            cards = parsed
        else:
            cards = []

        valid_cards = []

        for card in cards:
            if (
                isinstance(card, dict)
                and isinstance(card.get("question"), str)
                and isinstance(card.get("answer"), str)
                and card["question"].strip()
                and card["answer"].strip()
            ):
                valid_cards.append({
                    "question": card["question"].strip(),
                    "answer": card["answer"].strip()
                })

        if not valid_cards:
            raise ValueError("No valid flashcards were generated.")

        return jsonify({"cards": valid_cards[:count]})

    except requests.exceptions.Timeout:
        print("Flashcard error: Ollama timed out.")
        return jsonify({
            "error": "AI took too long to respond. Please try again."
        }), 504

    except requests.exceptions.ConnectionError:
        print("Flashcard error: Cannot connect to Ollama.")
        return jsonify({
            "error": "Cannot connect to Ollama. Make sure it is running."
        }), 503

    except requests.exceptions.HTTPError as e:
        print("Flashcard HTTP error:", e)
        print("Ollama response:", response.text)
        return jsonify({
            "error": (
                "Ollama rejected the request. Check that "
                "llama3.2:3b is installed and supports the request format."
            )
        }), 502

    except (ValueError, KeyError, TypeError) as e:
        print("Flashcard JSON/data error:", e)
        return jsonify({
            "error": (
                "The AI returned an invalid flashcard response. "
                "Please try generating the cards again."
            )
        }), 502

    except requests.exceptions.RequestException as e:
        print("Flashcard request error:", e)
        return jsonify({
            "error": "A connection problem occurred. Please try again."
        }), 502


# ---------------- OLLAMA AI CHAT ----------------

@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True) or {}
    question = data.get("question", "")

    if not isinstance(question, str):
        return jsonify({"error": "Please enter a valid question."}), 400

    question = question.strip()

    if not question:
        return jsonify({"error": "Please enter a question."}), 400

    if len(question) > 1000:
        return jsonify({"error": "Your question is too long."}), 400

    try:
        response = requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are TutorAI, a friendly personal tutor. "
                            "Explain concepts in simple language, provide "
                            "examples, and guide students step by step. "
                            "Be encouraging and focus on helping students learn."
                        )
                    },
                    {
                        "role": "user",
                        "content": question
                    }
                ],
                "stream": False,
                "keep_alive": "10m",
                "options": {
                    "num_predict": 150
                }
            },
            timeout=180
        )

        response.raise_for_status()

        result = response.json()
        answer = result.get("message", {}).get("content", "")

        if not answer:
            return jsonify({
                "error": "The AI returned an empty answer. Please try again."
            }), 502

        return jsonify({"reply": answer})

    except requests.exceptions.Timeout:
        return jsonify({
            "error": "The AI took too long to respond. Please try again."
        }), 504

    except requests.exceptions.ConnectionError:
        return jsonify({
            "error": (
                "Cannot connect to Ollama. Make sure Ollama is running "
                "and try again."
            )
        }), 503

    except requests.exceptions.HTTPError:
        return jsonify({
            "error": (
                "Ollama returned an error. Check that the model "
                "llama3.2:3b is installed."
            )
        }), 502

    except requests.exceptions.RequestException:
        return jsonify({
            "error": "Something went wrong while contacting the AI model."
        }), 502

    except ValueError:
        return jsonify({
            "error": "Ollama returned an invalid response."
        }), 502


# ---------------- LEARNING RESOURCES ----------------

@app.route("/resources", methods=["GET", "POST"])
def learning_resources():
    subject = ""
    resources = []

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()

        if subject:
            query = quote_plus(subject)

            resources = [
                {
                    "name": "freeCodeCamp",
                    "description": "Free programming tutorials and courses.",
                    "url": (
                        "https://www.freecodecamp.org/news/search/"
                        f"?query={query}"
                    )
                },
                {
                    "name": "YouTube Tutorials",
                    "description": "Find video lessons on your chosen topic.",
                    "url": (
                        "https://www.youtube.com/results?"
                        f"search_query={query}+tutorial"
                    )
                },
                {
                    "name": "Google Learning Search",
                    "description": "Discover additional learning materials.",
                    "url": (
                        "https://www.google.com/search?"
                        f"q={query}+tutorial"
                    )
                }
            ]

    return render_template(
        "resources.html",
        subject=subject,
        resources=resources
    )


# ---------------- SMART STUDY TRACKER ----------------

@app.route("/tracker", methods=["GET", "POST"])
def study_tracker():
    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        topic = request.form.get("topic", "").strip()
        study_date = request.form.get("study_date", "")
        minutes_text = request.form.get("minutes", "")
        status = request.form.get("status", "")
        notes = request.form.get("notes", "").strip()

        valid_statuses = [
            "Completed", "In progress", "Need revision"
        ]

        try:
            minutes = int(minutes_text)
            date.fromisoformat(study_date)

            if (
                not subject
                or not topic
                or len(subject) > 100
                or len(topic) > 200
                or len(notes) > 2000
                or not 1 <= minutes <= 1440
                or status not in valid_statuses
                or study_date > date.today().isoformat()
            ):
                raise ValueError

        except (ValueError, TypeError):
            return (
                "Invalid entry. Check the subject, topic, date, "
                "duration, and status.",
                400
            )

        with get_db() as db:
            db.execute(
                """
                INSERT INTO study_logs
                (subject, topic, study_date, minutes, status, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (subject, topic, study_date, minutes, status, notes)
            )

        return redirect("/tracker")

    with get_db() as db:
        logs = db.execute(
            """
            SELECT * FROM study_logs
            ORDER BY study_date DESC, id DESC
            """
        ).fetchall()

        total_minutes = db.execute(
            "SELECT COALESCE(SUM(minutes), 0) FROM study_logs"
        ).fetchone()[0]

        completed_count = db.execute(
            "SELECT COUNT(*) FROM study_logs WHERE status = 'Completed'"
        ).fetchone()[0]

        revision_count = db.execute(
            "SELECT COUNT(*) FROM study_logs WHERE status = 'Need revision'"
        ).fetchone()[0]

        week_start = (date.today() - timedelta(days=6)).isoformat()

        weekly_minutes = db.execute(
            """
            SELECT COALESCE(SUM(minutes), 0)
            FROM study_logs
            WHERE study_date >= ? AND study_date <= ?
            """,
            (week_start, date.today().isoformat())
        ).fetchone()[0]

    return render_template(
        "tracker.html",
        logs=logs,
        total_minutes=total_minutes,
        completed_count=completed_count,
        revision_count=revision_count,
        weekly_minutes=weekly_minutes,
        today=date.today().isoformat()
    )


# ---------------- DELETE A STUDY LOG ----------------

@app.route("/tracker/delete/<int:log_id>", methods=["POST"])
def delete_study_log(log_id):
    with get_db() as db:
        db.execute(
            "DELETE FROM study_logs WHERE id = ?",
            (log_id,)
        )

    return redirect("/tracker")


# ---------------- START APPLICATION ----------------

init_db()

if __name__ == "__main__":
    app.run(debug=True)
