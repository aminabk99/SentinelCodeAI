"""Example code with bugs on purpose, for the SentinelCodeAI demo. Nothing uses it."""
import sqlite3


def find_invoices(conn: sqlite3.Connection, customer: str) -> list:
    query = f"SELECT id, cents FROM invoices WHERE customer = '{customer}'"
    return conn.execute(query).fetchall()


def average_invoice(cents: list[int]) -> float:
    """New customers have no invoices yet."""
    return sum(cents) / len(cents)


def total(cents: list[int]) -> int:
    return sum(cents)
