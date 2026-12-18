"""Deterministic payable calculator for own-damage claims.

Pure Python, no model call. Money is decimal.Decimal and is rounded once, at the end, to the
nearest rupee (wording clause C8). Rates come from data/documents/06_Rate_Tables.xlsx; the order
of calculation and the add-on rules come from the policy wordings (v3, v4) and the add-on wording.
"""
import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import openpyxl

from store import Store

# Database material -> part group row label in the Depreciation sheet (wording Schedule A)
PART_GROUP = {
    "plastic": "Rubber, nylon and plastic parts",
    "rubber": "Rubber, nylon and plastic parts",
    "tyre": "Tyres, tubes and batteries",
    "battery": "Tyres, tubes and batteries",
    "fibreglass": "Fibreglass components",
    "glass": "Glass",
}
NIL_DEP_EXCLUDED = "Tyres, tubes and batteries"  # add-on clause N2
NIL_DEP_CLAIMS_PER_YEAR = 2  # add-on clause N3
TOTAL_LOSS_SHARE = Decimal("0.75")  # wording clause C7
# The rate table has no v5 column; v5 Schedules A and B equal v4, so v5 reads the v4 column (owner decision)
RATE_COLUMN = {"v5": "v4"}
CONSUMABLES_CAP = {"v5": Decimal(5000)}  # v5 clause C4A; v3 and v4 C4A pay consumables in full


@dataclass
class Rates:
    depreciation: dict[str, dict[str, Decimal]]  # part group -> wording version -> rate
    metal_by_age: list[tuple[int | None, Decimal]]  # (up to and including month, rate); None is no limit
    deductible_cc_limit: int  # "Up to and including" this engine size takes the lower deductible
    compulsory_deductible: dict[str, tuple[int, int]]  # wording version -> (up to the limit, above it)


@dataclass
class Payable:
    amount: int | None  # None: the claim has no assessed items yet, so there is no amount (never 0)
    steps: list[tuple[str, int]]


NOT_ASSESSED = "not assessed yet: the claim has no assessed parts or labour"


def _pct(text) -> Decimal:
    text = str(text).strip()
    return Decimal(0) if text.lower() == "nil" else Decimal(text.rstrip("%")) / 100


def _version(header: str) -> str:
    return re.search(r"\bv(\d+)\b", header).group(0)


def load_rates(path: Path) -> Rates:
    wb = openpyxl.load_workbook(path, data_only=True)

    sheet = wb["Depreciation"]
    versions = [_version(c.value) for c in sheet[1][1:]]
    depreciation = {}
    for label, *cells in sheet.iter_rows(min_row=2, values_only=True):
        if label in PART_GROUP.values():
            depreciation[label] = {v: _pct(cell) for v, cell in zip(versions, cells)}

    metal_by_age = [
        (upto if isinstance(upto, int) else None, _pct(rate))
        for _, upto, rate in wb["Metal_by_age"].iter_rows(min_row=2, values_only=True)
    ]

    sheet = wb["Compulsory_deductible"]
    versions = [_version(c.value) for c in sheet[1][1:]]
    (low_label, *low), (_, *high) = sheet.iter_rows(min_row=2, max_row=3, values_only=True)
    cc_limit = int(re.search(r"([\d,]+)\s*cc", low_label).group(1).replace(",", ""))
    compulsory = {v: (int(lo), int(hi)) for v, lo, hi in zip(versions, low, high)}

    return Rates(depreciation, metal_by_age, cc_limit, compulsory)


def completed_months(start: date, end: date) -> int:
    """Completed months from first registration to the date of loss (wording clause B5)."""
    months = (end.year - start.year) * 12 + end.month - start.month
    return months - 1 if end.day < start.day else months


def _metal_rate(rates: Rates, months: int) -> Decimal:
    for upto, rate in rates.metal_by_age:
        if upto is None or months <= upto:
            return rate
    raise ValueError(f"no metal depreciation band for {months} months")


def _anniversary(start: date, years: int) -> date:
    try:
        return start.replace(year=start.year + years)
    except ValueError:  # 29 February in a year that has none
        return start.replace(year=start.year + years, day=28)


def policy_year(start: date, on: date) -> tuple[date, date]:
    """The policy year holding the date on: from an anniversary of the start date, up to (not including) the next."""
    years = on.year - start.year
    if _anniversary(start, years) > on:
        years -= 1
    return _anniversary(start, years), _anniversary(start, years + 1)


def _nil_dep_applies(claim: dict, policy: dict, store: Store) -> bool:
    """Clause N3: "the first two own-damage claims intimated in a policy year, counted in the order of intimation,
    whatever their current status"; a rejected claim is not counted. The policy year is the one, counted from the
    policy start date, in which this claim was intimated."""
    first, after = policy_year(date.fromisoformat(policy["start_date"]), date.fromisoformat(claim["intimation_date"]))
    counted = [
        c for c in store.claims_for_customer(policy["customer_id"])
        if c["policy_no"] == policy["policy_no"]
        and (c["status"] != "rejected" or c["claim_no"] == claim["claim_no"])
        and first <= date.fromisoformat(c["intimation_date"]) < after
    ]
    counted.sort(key=lambda c: (c["intimation_date"], c["claim_no"]))
    position = [c["claim_no"] for c in counted].index(claim["claim_no"])
    return position < NIL_DEP_CLAIMS_PER_YEAR


