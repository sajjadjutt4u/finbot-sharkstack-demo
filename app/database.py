import sqlite3
import os
import uuid
from datetime import datetime, timedelta
import random

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "bank.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_connection()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            id          TEXT PRIMARY KEY,
            name        TEXT NOT NULL,
            balance     REAL NOT NULL DEFAULT 0,
            currency    TEXT NOT NULL DEFAULT 'PKR',
            created_at  TEXT NOT NULL
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id              TEXT PRIMARY KEY,
            account_id      TEXT NOT NULL,
            type            TEXT NOT NULL,
            amount          REAL NOT NULL,
            category        TEXT,
            description     TEXT,
            recipient_name  TEXT,
            recipient_id    TEXT,
            sender_name     TEXT,
            sender_id       TEXT,
            balance_after   REAL NOT NULL,
            created_at      TEXT NOT NULL,
            FOREIGN KEY(account_id) REFERENCES accounts(id)
        )
    """)

    conn.commit()

    # seed only if empty
    row = c.execute("SELECT COUNT(*) FROM accounts").fetchone()
    if row[0] == 0:
        _seed(conn)

    conn.close()


def _seed(conn):
    c = conn.cursor()

    # primary user account
    user_id = "ACC-0001"
    c.execute("""
        INSERT INTO accounts (id, name, balance, currency, created_at)
        VALUES (?, ?, ?, ?, ?)
    """, (user_id, "Sajjad Ali", 124500.00, "PKR", "2024-01-15T09:00:00"))

    # a few counterparty accounts for send/receive demos
    others = [
        ("ACC-0002", "Ahmed Khan",    55000.00),
        ("ACC-0003", "Sara Malik",    89000.00),
        ("ACC-0004", "Bilal Hussain", 30000.00),
        ("ACC-0005", "Zara Qureshi",  67000.00),
    ]
    for aid, name, bal in others:
        c.execute("""
            INSERT INTO accounts (id, name, balance, currency, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (aid, name, bal, "PKR", "2024-01-20T10:00:00"))

    # build 45 historical transactions for user
    categories = {
        "debit":  ["Food", "Transport", "Shopping", "Utilities", "Entertainment", "Health"],
        "credit": ["Salary", "Freelance", "Transfer In"],
    }
    descs = {
        "Food":          ["Grocery - Al-Fatah",   "Dinner at Cafe", "Weekly groceries", "Takeaway"],
        "Transport":     ["Uber ride",             "Monthly bus pass", "Fuel", "Careem"],
        "Shopping":      ["Clothes - Zara",        "Online order", "Books", "Electronics"],
        "Utilities":     ["Electricity bill",      "Internet + phone", "Gas bill"],
        "Entertainment": ["Netflix",               "Cinema tickets", "Spotify", "Game purchase"],
        "Health":        ["Pharmacy",              "Doctor visit", "Lab tests"],
        "Salary":        ["Monthly salary"],
        "Freelance":     ["Freelance project payment"],
        "Transfer In":   ["Transfer from Ahmed",  "Transfer from Sara"],
    }
    counterparts = {
        "ACC-0002": "Ahmed Khan",
        "ACC-0003": "Sara Malik",
        "ACC-0004": "Bilal Hussain",
        "ACC-0005": "Zara Qureshi",
    }

    balance = 124500.00
    now = datetime.now()

    rows = []
    for i in range(45, 0, -1):
        dt = now - timedelta(days=i) + timedelta(hours=random.randint(8, 20))
        is_credit = random.random() < 0.25
        txn_type = "credit" if is_credit else "debit"

        if is_credit:
            cat = random.choice(categories["credit"])
            amount = random.choice([100000, 32000, 15000, 8000]) if cat == "Salary" else random.randint(2000, 20000)
        else:
            cat = random.choice(categories["debit"])
            amount = random.randint(300, 8000)

        desc = random.choice(descs[cat])

        if is_credit:
            balance += amount
            r_id, r_name, s_id, s_name = user_id, "Sajjad Ali", None, None
            if cat == "Transfer In":
                s_id = random.choice(list(counterparts.keys()))
                s_name = counterparts[s_id]
        else:
            balance -= amount
            s_id, s_name = user_id, "Sajjad Ali"
            r_id = random.choice(list(counterparts.keys()))
            r_name = counterparts[r_id]

        rows.append((
            str(uuid.uuid4()),
            user_id,
            txn_type,
            round(amount, 2),
            cat,
            desc,
            r_name if not is_credit else None,
            r_id   if not is_credit else None,
            s_name if is_credit else None,
            s_id   if is_credit else None,
            round(balance, 2),
            dt.strftime("%Y-%m-%dT%H:%M:%S"),
        ))

    c.executemany("""
        INSERT INTO transactions
            (id, account_id, type, amount, category, description,
             recipient_name, recipient_id, sender_name, sender_id,
             balance_after, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)

    # update user balance to match running total
    c.execute("UPDATE accounts SET balance = ? WHERE id = ?", (round(balance, 2), user_id))
    conn.commit()
