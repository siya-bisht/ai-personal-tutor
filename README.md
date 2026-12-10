# AI Personal Tutor with Smart Study Tracker 🎓

## 🌐 Live Demo

Try the deployed application: https://ai-personal-tutor-40xz.onrender.com

## 📌 Project Overview

AI Personal Tutor with Smart Study Tracker is an AI-powered learning application designed to make studying more interactive, organised and personalised.

The application combines an AI-based tutoring system with study tracking tools to help students understand academic topics, organise their learning schedules and monitor their study progress.

The goal is to provide students with a personalised learning experience through AI assistance and smart study management.

## ✨ Key Features

### 🤖 AI Personal Tutor
- Provides explanations for academic topics.
- Helps students understand concepts through AI-generated responses.
- Offers an interactive learning experience.

### 📊 Smart Study Tracker
- Records daily study activities.
- Tracks subjects, topics and study duration.
- Stores study logs for progress monitoring.

### 📅 Study Plan Generator
- Generates structured study plans.
- Supports different learning levels:
  - Beginner
  - Intermediate
  - Advanced
- Offers multiple study durations, including 7, 30, 60 and 90 days.

### 🗂️ Flashcard Generator
- Generates flashcards based on topics and study notes.
- Helps students revise important concepts.
- Supports active recall and revision.

### 📈 Study Dashboard
- Organises study records.
- Helps students monitor their learning activities and progress.

## 🛠️ Technologies Used

| Technology | Purpose |
|---|---|
| Python | Backend development |
| Flask | Web application framework |
| SQLite | Database management |
| HTML | Web page structure |
| CSS | Styling and interface |
| JavaScript | Frontend interactivity |
| Ollama | Local AI model integration |
| Llama 3.2 (3B) | AI-powered tutoring |

## 🧠 AI Integration

The application integrates a locally running AI model through Ollama.

**Model:** Llama 3.2 (3B)

The application communicates with the local Ollama API to generate AI-powered responses for tutoring and learning-related features.

This approach allows the project to use a local language model without requiring a paid external AI API key.

## 🗄️ Database

The application uses SQLite to store study-related information.

The `study_logs` table includes:

- Subject
- Topic
- Study date
- Study duration
- Completion status
- Notes

## 📂 Project Structure

```text
AI-Personal-Tutor/
│
├── app.py
├── study_tracker.db
│
├── templates/
│   ├── index.html
│   ├── plan.html
│   └── tutor.html
│
└── README.md
```

*Additional files and folders may be present depending on the project version.*

## ⚙️ Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/siya-bisht/ai-personal-tutor.git
```

### 2. Navigate to the project directory

```bash
cd ai-personal-tutor
```

### 3. Install dependencies

```bash
pip install flask requests
```

Install any additional dependencies required by your project.

### 4. Set up Ollama

Download and install Ollama from:

https://ollama.com/

Pull the model:

```bash
ollama pull llama3.2:3b
```

Make sure Ollama is running locally.

### 5. Run the application

```bash
python app.py
```

Open your browser and visit:

```text
http://127.0.0.1:5000
```

## 🎯 Project Objectives

- Make AI-assisted learning accessible to students.
- Provide personalised academic explanations.
- Encourage consistent study habits.
- Simplify study planning and progress tracking.
- Combine artificial intelligence with practical educational tools.

## 🔮 Future Enhancements

- More detailed learning analytics.
- Improved personalised recommendations.
- Additional revision and assessment tools.
- Enhanced progress visualisation.
- More interactive learning features.

## 👩‍💻 Developer

**Siya Bisht**

GitHub: https://github.com/siya-bisht

## 📄 License

This project is developed for educational and learning purposes.
