"""Read-only access to the claims database.

The database is opened with mode=ro, so the assistant can never write to it.
Every method runs one fixed, parameterised SQL statement; no SQL is built from user or model text.
"""
import sqlite3
from pathlib import Path

SCENARIO_DATE = "2026-12-18"  # "today" in the scenario; surveys dated after it have not happened yet


def _normalise_phone(phone: str) -> str:
    digits = phone.replace(" ", "").replace("+", "")
    return digits[2:] if digits.startswith("91") else digits


class Store:
    def __init__(self, db_path: Path):
        # FastAPI runs routes on worker threads; sharing one connection is safe because it never writes
        self.conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row

    def close(self) -> None:
        self.conn.close()

    def _one(self, sql: str, params: tuple) -> dict | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def _all(self, sql: str, params: tuple) -> list[dict]:
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def claim(self, claim_no: str) -> dict | None:
        return self._one("SELECT * FROM claims WHERE claim_no = ?", (claim_no,))

    def policy(self, policy_no: str) -> dict | None:
        return self._one("SELECT * FROM policies WHERE policy_no = ?", (policy_no,))

    def customer(self, customer_id: str) -> dict | None:
        return self._one("SELECT * FROM customers WHERE customer_id = ?", (customer_id,))

    def customer_by_name_phone(self, name: str, phone: str) -> str | None:
        """The customer ID for this name and phone, or None when zero or more than one customer matches."""
        rows = self._all(
            "SELECT customer_id, phone FROM customers WHERE full_name = ? COLLATE NOCASE",
            (name.strip(),),
        )
        wanted = _normalise_phone(phone)
        matches = [r["customer_id"] for r in rows if _normalise_phone(r["phone"] or "") == wanted]
        return matches[0] if len(matches) == 1 else None

    def policies_for_customer(self, customer_id: str) -> list[dict]:
        return self._all("SELECT * FROM policies WHERE customer_id = ? ORDER BY start_date, policy_no", (customer_id,))

    def claims_for_customer(self, customer_id: str) -> list[dict]:
        return self._all(
            "SELECT c.* FROM claims c JOIN policies p ON p.policy_no = c.policy_no"
            " WHERE p.customer_id = ? ORDER BY c.loss_date, c.claim_no",
            (customer_id,),
        )

    def claim_items(self, claim_no: str) -> list[dict]:
        return self._all("SELECT * FROM claim_items WHERE claim_no = ? ORDER BY item_id", (claim_no,))

    def survey_is_future(self, survey_row: dict) -> bool:
        # ISO dates compare correctly as strings; a survey with no date is not a future one
        survey_date = survey_row.get("survey_date")
        return bool(survey_date) and survey_date > SCENARIO_DATE
