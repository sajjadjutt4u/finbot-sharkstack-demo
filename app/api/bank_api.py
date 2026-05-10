import uuid
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.database import get_connection, init_db

app = FastAPI(title="Mock Bank API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    init_db()


# ── helpers ──────────────────────────────────────────────────────────────

def _row_to_dict(row):
    return dict(row) if row else None


def _get_account(conn, account_id: str):
    row = conn.execute(
        "SELECT * FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()
    return _row_to_dict(row)


# ── endpoints ────────────────────────────────────────────────────────────

@app.get("/account/{account_id}")
def get_account(account_id: str):
    """Return account balance and details."""
    conn = get_connection()
    acc = _get_account(conn, account_id)
    conn.close()
    if not acc:
        raise HTTPException(404, f"Account {account_id} not found")
    return acc


@app.get("/account/{account_id}/transactions")
def get_transactions(
    account_id: str,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    category: Optional[str] = None,
    txn_type: Optional[str] = Query(None, alias="type"),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    """
    Fetch transactions with optional filters.
    Returns paginated results sorted newest-first.
    """
    conn = get_connection()

    acc = _get_account(conn, account_id)
    if not acc:
        conn.close()
        raise HTTPException(404, f"Account {account_id} not found")

    query = "SELECT * FROM transactions WHERE account_id = ?"
    params: list = [account_id]

    if category:
        query += " AND LOWER(category) = LOWER(?)"
        params.append(category)
    if txn_type:
        query += " AND type = ?"
        params.append(txn_type)
    if start_date:
        query += " AND created_at >= ?"
        params.append(start_date)
    if end_date:
        query += " AND created_at <= ?"
        params.append(end_date + "T23:59:59")

    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params += [limit, offset]

    rows = conn.execute(query, params).fetchall()
    conn.close()

    return {
        "account_id": account_id,
        "count": len(rows),
        "transactions": [_row_to_dict(r) for r in rows],
    }


@app.get("/account/{account_id}/summary")
def get_summary(
    account_id: str,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    """Spending summary grouped by category."""
    conn = get_connection()

    acc = _get_account(conn, account_id)
    if not acc:
        conn.close()
        raise HTTPException(404, f"Account {account_id} not found")

    params: list = [account_id]
    date_filter = ""
    if start_date:
        date_filter += " AND created_at >= ?"
        params.append(start_date)
    if end_date:
        date_filter += " AND created_at <= ?"
        params.append(end_date + "T23:59:59")

    # total spent / received in period
    totals = conn.execute(f"""
        SELECT
            SUM(CASE WHEN type='debit'  THEN amount ELSE 0 END) AS total_spent,
            SUM(CASE WHEN type='credit' THEN amount ELSE 0 END) AS total_received
        FROM transactions
        WHERE account_id = ? {date_filter}
    """, params).fetchone()

    # category breakdown (debits only)
    cat_rows = conn.execute(f"""
        SELECT category, SUM(amount) AS total
        FROM transactions
        WHERE account_id = ? AND type = 'debit' {date_filter}
        GROUP BY category
        ORDER BY total DESC
    """, params).fetchall()

    conn.close()

    by_category = {r["category"]: round(r["total"], 2) for r in cat_rows}
    top_category = cat_rows[0]["category"] if cat_rows else None

    return {
        "account_id": account_id,
        "current_balance": acc["balance"],
        "period": {"start": start_date, "end": end_date},
        "total_spent": round(totals["total_spent"] or 0, 2),
        "total_received": round(totals["total_received"] or 0, 2),
        "net": round((totals["total_received"] or 0) - (totals["total_spent"] or 0), 2),
        "by_category": by_category,
        "top_category": top_category,
    }


class SendMoneyRequest(BaseModel):
    from_account: str
    to_account: str
    amount: float
    description: Optional[str] = "Transfer"


@app.post("/transfer")
def send_money(req: SendMoneyRequest):
    """
    Transfer money between two accounts.
    Both accounts must exist and sender must have sufficient balance.
    """
    if req.amount <= 0:
        raise HTTPException(400, "Amount must be greater than zero")

    conn = get_connection()

    sender = _get_account(conn, req.from_account)
    if not sender:
        conn.close()
        raise HTTPException(404, f"Sender account {req.from_account} not found")

    recipient = _get_account(conn, req.to_account)
    if not recipient:
        conn.close()
        raise HTTPException(404, f"Recipient account {req.to_account} not found")

    if sender["balance"] < req.amount:
        conn.close()
        raise HTTPException(400, (
            f"Insufficient balance. Available: PKR {sender['balance']:,.2f}, "
            f"Requested: PKR {req.amount:,.2f}"
        ))

    now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    txn_id = str(uuid.uuid4())

    new_sender_bal = round(sender["balance"] - req.amount, 2)
    new_recip_bal  = round(recipient["balance"] + req.amount, 2)

    # debit sender
    conn.execute("""
        INSERT INTO transactions
            (id, account_id, type, amount, category, description,
             recipient_name, recipient_id, sender_name, sender_id,
             balance_after, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        txn_id, req.from_account, "debit", req.amount,
        "Transfer", req.description,
        recipient["name"], req.to_account,
        sender["name"], req.from_account,
        new_sender_bal, now,
    ))

    # credit recipient
    conn.execute("""
        INSERT INTO transactions
            (id, account_id, type, amount, category, description,
             recipient_name, recipient_id, sender_name, sender_id,
             balance_after, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        str(uuid.uuid4()), req.to_account, "credit", req.amount,
        "Transfer", req.description,
        recipient["name"], req.to_account,
        sender["name"], req.from_account,
        new_recip_bal, now,
    ))

    conn.execute("UPDATE accounts SET balance = ? WHERE id = ?", (new_sender_bal, req.from_account))
    conn.execute("UPDATE accounts SET balance = ? WHERE id = ?", (new_recip_bal,  req.to_account))
    conn.commit()
    conn.close()

    return {
        "success": True,
        "transaction_id": txn_id,
        "from": {"account_id": req.from_account, "name": sender["name"],    "new_balance": new_sender_bal},
        "to":   {"account_id": req.to_account,   "name": recipient["name"], "new_balance": new_recip_bal},
        "amount": req.amount,
        "description": req.description,
        "timestamp": now,
        "message": f"PKR {req.amount:,.2f} sent to {recipient['name']} successfully.",
    }


@app.get("/accounts")
def list_accounts():
    """List all accounts — useful for testing transfers."""
    conn = get_connection()
    rows = conn.execute("SELECT id, name, balance, currency FROM accounts").fetchall()
    conn.close()
    return [_row_to_dict(r) for r in rows]
