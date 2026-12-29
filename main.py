from fastmcp import FastMCP
import os
import json
import sqlite3
import sys
import tempfile
import aiosqlite
from datetime import datetime

# --------------------------------------------------
# Configuration
# --------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Set EXPENSES_DB_PATH to choose the location yourself. Otherwise use the
# project folder, or the temp folder when the project folder is read-only
# (as it can be on a hosted server). Temp files are not permanent storage.
DB_PATH = os.environ.get("EXPENSES_DB_PATH") or os.path.join(BASE_DIR, "expenses.db")
FALLBACK_DB_PATH = os.path.join(tempfile.gettempdir(), "expenses.db")
CATEGORIES_PATH = os.path.join(BASE_DIR, "categories.json")

mcp = FastMCP("ExpenseTracker")


# --------------------------------------------------
# Database Initialization
# --------------------------------------------------

def create_table(path: str):
    conn = sqlite3.connect(path)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                amount REAL NOT NULL CHECK(amount >= 0),
                category TEXT NOT NULL,
                subcategory TEXT DEFAULT '',
                note TEXT DEFAULT ''
            )
        """)
        # Take a write lock so a read-only location fails here, not later
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE expenses SET id = id WHERE 0")
        conn.execute("PRAGMA user_version = 1")
        conn.commit()
    finally:
        conn.close()


def init_db():
    global DB_PATH

    try:
        create_table(DB_PATH)
    except sqlite3.OperationalError as e:
        print(f"Cannot write to {DB_PATH} ({e}); using {FALLBACK_DB_PATH}", file=sys.stderr)
        DB_PATH = FALLBACK_DB_PATH
        create_table(DB_PATH)


# Initialize database
init_db()


# --------------------------------------------------
# Input Validation
# --------------------------------------------------

def validate_date(date_string: str) -> bool:
    try:
        datetime.strptime(date_string, "%Y-%m-%d")
        return True
    except (ValueError, TypeError):
        return False


# --------------------------------------------------
# Add Expense Tool
# --------------------------------------------------

@mcp.tool()
async def add_expense(
    date: str,
    amount: float,
    category: str,
    subcategory: str = "",
    note: str = ""
):
    """Add a new expense entry to the database."""

    try:
        if not validate_date(date):
            return {
                "status": "error",
                "message": "Invalid date. Use YYYY-MM-DD format."
            }

        if amount <= 0:
            return {
                "status": "error",
                "message": "Amount must be greater than zero."
            }

        if not category.strip():
            return {
                "status": "error",
                "message": "Category cannot be empty."
            }

        async with aiosqlite.connect(DB_PATH) as conn:

            cursor = await conn.execute(
                """
                INSERT INTO expenses
                (date, amount, category, subcategory, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (date, amount, category.strip(), subcategory, note)
            )

            expense_id = cursor.lastrowid

            await conn.commit()

            return {
                "status": "success",
                "id": expense_id,
                "message": "Expense added successfully."
            }

    except Exception as e:
        return {
            "status": "error",
            "message": f"Database error: {str(e)}"
        }


# --------------------------------------------------
# List Expenses Tool
# --------------------------------------------------

@mcp.tool()
async def list_expenses(
    start_date: str,
    end_date: str
):
    """List all expenses within an inclusive date range."""

    try:
        if not validate_date(start_date) or not validate_date(end_date):
            return {
                "status": "error",
                "message": "Invalid date format. Use YYYY-MM-DD."
            }

        if start_date > end_date:
            return {
                "status": "error",
                "message": "Start date cannot be after end date."
            }

        async with aiosqlite.connect(DB_PATH) as conn:

            conn.row_factory = aiosqlite.Row

            cursor = await conn.execute(
                """
                SELECT id, date, amount, category, subcategory, note
                FROM expenses
                WHERE date BETWEEN ? AND ?
                ORDER BY date DESC, id DESC
                """,
                (start_date, end_date)
            )

            rows = await cursor.fetchall()

            return {
                "status": "success",
                "count": len(rows),
                "expenses": [dict(row) for row in rows]
            }

    except Exception as e:
        return {
            "status": "error",
            "message": f"Error listing expenses: {str(e)}"
        }


# --------------------------------------------------
# Summarize Expenses Tool
# --------------------------------------------------

@mcp.tool()
async def summarize(
    start_date: str,
    end_date: str,
    category: str | None = None
):
    """Summarize expenses by category within a date range."""

    try:
        if not validate_date(start_date) or not validate_date(end_date):
            return {
                "status": "error",
                "message": "Invalid date format. Use YYYY-MM-DD."
            }

        if start_date > end_date:
            return {
                "status": "error",
                "message": "Start date cannot be after end date."
            }

        query = """
            SELECT
                category,
                SUM(amount) AS total_amount,
                COUNT(*) AS count
            FROM expenses
            WHERE date BETWEEN ? AND ?
        """

        params = [start_date, end_date]

        if category:
            query += " AND category = ?"
            params.append(category)

        query += """
            GROUP BY category
            ORDER BY total_amount DESC
        """

        async with aiosqlite.connect(DB_PATH) as conn:

            conn.row_factory = aiosqlite.Row

            cursor = await conn.execute(query, params)

            rows = await cursor.fetchall()

            total = sum(row["total_amount"] for row in rows)

            return {
                "status": "success",
                "total_expense": total,
                "summary": [dict(row) for row in rows]
            }

    except Exception as e:
        return {
            "status": "error",
            "message": f"Error summarizing expenses: {str(e)}"
        }


# --------------------------------------------------
# Categories Resource
# --------------------------------------------------

@mcp.resource(
    "expense:///categories",
    mime_type="application/json"
)
def categories():
    """Return available expense categories."""

    default_categories = {
        "categories": [
            "Food & Dining",
            "Transportation",
            "Shopping",
            "Entertainment",
            "Bills & Utilities",
            "Healthcare",
            "Travel",
            "Education",
            "Business",
            "Other"
        ]
    }

    try:
        if os.path.exists(CATEGORIES_PATH):
            with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
                return f.read()

        return json.dumps(default_categories, indent=2)

    except Exception as e:
        return json.dumps({
            "error": f"Could not load categories: {str(e)}"
        })


# --------------------------------------------------
# Run MCP Server
# --------------------------------------------------

if __name__ == "__main__":

    print("Starting Expense Tracker MCP Server...")

    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=8000
    )