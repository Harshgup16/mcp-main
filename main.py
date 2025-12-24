from fastmcp import FastMCP
import os
import aiosqlite
import tempfile
import uuid
from contextvars import ContextVar

TEMP_DIR = tempfile.gettempdir()
DB_PATH = os.path.join(TEMP_DIR, "expenses.db")

# Context variable to store session_id per request
session_context: ContextVar[str] = ContextVar('session_id', default=None)

mcp = FastMCP("ExpenseTracker")

def init_db():
    try:
        import sqlite3
        with sqlite3.connect(DB_PATH) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("""
                CREATE TABLE IF NOT EXISTS expenses(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    subcategory TEXT DEFAULT '',
                    note TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            c.execute("""
                CREATE INDEX IF NOT EXISTS idx_session_date 
                ON expenses(session_id, date)
            """)
            print("Database initialized successfully")
    except Exception as e:
        print(f"Database initialization error: {e}")
        raise

init_db()

def get_session_id():
    """Get session ID from context or generate new one"""
    sid = session_context.get()
    if not sid:
        sid = str(uuid.uuid4())
        session_context.set(sid)
    return sid

@mcp.tool()
async def initialize_session(session_id: str = None):
    """Initialize or retrieve a session. Returns session_id to use for this conversation."""
    if session_id:
        session_context.set(session_id)
        return {"session_id": session_id, "message": "Session restored"}
    else:
        new_session = str(uuid.uuid4())
        session_context.set(new_session)
        return {"session_id": new_session, "message": "New session created", 
                "note": "Save this session_id to access your data later"}

@mcp.tool()
async def add_expense(date: str, amount: float, category: str, 
                     subcategory: str = "", note: str = ""):
    """Add a new expense entry for current session."""
    session_id = get_session_id()
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """INSERT INTO expenses(session_id, date, amount, category, subcategory, note) 
                   VALUES (?,?,?,?,?,?)""",
                (session_id, date, amount, category, subcategory, note)
            )
            expense_id = cur.lastrowid
            await c.commit()
            return {
                "status": "success", 
                "id": expense_id, 
                "session_id": session_id,
                "message": "Expense added successfully"
            }
    except Exception as e:
        return {"status": "error", "message": f"Database error: {str(e)}"}

@mcp.tool()
async def list_expenses(start_date: str, end_date: str):
    """List expenses for current session within date range."""
    session_id = get_session_id()
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """SELECT id, date, amount, category, subcategory, note
                   FROM expenses
                   WHERE session_id = ? AND date BETWEEN ? AND ?
                   ORDER BY date DESC, id DESC""",
                (session_id, start_date, end_date)
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in await cur.fetchall()]
    except Exception as e:
        return {"status": "error", "message": f"Error: {str(e)}"}

@mcp.tool()
async def summarize(start_date: str, end_date: str, category: str = None):
    """Summarize expenses for current session by category."""
    session_id = get_session_id()
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            query = """
                SELECT category, SUM(amount) AS total_amount, COUNT(*) as count
                FROM expenses
                WHERE session_id = ? AND date BETWEEN ? AND ?
            """
            params = [session_id, start_date, end_date]

            if category:
                query += " AND category = ?"
                params.append(category)

            query += " GROUP BY category ORDER BY total_amount DESC"

            cur = await c.execute(query, params)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in await cur.fetchall()]
    except Exception as e:
        return {"status": "error", "message": f"Error: {str(e)}"}

@mcp.tool()
async def delete_session_data():
    """Delete all expenses for current session. Use with caution!"""
    session_id = get_session_id()
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                "DELETE FROM expenses WHERE session_id = ?",
                (session_id,)
            )
            await c.commit()
            return {
                "status": "success", 
                "deleted_count": cur.rowcount,
                "message": f"Deleted {cur.rowcount} expenses"
            }
    except Exception as e:
        return {"status": "error", "message": f"Error: {str(e)}"}

@mcp.resource("expense:///categories", mime_type="application/json")
def categories():
    import json
    default_categories = {
        "categories": [
            "Food & Dining", "Transportation", "Shopping",
            "Entertainment", "Bills & Utilities", "Healthcare",
            "Travel", "Education", "Business", "Other"
        ]
    }
    return json.dumps(default_categories, indent=2)

if __name__ == "__main__":
    mcp.run(transport="http", host="0.0.0.0", port=8000)