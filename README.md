# Finance Chatbot

A conversational assistant that lets you interact with a mock banking system using natural language. It handles transaction history, money transfers, spending summaries, and financial advice — routing each query to the right backend automatically.

---

## What it does

- **Check balance** — current account balance
- **Transaction history** — filterable by date, category, type
- **Spending summaries** — weekly and monthly breakdowns by category
- **Send money** — transfers between accounts, with real SQLite state changes
- **Financial advice** — RAG-backed answers on budgeting and saving

The chatbot decides on its own whether a query needs the banking API or the knowledge base. There is no hardcoded routing — the LLM reads the question and picks the right tool.

---

## Architecture

```
User (browser)
     │  HTTP POST /chat
     ▼
Chat API  (FastAPI — port 8000)
     │
     ▼
LangChain Agent  ──── decides which tool(s) to call
     │
     ├── check_balance          ──► Bank API (port 8001) → SQLite
     ├── get_transactions        ──►     "
     ├── spending_summary        ──►     "
     ├── send_money              ──►     "
     ├── list_known_accounts     ──►     "
     └── get_financial_advice    ──► ChromaDB (local vector store)
                                         ▲
                                    docs/*.md  (ingested on startup)
```

---

## Project structure

```
finbot/
├── app/
│   ├── main.py          — FastAPI app: /chat, /health, /session, /rag/reingest
│   ├── database.py      — SQLite setup and seed data
│   ├── api/
│   │   └── bank_api.py  — Mock banking endpoints (balance, transactions, transfer)
│   ├── agent/
│   │   └── chatbot.py   — LangChain agent with tools and session memory
│   └── rag/
│       └── pipeline.py  — Document ingestion, chunking, ChromaDB retrieval
├── docs/                — Knowledge base documents (markdown)
│   ├── budgeting.md
│   ├── saving.md
│   └── financial_literacy.md
├── data/                — Runtime data (git-ignored)
│   ├── bank.db          — SQLite database (created on first run)
│   └── chroma/          — ChromaDB vector store (created on first run)
├── ui/
│   └── index.html       — Chat frontend
├── .env.example
├── .gitignore
└── requirements.txt
```

---

## Setup

**Requirements**: Python 3.10+

**1. Clone and install**

```bash
git clone <repo-url>
cd finbot
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**2. Configure**

```bash
cp .env.example .env
```

Open `.env` and set your Groq API key. Get one free at [console.groq.com](https://console.groq.com) — no credit card needed.

```
GROQ_API_KEY=gsk_your_key_here
GROQ_MODEL=llama-3.1-8b-instant
```

**3. Run**

Open two terminals:

```bash
# Terminal 1 — Mock Banking API
uvicorn app.api.bank_api:app --port 8001 --reload
```

```bash
# Terminal 2 — Chat API (also serves the frontend)
uvicorn app.main:app --port 8000 --reload
```

**4. Open the UI**

```
http://localhost:8000/ui
```

Or open `ui/index.html` directly in a browser.

---

## Groq model options

Set `GROQ_MODEL` in `.env` to any of these:

| Model | Speed | Quality | Notes |
|---|---|---|---|
| `llama-3.1-8b-instant` | Fast | Good | Default — works well for all features |
| `llama-3.1-70b-versatile` | Slower | Better | Better at complex queries |
| `llama3-8b-8192` | Fast | Good | Slightly smaller context |
| `mixtral-8x7b-32768` | Medium | Good | Good for longer conversations |

---

## API reference

| Method | Endpoint | Description |
|---|---|---|
| POST | `/chat` | Send a message, get a reply |
| GET | `/health` | Check RAG, LLM, and bank connectivity |
| DELETE | `/session/{id}` | Clear conversation history |
| POST | `/rag/reingest` | Re-index documents after adding new ones |
| GET | `/account/{id}` | Raw account details (bank API) |
| GET | `/account/{id}/transactions` | Raw transactions with filters (bank API) |
| POST | `/transfer` | Raw transfer endpoint (bank API) |

**POST /chat**
```json
{ "message": "How much did I spend on food this month?", "session_id": "optional" }
```
```json
{ "reply": "Your food spending this month totals PKR 4,230...", "session_id": "abc123" }
```

---

## Example queries

**Transactions and balance**
- "What is my current balance?"
- "Show me transactions from the last 14 days"
- "How much did I spend on transport this month?"
- "Give me a weekly spending breakdown"

**Transfers**
- "Who can I send money to?"
- "Send PKR 3,000 to ACC-0003"
- "Transfer 10000 to Ahmed Khan"

**Financial advice (RAG)**
- "What is a good budgeting strategy?"
- "How can I save more money?"
- "Explain the 50/30/20 rule"
- "How do I build an emergency fund?"

---

## Adding your own knowledge

Drop any `.md` file into the `docs/` folder and call:

```
POST /rag/reingest
```

The new content is chunked, embedded, and available in the next query.

---

## Notes

- The SQLite database is seeded with 45 mock transactions on first run. The `send_money` tool actually updates balances and writes new transaction rows, so state changes persist within a session.
- ChromaDB stores vectors locally in `data/chroma/`. Both data directories are git-ignored.
- Session memory keeps the last 8 message pairs so follow-up questions work (e.g. "What about last month?" after asking about this month).
