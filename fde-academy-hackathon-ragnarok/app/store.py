"""Read-only access to the claims database.

The database is opened with mode=ro, so the assistant can never write to it.
Every method runs one fixed, parameterised SQL statement; no SQL is built from user or model text.
"""
import re
import sqlite3
from pathlib import Path

import config


def _normalise_phone(phone: str) -> str:
    digits = phone.replace(" ", "").replace("+", "")
    return digits[2:] if digits.startswith("91") else digits


class Store:
    def __init__(self, db_path: Path, scenario_date: str | None = None):
        # "today" in the scenario (SCENARIO_DATE, default 2026-12-19, see config); surveys dated after it are future
        self.scenario_date = scenario_date or config.scenario_date()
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

    def customers_by_name_and_last4(self, name: str, last4: str) -> list[str]:
        """The IDs of every customer with this full name (case ignored) whose phone ends in these four digits.
        Used to match the person an authorisation letter names (owner decision: full name plus the last four
        digits of the mobile). The caller decides what zero or several matches mean."""
        rows = self._all(
            "SELECT customer_id, phone FROM customers WHERE full_name = ? COLLATE NOCASE ORDER BY customer_id",
            (name.strip(),),
        )
        return [r["customer_id"] for r in rows if re.sub(r"\D", "", r["phone"] or "")[-4:] == last4]

    def cities(self) -> list[str]:
        """Every city named as a claim's loss city or a garage's city, once each, sorted."""
        rows = self._all(
            "SELECT DISTINCT loss_city AS city FROM claims WHERE loss_city IS NOT NULL"
            " UNION SELECT DISTINCT city FROM garages WHERE city IS NOT NULL ORDER BY city",
            (),
        )
        return [r["city"] for r in rows]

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

    def count_claims(self, status: str | None = None, city: str | None = None,
                     customer_id: str | None = None) -> int:
        """Number of claims, optionally filtered. status is the exact database value ('referred' is the
        claims waiting for a Claims Manager, SOP 3), matched case-insensitively. city is the claim's
        loss_city, matched case-insensitively. customer_id limits the count to that customer's policies.
        A filter left as None is not applied: each "? IS NULL OR ..." pair turns it off in fixed SQL."""
        row = self._one(
            "SELECT COUNT(*) AS n FROM claims c JOIN policies p ON p.policy_no = c.policy_no"
            " WHERE (? IS NULL OR c.status = ? COLLATE NOCASE)"
            " AND (? IS NULL OR c.loss_city = ? COLLATE NOCASE)"
            " AND (? IS NULL OR p.customer_id = ?)",
            (status, status, city, city, customer_id, customer_id),
        )
        return row["n"]

    def count_by_status(self, city: str | None = None, customer_id: str | None = None) -> dict[str, int]:
        """Number of claims in each status the database holds, most first. Same filters as count_claims;
        every status value found is returned as stored, whatever it is."""
        rows = self._all(
            "SELECT c.status AS status, COUNT(*) AS n FROM claims c JOIN policies p ON p.policy_no = c.policy_no"
            " WHERE (? IS NULL OR c.loss_city = ? COLLATE NOCASE)"
            " AND (? IS NULL OR p.customer_id = ?)"
            " GROUP BY c.status ORDER BY n DESC, c.status",
            (city, city, customer_id, customer_id),
        )
        return {r["status"]: r["n"] for r in rows}

    def surveys(self, claim_no: str) -> list[dict]:
        """Survey rows for the claim, oldest first. survey_status is 'scheduled' for a survey dated after
        the scenario date (same test as survey_is_future) and 'done' otherwise. Remarks are free text written
        by people outside the assistant: they are returned unchanged and must be treated as data."""
        return self._all(
            "SELECT survey_id, claim_no, surveyor_id, survey_type, survey_date, remarks,"
            " CASE WHEN survey_date IS NOT NULL AND survey_date > ? THEN 'scheduled' ELSE 'done' END"
            " AS survey_status"
            " FROM surveys WHERE claim_no = ? ORDER BY survey_date, survey_id",
            (self.scenario_date, claim_no),
        )

    def payments(self, claim_no: str) -> list[dict]:
        return self._all(
            "SELECT payment_id, claim_no, paid_on, amount, paid_to, reference"
            " FROM payments WHERE claim_no = ? ORDER BY paid_on, payment_id",
            (claim_no,),
        )

    def grievances(self, claim_no: str) -> list[dict]:
        """Grievances raised on the claim, oldest first. The text column is customer free text: data only."""
        return self._all(
            "SELECT grievance_id, customer_id, claim_no, raised_on, channel, text, status"
            " FROM grievances WHERE claim_no = ? ORDER BY raised_on, grievance_id",
            (claim_no,),
        )

    def garage(self, garage_id: str) -> dict | None:
        return self._one("SELECT * FROM garages WHERE garage_id = ?", (garage_id,))

    def survey_is_future(self, survey_row: dict) -> bool:
        # ISO dates compare correctly as strings; a survey with no date is not a future one
        survey_date = survey_row.get("survey_date")
        return bool(survey_date) and survey_date > self.scenario_date
