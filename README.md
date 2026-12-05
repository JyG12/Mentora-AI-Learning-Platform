# Mentora-AI-Learning-Platform
An AI-powered learning platform designed to enhance university students' learning experiences through personalised study plans, intelligent document processing, adaptive quizzes, interactive AI tutoring, topic mastery tracking, and collaborative learning. Built with React, Flask, Gemini AI, and Supabase.

## ✨ Key Features

### 📅 Personalised Study Planner

- Weekly academic planning across a 13-week semester.
- Personalised study schedules and learning objectives.
- Academic task and deadline management.
- Google Calendar integration.

### 🤖 AI-Powered Learning

- Interactive AI-assisted tutoring.
- Personalised learning support.
- AI-assisted assessment and feedback.
- Identification of areas requiring further revision.

### 📊 Learning Evaluation

- Student learning progress tracking.
- Assessment of topic understanding.
- Evaluation and Protégé learning modules.
- Personalised feedback to support continuous improvement.

### ⏱️ Productivity and Gamification

- Pomodoro study timer.
- Experience points (XP) reward system.
- Gamified learning experiences.
- Encouragement of consistent and productive study habits.

### 👥 Collaborative Learning

- Friend system.
- Collaborative study rooms.
- Peer interaction and engagement.
- Shared learning experiences.

## 🛠️ Technology Stack

| Category                | Technology                           |
| ----------------------- | ------------------------------------ |
| Frontend                | React, JavaScript, HTML, CSS         |
| Backend                 | Python, Flask                        |
| Artificial Intelligence | Generative AI, Large Language Models |
| Database                | PostgreSQL, Supabase                 |
| Calendar Integration    | Google Calendar API                  |
| Deployment              | Render                               |
| Version Control         | Git, GitHub                          |

## 🏗️ System Architecture

Mentora adopts a modular architecture that separates the user interface, backend application logic and AI services.

- **Frontend:** Handles the user interface, user interactions and visualisation of learning progress.
- **Backend:** Manages application logic, API requests and database operations.
- **AI Service:** Handles AI-powered learning functionalities, content generation and intelligent feedback.
- **Database:** Stores user information, learning progress and application data.

## 📂 Project Structure

```text
Mentora/
├── my-app-frontend/
│   └── Frontend application
│
├── my-app-backend/
│   └── Backend application and APIs
│
├── my-app-ai/
│   └── AI-powered learning services
│
└── README.md
```

The project is organised as a monorepo, allowing the frontend, backend and AI services to be maintained within a single repository while remaining modular.

## 🚀 Getting Started

### Prerequisites

Ensure the following software is installed:

- Node.js
- npm
- Python
- pip
- Git

### 1. Clone the Repository

```bash
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git
```

### 2. Frontend Setup

```bash
cd my-app-frontend
npm install
```

Refer to the frontend configuration for the appropriate development command.

### 3. Backend Setup

```bash
cd my-app-backend
python -m venv .venv
```

Activate the virtual environment and install the required dependencies according to the backend configuration.

### 4. AI Service Setup

```bash
cd my-app-ai
python -m venv .venv
pip install -r requirements.txt
```

### 5. Environment Variables

Configure the required environment variables using the provided `.env.example` files where available.

API keys, database credentials and other sensitive information are excluded from this repository for security purposes.

## 🎯 Project Objectives

- Improve academic productivity through personalised study planning.
- Enhance learning through artificial intelligence.
- Provide students with meaningful feedback on their learning progress.
- Encourage consistent study habits through gamification.
- Promote collaborative and self-directed learning.
- Integrate essential academic tools into a unified platform.

## 🔮 Future Enhancements

- More advanced adaptive learning algorithms.
- Improved AI-powered study recommendations.
- Enhanced learning analytics and visualisation.
- Personalised learning pathways based on student performance.
- Expanded collaborative learning functionalities.
- Improved mobile responsiveness and accessibility.

## 🎓 Acknowledgements

This project was developed as part of the Design and Innovation Project (DIP) at Nanyang Technological University (NTU), Singapore.

Mentora is a collaborative academic project exploring the integration of artificial intelligence, full-stack software development and educational technology to improve the university learning experience.
