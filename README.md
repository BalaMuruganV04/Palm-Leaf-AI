# Palm-Leaf AI

A natural-language data assistant for Microsoft SQL Server (`AdventureWorks2025`), powered by Google Gemini, FastAPI, and React. Ask questions in plain English to generate read-only T-SQL queries, inspect the generated SQL, and explore or export the results as CSV.

## Features

- **Natural-Language to T-SQL**: Uses `google-genai` structured outputs to plan and generate schema-qualified T-SQL `SELECT` / `WITH` queries, with automatic retry/self-correction and model fallback.
- **Read-Only SQL Safety**: Parses and validates every generated query with `sqlglot` before execution, blocking non-read-only statements, sensitive tables (e.g., `person.password`), and dangerous functions (`OPENROWSET`, `OPENQUERY`, `OPENDATASOURCE`, `OPENXML`, `XP_*`, `SP_*`).
- **Interactive Web UI**: React + Tailwind CSS interface with starter prompts, model selection (`gemini-2.5-flash`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.7-flash`), tabular results, SQL inspection tab, and one-click CSV export.
- **FastAPI Backend**: Exposes `/api/info` and `/api/ask` endpoints and serves the built frontend (`frontend/dist`) in production.

## Project Structure

```text
Palm-Leaf-AI/
├── assistant.py        # Gemini-powered T-SQL planner, fallback & summarization
├── db.py               # SQL Server ODBC connection, schema lookup & sqlglot safety checks
├── server.py           # FastAPI backend API & static SPA serving
├── main.py             # Entrypoint placeholder
├── pyproject.toml      # Python dependencies (uv)
├── frontend/           # React + Vite + Tailwind CSS v4 UI
│   ├── src/App.jsx
│   ├── vite.config.js  # Proxies /api requests to http://127.0.0.1:8001
│   └── package.json
└── archive/            # Earlier prototype scripts
```

## Prerequisites

- **Python** `>= 3.12` (and [`uv`](https://docs.astral.sh/uv/) recommended)
- **Node.js** & **npm** (for the React frontend)
- **Microsoft SQL Server** with the `AdventureWorks2025` database (or your target database)
- **ODBC Driver 18 for SQL Server** installed on the host machine
- A **Google Gemini API key**

## Configuration

Create a `.env` file in the repository root (already ignored by `.gitignore`):

```env
# Gemini API
GEMINI_API_KEY=your_gemini_api_key

# SQL Server Connection (required)
DB_SERVER=localhost
DB_PASSWORD=your_sql_password

# SQL Server Connection (optional, showing defaults)
DB_NAME=AdventureWorks2025
DB_USER=ai_agent
DB_DRIVER=ODBC Driver 18 for SQL Server
DB_TRUST_CERT=no
DB_LOGIN_TIMEOUT=15
DB_QUERY_TIMEOUT=30
```

## Getting Started

### 1. Install backend dependencies

```powershell
uv sync
```

### 2. Run the backend API

Start FastAPI on port `8001` (matches the Vite dev proxy in `frontend/vite.config.js`):

```powershell
uv run uvicorn server:app --reload --port 8001
```

### 3. Run the frontend (development)

In a separate terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser.

### Production Build

Build the React app into `frontend/dist` so FastAPI can serve both the API and UI from a single process:

```powershell
cd frontend
npm run build
cd ..
uv run uvicorn server:app --host 0.0.0.0 --port 8001
```
