"""
Chatbot agent.

Routing logic:
  - questions about budgeting, saving, financial advice  → RAG
  - questions about balance, transactions, sending money → Bank API tools
  - general chat → direct LLM response

Uses Gemini (free) with the model set in .env.
Keeps a short conversation history per session so follow-ups work.
"""

import os
import json
import logging
import requests
from datetime import datetime, timedelta

from langchain.agents import AgentExecutor, create_tool_calling_agent
from langchain.memory import ConversationBufferWindowMemory
from langchain.tools import tool
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

logger = logging.getLogger(__name__)

BANK_URL     = os.getenv("BANK_API_URL", "http://localhost:8001")
DEFAULT_ACCT = os.getenv("DEFAULT_ACCOUNT_ID", "ACC-0001")


# ── LLM ──────────────────────────────────────────────────────────────────

def _get_llm():
    gemini_key = os.getenv("GEMINI_API_KEY", "")
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

    if gemini_key:
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
            return ChatGoogleGenerativeAI(
                model=gemini_model,
                google_api_key=gemini_key,
                temperature=0.2,
                max_retries=2,
            )
        except Exception as e:
            logger.warning(f"Gemini init failed: {e}")

    openai_key = os.getenv("OPENAI_API_KEY", "")
    if openai_key.startswith("sk-"):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(api_key=openai_key, model="gpt-4o-mini", temperature=0.2)

    raise RuntimeError(
        "No LLM configured. Add GEMINI_API_KEY to .env  "
    )


# ── Tools ─────────────────────────────────────────────────────────────────

@tool
def check_balance(account_id: str = DEFAULT_ACCT) -> str:
    """
    Check the current account balance.
    Use when the user asks how much money they have, their balance, or account details.
    """
    aid = account_id or DEFAULT_ACCT
    try:
        r = requests.get(f"{BANK_URL}/account/{aid}", timeout=8)
        r.raise_for_status()
        d = r.json()
        return (
            f"Account: {d['name']} ({d['id']})\n"
            f"Balance: PKR {d['balance']:,.2f}\n"
            f"Currency: {d['currency']}"
        )
    except Exception as e:
        return f"Could not fetch balance: {e}"


@tool
def get_transactions(
    days: int = 7,
    category: str = "",
    account_id: str = DEFAULT_ACCT,
) -> str:
    """
    Fetch recent transactions.
    Use when the user asks about recent spending, transaction history, or purchases.
    Args:
        days: how many days back to look (default 7)
        category: optional filter e.g. Food, Transport, Shopping, Utilities, Entertainment, Health
        account_id: defaults to the logged-in user's account
    """
    aid   = account_id or DEFAULT_ACCT
    start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    params: dict = {"start_date": start, "limit": 15}
    if category:
        params["category"] = category

    try:
        r = requests.get(f"{BANK_URL}/account/{aid}/transactions", params=params, timeout=8)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        return f"Could not fetch transactions: {e}"

    txns = data.get("transactions", [])
    if not txns:
        return f"No transactions found in the last {days} days."

    lines = [f"Last {days} days — {len(txns)} transactions:\n"]
    for t in txns:
        direction = "← received from" if t["type"] == "credit" else "→ sent to"
        other     = t.get("sender_name") or t.get("recipient_name") or "—"
        lines.append(
            f"  {t['created_at'][:10]}  {t['type'].upper():6}  "
            f"PKR {t['amount']:>10,.2f}  [{t['category']}]  {t['description']}  {direction} {other}"
        )
    return "\n".join(lines)


@tool
def spending_summary(
    period: str = "monthly",
    account_id: str = DEFAULT_ACCT,
) -> str:
    """
    Get a spending summary broken down by category.
    Use when the user asks about total spending, top categories, or monthly/weekly overview.
    Args:
        period: 'weekly' or 'monthly'
        account_id: defaults to the logged-in user's account
    """
    aid = account_id or DEFAULT_ACCT
    if period == "weekly":
        today = datetime.now().date()
        start = str(today - timedelta(days=today.weekday()))
        end   = str(today)
    else:
        today = datetime.now().date()
        start = str(today.replace(day=1))
        end   = str(today)

    try:
        r = requests.get(
            f"{BANK_URL}/account/{aid}/summary",
            params={"start_date": start, "end_date": end},
            timeout=8,
        )
        r.raise_for_status()
        d = r.json()
    except Exception as e:
        return f"Could not fetch summary: {e}"

    lines = [
        f"{period.title()} summary ({start} → {end}):",
        f"  Total spent:    PKR {d['total_spent']:>10,.2f}",
        f"  Total received: PKR {d['total_received']:>10,.2f}",
        f"  Net:            PKR {d['net']:>10,.2f}",
        f"  Current balance:PKR {d['current_balance']:>10,.2f}",
        "",
        "  Spending by category:",
    ]
    for cat, amt in d.get("by_category", {}).items():
        lines.append(f"    {cat:<20} PKR {amt:>10,.2f}")

    return "\n".join(lines)


