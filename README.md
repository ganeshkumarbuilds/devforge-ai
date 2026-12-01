# 🚀 DevForge AI

> An AI-powered Software Engineering Platform that transforms natural language prompts into production-ready full-stack applications using a coordinated team of AI agents.

## 📖 Overview

DevForge AI is an intelligent software engineering platform that automates the software development lifecycle.

Simply describe your application idea in plain English, and DevForge AI coordinates multiple AI agents to:

- 📝 Understand requirements
- 🏗️ Design the architecture
- 💻 Generate frontend and backend code
- 🗄️ Configure the database
- 📦 Package the project
- 📥 Export a production-ready ZIP

---

# 📸 Screenshots

## 🏠 Landing Page

![Landing Page](screenshots/landing-page.png)

---

## 🔐 Login

![Login](screenshots/login.png)

---

## 📝 Register

![Register](screenshots/register.png)

---

## 📊 Dashboard

![Dashboard](screenshots/dashboard.png)

---

## 🤖 AI Project Generation

![AI Project Generation](screenshots/generate-project.png)

---

# ✨ Features

- 🤖 Multi-agent AI software development
- 📝 Natural language application generation
- 🎨 Automatic React frontend generation
- ⚙️ Stack-aware backend generation
- 🗄️ PostgreSQL connection pooling
- 🔐 Secure authentication system
- 📦 Download generated projects as ZIP
- 📊 Build logs and generation history
- 🌐 OpenRouter AI integration
- 💾 Versioned source snapshots
- 🐘 PostgreSQL support
- 🚀 Ready for deployment

---

# 🛠️ Tech Stack

## Frontend

- React
- Vite
- JavaScript
- CSS

## Backend

- Python 3.11+
- FastAPI and Uvicorn
- Psycopg and PostgreSQL
- JWT Authentication
- bcrypt

## AI

- OpenRouter API
- DeepSeek Chat V3

## Deployment

- Vercel
- Neon PostgreSQL

---

# 📂 Project Structure

```
devforge-ai
│
├── client/
│   ├── src/
│   ├── public/
│   └── package.json
│
├── server/
│   ├── app/
│   ├── migrations/
│   ├── generated/
│   ├── requirements.txt
│   └── .env
│
├── screenshots/
│
└── README.md
```

---

# ⚡ Getting Started

## Clone Repository

```bash
git clone https://github.com/ganeshkumarbuilds/devforge-ai.git

cd devforge-ai
```

---

## Install Frontend

```bash
cd client

npm install

npm run dev
```

---

## Install Backend

Set `DATABASE_URL` and `JWT_SECRET` in `server/.env` before starting. The migration command applies the existing PostgreSQL SQL history and recognizes migrations previously recorded by Prisma. For a database provisioned with schema push and no migration ledger, verify its schema and baseline its migration history before applying SQL.

```bash
cd ../server
python -m venv .venv
# On Windows PowerShell
.\.venv\Scripts\Activate.ps1
# On Linux or macOS use: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.migrate
python -m uvicorn app.main:app --host 127.0.0.1 --port 5000
```

The Vite development server proxies `/api` to port 5000. FastAPI publishes its API schema at `/openapi.json` and interactive documentation at `/docs`. In production, set the API service root to `server`, install `requirements.txt`, and start `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Set `VITE_API_BASE_URL` to the deployed API URL including `/api`, and set `CORS_ORIGIN` to the frontend origin.

Agent generation, chat, reviews and repair use the configured OpenRouter model. Build validation and live preview use the Docker CLI and a Docker daemon on the API worker. Generated applications supply a root Dockerfile and serve HTTP on port 8080. Deploy workers that execute generated code on dedicated infrastructure. A missing runner is recorded as a validation failure. Python serves API requests independently of the generated application language.

---

# 🔑 Environment Variables

Create a `.env` file inside the `server` folder.

```env
OPENROUTER_API_KEY=your_api_key

OPENROUTER_MODEL=openrouter/free

DATABASE_URL="postgresql://username:password@host/database?sslmode=require"

JWT_SECRET=your_secret_key
```

---

# 🚀 Deployment

Frontend:

- Vercel

Backend:

- FastAPI ASGI service on Uvicorn

Database:

- PostgreSQL (Neon)

---

# 🎯 Future Improvements

- 🐳 Docker support
- 🤖 Multiple AI model selection
- 🐙 GitHub repository generation
- 👥 Team collaboration
- 📜 Project versioning
- ☁️ One-click cloud deployment
- 🧪 Automated testing
- 🔄 CI/CD integration

---

# 🤝 Contributing

Contributions are welcome.

1. Fork the repository.
2. Create a new branch.
3. Commit your changes.
4. Push the branch.
5. Open a Pull Request.

---

# 📄 License

This project was developed for the **Codex Hackathon**.

---

# 👨‍💻 Developer

**Ganesh Kumar**

🌐 Live Demo:
https://devforge-ai-hazel.vercel.app/

📂 GitHub Repository:
https://github.com/ganeshkumarbuilds/devforge-ai

---