def _rupees(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def payable(claim_no: str, store: Store, rates: Rates) -> Payable:
    claim = store.claim(claim_no)
    if claim is None:
        raise ValueError(f"unknown claim {claim_no}")
    policy = store.policy(claim["policy_no"])
    items = store.claim_items(claim_no)
    if not items:  # DB-02: nothing assessed yet, so there is no amount to give (not 0)
        return Payable(None, [(NOT_ASSESSED, 0)])
    for item in items:
        for field in ("part_cost", "labour_cost"):
            if item.get(field) is None or item[field] < 0:
                raise ValueError(f"claim {claim_no}: item {item.get('part_name')!r} has a {field} of "
                                 f"{item.get(field)!r}; a cost must be a number of zero or more")
    version = policy["wording_version"]
    column = RATE_COLUMN.get(version, version)
    if column not in rates.compulsory_deductible:
        raise ValueError(f"wording {version} is not in the rate table")
    addons = set(filter(None, (policy["addons"] or "").split(",")))

    low, high = rates.compulsory_deductible[column]
    compulsory = Decimal(low if policy["engine_cc"] <= rates.deductible_cc_limit else high)
    voluntary = Decimal(policy["voluntary_deductible"] or 0)
    steps: list[tuple[str, int]] = []

    # Clause C7: estimated repair cost, before depreciation, above 75% of IDV is a total loss
    estimate = sum(Decimal(i["part_cost"]) + Decimal(i["labour_cost"]) for i in items)
    idv = Decimal(policy["idv"])
    if estimate > TOTAL_LOSS_SHARE * idv:
        steps += [
            ("estimated repair cost", _rupees(estimate)),
            ("75% of IDV", _rupees(TOTAL_LOSS_SHARE * idv)),
            ("total loss", 1),
            ("IDV", _rupees(idv)),
            ("compulsory deductible", -_rupees(compulsory)),
            ("voluntary deductible", -_rupees(voluntary)),
        ]
        amount = max(idv - compulsory - voluntary, Decimal(0))
        return Payable(_rupees(amount), steps)

    months = completed_months(date.fromisoformat(policy["registration_date"]), date.fromisoformat(claim["loss_date"]))
    nil_dep = "ZD" in addons and _nil_dep_applies(claim, policy, store)
    engine_water_excluded = claim["cause"] == "flood_engine" and "EP" not in addons  # clause E4

    parts = depreciation = labour = consumables = Decimal(0)
    for item in items:
        cost, item_labour = Decimal(item["part_cost"]), Decimal(item["labour_cost"])
        if item["material"] == "consumable":
            if "CON" in addons:  # clauses C4, C4A; any cap is applied to the total below
                consumables += cost
                steps.append((f"{item['part_name']}: consumable, paid under CON", _rupees(cost)))
            else:
                steps.append((f"{item['part_name']}: consumable, not payable without CON", 0))
            continue
        if engine_water_excluded and item["category"] == "engine":
            steps.append((f"{item['part_name']}: water damage to engine, excluded without EP", 0))
            continue
        action = item.get("action") or "replace"  # the database marks every part; a missing action is a replacement
        if action != "replace":
            rate = Decimal(0)  # depreciation applies to parts replaced (Schedule A); a repaired part keeps its value
        elif item["material"] == "metal":
            rate = _metal_rate(rates, months)
        elif item["material"] in PART_GROUP:
            rate = rates.depreciation[PART_GROUP[item["material"]]][column]
        else:
            raise ValueError(f"no depreciation rule for material {item['material']!r}")
        if nil_dep and PART_GROUP.get(item["material"]) != NIL_DEP_EXCLUDED:
            rate = Decimal(0)
        item_dep = cost * rate
        parts += cost
        depreciation += item_dep
        labour += item_labour
        how = "" if action == "replace" else f" ({action}, not depreciated)"
        steps.append((f"{item['part_name']}: {item['material']}{how}, part {_rupees(cost)} less "
                       f"{(rate * 100).normalize():f}%", _rupees(cost - item_dep)))

    cap = CONSUMABLES_CAP.get(version)
    if cap is not None and consumables > cap:
        steps.append((f"consumables capped at {_rupees(cap)} under {version} clause C4A", -_rupees(consumables - cap)))
        consumables = cap

    total = parts - depreciation + labour + consumables - compulsory - voluntary
    steps += [
        ("parts", _rupees(parts)),
        ("depreciation", -_rupees(depreciation)),
        ("labour", _rupees(labour)),
        ("consumables", _rupees(consumables)),
        ("compulsory deductible", -_rupees(compulsory)),
        ("voluntary deductible", -_rupees(voluntary)),
        ("total loss", 0),
    ]
    return Payable(_rupees(max(total, Decimal(0))), steps)