@tool
def send_money(
    to_account: str,
    amount: float,
    description: str = "Transfer",
    account_id: str = DEFAULT_ACCT,
) -> str:
    """
    Transfer money to another account.
    Use when the user wants to send money, pay someone, or make a transfer.
    Args:
        to_account: recipient account ID (e.g. ACC-0002)
        amount: amount in PKR
        description: optional note for the transfer
        from_account: sender account, defaults to logged-in user
    """
    payload = {
        "from_account": from_account or DEFAULT_ACCT,
        "to_account":   to_account,
        "amount":       amount,
        "description":  description,
    }
    try:
        r = requests.post(f"{BANK_URL}/transfer", json=payload, timeout=8)
        r.raise_for_status()
        d = r.json()
    except requests.HTTPError as e:
        detail = e.response.json().get("detail", str(e)) if e.response else str(e)
        return f"Transfer failed: {detail}"
    except Exception as e:
        return f"Transfer failed: {e}"

    return (
        f"✓ Transfer successful!\n"
        f"  Transaction ID : {d['transaction_id']}\n"
        f"  Sent           : PKR {d['amount']:,.2f}\n"
        f"  From           : {d['from']['name']} ({d['from']['account_id']})\n"
        f"  To             : {d['to']['name']} ({d['to']['account_id']})\n"
        f"  Your new balance: PKR {d['from']['new_balance']:,.2f}\n"
        f"  Note           : {d['description']}\n"
        f"  Time           : {d['timestamp']}"
    )


@tool
def get_financial_advice(question: str) -> str:
    """
    Answer questions about budgeting, saving strategies, financial literacy, or general money advice.
    Use this for any advice, tips, or educational financial questions — NOT for transaction data.
    Args:
        question: the user's financial question
    """
    try:
        from app.rag.pipeline import retrieve
        context = retrieve(question)
        return f"Use the following information to answer the user's question. Include the key points directly in your response:\n\n{context}"
    except Exception as e:
        return f"Could not retrieve advice: {e}"


@tool
def list_known_accounts() -> str:
    """
    List all known accounts that the user can transfer to.
    Use when the user asks who they can send money to, or needs account IDs.
    """
    try:
        r = requests.get(f"{BANK_URL}/accounts", timeout=8)
        r.raise_for_status()
        accounts = r.json()
        lines = ["Known accounts:\n"]
        for a in accounts:
            lines.append(f"  {a['id']}  —  {a['name']:<20}  PKR {a['balance']:>10,.2f}")
        return "\n".join(lines)
    except Exception as e:
        return f"Could not fetch accounts: {e}"


# ── Prompt ────────────────────────────────────────────────────────────────

SYSTEM = f"""You are a personal finance assistant. You help users manage their money, \
track spending, and make smart financial decisions.

Today is {{today}}.
Default account: {DEFAULT_ACCT}

ROUTING RULES — follow these strictly:
• Balance / transactions / spending data / send money  → use the bank tools
• budgeting, saving, financial advice → get_financial_advice
• "Who can I send money to?"                           → use list_known_accounts
• Small talk or greetings                              → reply directly, no tools needed

RESPONSE STYLE:
• Be concise and clear — no unnecessary filler
• Show numbers with PKR prefix and comma formatting
• When showing transactions, use a clean tabular layout
• After a transfer, always confirm the transaction ID and new balance
• Never make up transaction data — always call the tools
• When get_financial_advice returns content, you MUST present that content to the user clearly and in full. Always show the actual advice points
"""


# ── Session memory ────────────────────────────────────────────────────────

_sessions: dict = {}


def _get_memory(session_id: str) -> ConversationBufferWindowMemory:
    if session_id not in _sessions:
        _sessions[session_id] = ConversationBufferWindowMemory(
            memory_key="chat_history",
            return_messages=True,
            k=8,
        )
    return _sessions[session_id]


def clear_session(session_id: str):
    _sessions.pop(session_id, None)


# ── Agent factory ─────────────────────────────────────────────────────────

_TOOLS = [
    check_balance,
    get_transactions,
    spending_summary,
    send_money,
    get_financial_advice,
    list_known_accounts,
]


def _build_executor(session_id: str) -> AgentExecutor:
    llm = _get_llm()

    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM.format(today=datetime.now().strftime("%B %d, %Y"))),
        MessagesPlaceholder("chat_history"),
        ("human", "{input}"),
        MessagesPlaceholder("agent_scratchpad"),
    ])

    agent = create_tool_calling_agent(llm, _TOOLS, prompt)

    return AgentExecutor(
        agent=agent,
        tools=_TOOLS,
        memory=_get_memory(session_id),
        handle_parsing_errors=True,
        max_iterations=4,
        verbose=True,
    )


def chat(message: str, session_id: str = "default") -> str:
    try:
        executor = _build_executor(session_id)
        result   = executor.invoke({"input": message})
        return result.get("output", "Sorry, I could not generate a response.")
    except Exception as e:
        logger.error(f"Agent error [{session_id}]: {e}", exc_info=True)
        return f"Something went wrong on my end. Please try again. ({e})"
