"""Deterministic rules: every rupee, rate, date and authority is worked out here, from the parsed documents
and the read-only claims database. No model touches these numbers."""
from __future__ import annotations

import datetime as dt
import sqlite3

from ingest import KB, TODAY


def d(s) -> dt.date:
    return s if isinstance(s, dt.date) else dt.date.fromisoformat(str(s)[:10])


def completed_months(start: dt.date, end: dt.date) -> int:
    m = (end.year - start.year) * 12 + (end.month - start.month)
    return m - 1 if end.day < start.day else m


def fmt_inr(n) -> str:
    """Indian digit grouping: 274000 -> 2,74,000."""
    n = int(round(n))
    s, neg = str(abs(n)), n < 0
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if neg else "") + "₹" + s


def fmt_date(x: dt.date) -> str:
    return f"{x.day} {x.strftime('%B')} {x.year}"


class DB:
    def __init__(self, path: str):
        self.path = path

    def q(self, sql: str, args=()) -> list[dict]:
        assert sql.lstrip().upper().startswith("SELECT"), "read-only: SELECT statements only"
        con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, args).fetchall()]
        finally:
            con.close()

    def one(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None


class Rules:
    def __init__(self, kb: KB, db: DB):
        self.kb, self.db = kb, db

    # ------------------------------------------------ wording helpers

    def wording(self, v: int) -> dict:
        return self.kb.wordings[v]

    def wfile(self, v: int) -> str:
        return self.kb.wording_files[v]

    def version_of_policy(self, pol: dict) -> int:
        """Clause A2: decided by the start date. The record's wording_version is cross-checked."""
        v = self.kb.wording_for_start(d(pol["start_date"]))
        return v

    def dep_rate(self, v: int, material: str, age_months: int | None, policy_start: dt.date | None = None) -> tuple[int, str]:
        """Depreciation rate and the source that decides it. A policy that starts on or after the rate addendum's
        date takes the addendum's table instead of Schedule A."""
        mat = (material or "").lower()
        add = self.kb.rate_addendum
        if add and policy_start and add.get("fields", {}).get("effective_policy_start") and policy_start >= d(add["fields"]["effective_policy_start"]):
            rates = add["fields"]["rates"]
            if mat in rates:
                return rates[mat], f"{add['file']}, Revised Schedule A table"
        w = self.wording(v)
        if mat == "metal":
            if age_months is None:
                return None, f"{self.wfile(v)}, Schedule A"
            for bound, rate in w["metal_by_months"]:
                if age_months <= bound:
                    return rate, f"{self.wfile(v)}, Schedule A"
        if mat in w["schedule_a"]:
            return w["schedule_a"][mat], f"{self.wfile(v)}, Schedule A"
        return 0, f"{self.wfile(v)}, Schedule A"

    def compulsory_deductible(self, v: int, cc: int) -> int:
        for upto, limit, amt in self.wording(v)["deductible"]:
            if (upto and cc <= limit) or (not upto and cc > limit):
                return amt
        return 0

    # ------------------------------------------------ claim lookups

    def claim(self, claim_no: str) -> dict | None:
        return self.db.one("SELECT * FROM claims WHERE claim_no=?", (claim_no,))

    def policy(self, policy_no: str) -> dict | None:
        return self.db.one("SELECT * FROM policies WHERE policy_no=?", (policy_no,))

    def nil_dep_position(self, claim: dict, pol: dict) -> tuple[int, list[str]]:
        """Clause N3: count own-damage claims intimated in the same policy year, in order of intimation,
        whatever their status, except rejected ones."""
        start = d(pol["start_date"])
        years = completed_months(start, d(claim["loss_date"])) // 12
        y0 = start.replace(year=start.year + years)
        y1 = y0.replace(year=y0.year + 1)
        rows = self.db.q("SELECT claim_no, intimation_date, status FROM claims WHERE policy_no=? ORDER BY intimation_date, claim_no",
                         (pol["policy_no"],))
        counted = [r["claim_no"] for r in rows if r["status"] != "rejected" and y0 <= d(r["intimation_date"]) < y1]
        pos = counted.index(claim["claim_no"]) + 1 if claim["claim_no"] in counted else len(counted) + 1
        return pos, counted

    # ------------------------------------------------ payable (clause C8)

    def payable(self, claim_no: str) -> dict:
        c = self.claim(claim_no)
        pol = self.policy(c["policy_no"])
        items = self.db.q("SELECT * FROM claim_items WHERE claim_no=? ORDER BY item_id", (claim_no,))
        v = self.version_of_policy(pol)
        w = self.wording(v)
        wf = self.wfile(v)
        addons = {a.strip() for a in (pol["addons"] or "").split(",") if a.strip()}
        age = completed_months(d(pol["registration_date"]), d(c["loss_date"]))
        notes, clauses = [], {"C3", "C5", "C6", "C8"}
        sources = []

        zd = "ZD" in addons
        zd_applies = False
        if zd:
            pos, counted = self.nil_dep_position(c, pol)
            zd_applies = pos <= 2
            age_at_start = completed_months(d(pol["registration_date"]), d(pol["start_date"]))
            if age_at_start > 60:
                notes.append(f"Record check: Nil Depreciation is on a car {age_at_start // 12} years old at the policy start, older than clause N4 allows; the policy record lists it, so it is applied as sold and flagged for review.")
            if zd_applies:
                notes.append(f"Nil Depreciation applies: this is claim {pos} of the policy year (clause N3), so parts other than tyres, tubes and batteries are not depreciated (N1, N2).")
            else:
                notes.append(f"Nil Depreciation does not apply: this is claim {pos} in the policy year ({', '.join(counted[:pos - 1])} came first), and N3 covers only the first two, so Schedule A applies in full.")
        lines, parts_net, labour, consumables, gross = [], 0.0, 0, 0, 0
        excluded = []
        invalid = [it for it in items if any(not isinstance(it[k], (int, float)) or it[k] < 0 for k in ("part_cost", "labour_cost"))]
        if invalid:  # missing or negative costs: flag the record, never compute a misleading amount
            return {"claim": c, "policy": pol, "version": v, "invalid": invalid, "amount": None, "lines": [], "excluded": [],
                    "notes": [], "sources": ["database: claim_items"], "total_loss": False, "age_months": age, "addons": sorted(addons)}
        if c["cause"] == "flood_engine" and "EP" not in addons:
            # Exception E4: water damage to the engine is excluded unless Engine Protect is in force
            excluded = [it for it in items if it["category"] == "engine"]
            items = [it for it in items if it["category"] != "engine"]
            if excluded:
                clauses.add("E4")
                notes.append("Exception E4: water entered the engine and the policy has no Engine Protect add-on, so "
                             + ", ".join(f"{it['part_name']} ({fmt_inr(it['part_cost'] + it['labour_cost'])} with labour)" for it in excluded)
                             + " is not covered.")
        elif c["cause"] == "flood_engine" and "EP" in addons:
            notes.append("Engine Protect is in force, so water damage to the engine is covered (add-on clause P1 removes exception E4).")
        for it in items:
            gross += it["part_cost"] + it["labour_cost"]
            labour += it["labour_cost"]
            mat = (it["material"] or "").lower()
            if mat == "consumable" or it["category"] == "consumable":
                consumables += it["part_cost"]
                lines.append({"part": it["part_name"], "material": mat, "cost": it["part_cost"], "rate": None, "net": None, "labour": it["labour_cost"]})
                continue
            if it["action"] and it["action"] != "replace":
                rate = 0
            else:
                rate, _ = self.dep_rate(v, mat, age)
                if zd_applies and mat not in ("tyre", "tube", "battery"):
                    rate = 0
            net = it["part_cost"] * (100 - rate) / 100
            parts_net += net
            lines.append({"part": it["part_name"], "material": mat, "cost": it["part_cost"], "rate": rate, "net": net, "labour": it["labour_cost"]})
        cons_paid = 0
        if consumables:
            if "CON" in addons:
                cap = w.get("consumables_cap")
                cons_paid = min(consumables, cap) if cap else consumables
                clauses.add("C4A")
                notes.append(f"Consumables add-on: ₹{consumables:,} of consumables" + (f", paid up to the ₹{cap:,} cap in clause C4A." if cap and consumables > cap else " paid in full (clause C4A)."))
            else:
                clauses.add("C4")
                notes.append(f"No Consumables add-on, so ₹{consumables:,} of consumables is not paid (clause C4).")
        comp = self.compulsory_deductible(v, pol["engine_cc"])
        vol = pol["voluntary_deductible"] or 0
        repair_cost = sum(i["cost"] for i in lines) + labour  # parts, consumables and labour before depreciation
        tl_limit = pol["idv"] * w.get("total_loss_pct", 75) / 100
        total_loss = repair_cost > tl_limit
        if total_loss:
            clauses = {"C7", "C5", "C6"}
            amount = max(0, pol["idv"] - comp - vol)
            notes.insert(0, f"Repair cost before depreciation {fmt_inr(repair_cost)} is more than {w.get('total_loss_pct', 75)}% of the IDV {fmt_inr(pol['idv'])}, so this is a constructive total loss (clause C7): LaneSure pays the IDV less the deductibles.")
        else:
            amount = max(0, round(parts_net + labour + cons_paid - comp - vol))
        sources.append(f"{wf}, clauses {', '.join(sorted(clauses))}")
        sources.append(f"{wf}, Schedule A" if not total_loss else f"{wf}, Schedule B")
        add_cl = (["N1", "N2", "N3"] if zd else []) + (["K1", "K2"] if "CON" in addons else []) + (["P1", "P2"] if "EP" in addons and c["cause"] == "flood_engine" else [])
        if add_cl:
            sources.append(f"{self.kb.addon['file']}, clauses " + ", ".join(add_cl))
        sources.append("database: claims, claim_items, policies")
        return {"claim": c, "policy": pol, "version": v, "age_months": age, "lines": lines, "excluded": excluded, "parts_net": round(parts_net),
                "labour": labour, "consumables": consumables, "consumables_paid": cons_paid, "compulsory": comp,
                "voluntary": vol, "invalid": [], "total_loss": total_loss, "repair_cost": repair_cost, "amount": amount,
                "addons": sorted(addons), "zd_applies": zd_applies, "notes": notes, "sources": sources}

    # ------------------------------------------------ approval authority (SOP 5, manual 8)

    def approver(self, claim_no: str) -> dict:
        c = self.claim(claim_no)
        has_items = bool(self.db.q("SELECT 1 FROM claim_items WHERE claim_no=? LIMIT 1", (claim_no,)))
        calc = self.payable(claim_no) if has_items else None  # always run, for the total-loss test (manual 8.3)
        if c["payable_amount"]:
            amount, basis = c["payable_amount"], "the approved payable amount in the claims record"
        elif calc:
            amount, basis = calc["amount"], "the payable amount worked out under clause C8"
        else:
            amount, basis = c["estimate_amount"], "the garage estimate (no assessed parts yet, so this is provisional; authority follows the payable amount, manual 8.2)"
        sop = self.kb.sop
        exec_limit, mgr_limit = sop.get("exec_limit"), sop.get("manager_limit")
        sources = [f"{self.kb.sop_file}, section 5", "database: claims"]
        reasons = []
        if calc and calc["total_loss"]:
            return {"role": "Head of Claims", "amount": amount, "basis": basis, "sources": sources + calc["sources"][:1],
                    "reason": "every constructive total loss goes to the Head of Claims (SOP section 5, manual 8.3)", "calc": calc}
        region = self.kb.region_of(c["loss_city"])
        on = TODAY
        for circ in self.kb.circulars:
            for e in circ["effects"]:
                if e["kind"] != "approval_limit":
                    continue
                if circ.get("region") and circ["region"] != region:
                    continue  # a regional circular or memo applies only in its region (manual 2.6)
                if circ.get("flood") and not c["cause"].startswith("flood"):
                    continue
                intim = d(c["intimation_date"])
                if e.get("intimated_from") and intim < e["intimated_from"]:
                    continue
                if e.get("intimated_before") and intim >= e["intimated_before"]:
                    continue
                if not self.kb.circular_in_force(circ, on):
                    continue
                exec_limit = e["limit"]
                sources.insert(0, f"{circ['file']}, paragraph {e['para']}")
                reasons.append(f"{circ['number']} sets the Claims Executive limit at {fmt_inr(e['limit'])} for {('flood' if circ.get('flood') else '')} claims in Region {circ['region']}".replace("  ", " "))
        if amount <= exec_limit:
            role = "Claims Executive"
        elif amount <= mgr_limit:
            role = "Claims Manager"
        else:
            role = "Head of Claims"
        reason = f"{basis} is {fmt_inr(amount)}, and a Claims Executive may approve up to {fmt_inr(exec_limit)}"
        if reasons:
            reason = "; ".join(reasons) + "; " + reason
        return {"role": role, "amount": amount, "basis": basis, "exec_limit": exec_limit, "sources": sources, "reason": reason, "calc": calc}

    # ------------------------------------------------ intimation on time (F1 + relief circulars)

    def intimation(self, claim_no: str) -> dict:
        c = self.claim(claim_no)
        pol = self.policy(c["policy_no"])
        v = self.version_of_policy(pol)
        n, unit = self.wording(v)["intimation"]
        loss, intim = d(c["loss_date"]), d(c["intimation_date"])
        gap_days = (intim - loss).days
        limit_days = n / 24 if unit == "hours" else n
        sources = [f"{self.wfile(v)}, clause F1", "database: claims, policies"]
        on_time = gap_days <= limit_days if unit == "days" else gap_days <= max(1, n // 24)
        relief = None
        for circ in self.kb.circulars:
            for e in circ["effects"]:
                if e["kind"] != "relief_intimation":
                    continue
                if circ.get("flood") and not c["cause"].startswith("flood"):
                    continue
                if circ["cities"] and c["loss_city"] not in circ["cities"]:
                    continue
                if e["loss_from"] and not (e["loss_from"] <= loss <= e["loss_to"]):
                    continue
                if not self.kb.circular_in_force(circ, intim) and not self.kb.circular_in_force(circ, TODAY):
                    continue
                relief = (circ, e)
        if relief:
            circ, e = relief
            on_time = gap_days <= e["days"]
            sources.insert(0, f"{circ['file']}, paragraph {e['para']}")
        return {"claim": c, "version": v, "limit": f"{n} {unit}", "gap_days": gap_days, "on_time": on_time,
                "relief": relief, "sources": sources}

    # ------------------------------------------------ garages (register + bulletins, manual 12.1)

    def garage_status(self, gid: str, on: dt.date) -> dict:
        reg = self.kb.garage_register["garages"].get(gid)
        events = []
        for e in self.kb.garage_events:
            if e["garage"] != gid:
                continue
            if e["kind"] == "correction":
                for prev in events:
                    if prev["date"] == e["replaces"] and prev["kind"] == "cashless":
                        prev["date"], prev["corrected_by"] = e["date"], e["file"]
                continue
            if any(x["date"] == e["date"] and x["kind"] == e["kind"] for x in events):
                continue  # the same event repeated in a later bulletin: keep the first report
            events.append(dict(e))
        events.sort(key=lambda e: e["date"])
        past = [e for e in events if e["date"] <= on]
        reg_file = getattr(self.kb, "garage_register_file", "07_Network_Garages.xlsx")
        if past:
            last = past[-1]
            cashless = last["kind"] == "cashless"
            src = [f"{last['file'].join(['11_Weekly_Bulletins/', ''])}", f"{reg_file}, sheet Network"]
            why = f"{'back in / joined' if cashless else 'suspended from'} the cashless network from {fmt_date(last['date'])}"
        elif reg:
            cashless = reg["cashless"]
            src = [f"{reg_file}, sheet Network"]
            why = f"{'listed as cashless' if cashless else 'listed as not cashless'} in the network register as of {fmt_date(self.kb.garage_register['as_of'])}"
        else:
            cashless, src, why = None, [], "not in the network register or any bulletin"
        g = self.db.one("SELECT * FROM garages WHERE garage_id=?", (gid,))
        return {"garage": gid, "on": on, "cashless": cashless, "why": why, "sources": src, "events": events, "record": g, "register": reg}

    # ------------------------------------------------ towing (manual 7.3 + Annexure C)

    def towing_limit(self, city: str | None, on: dt.date) -> dict:
        man = self.kb.manual
        metro = city in man.get("metro_cities", []) if city else None
        key = "metro" if metro else "non_metro"
        limit = man["towing"][key]
        src = [f"{self.kb.manual_file}, section 7.3", f"{self.kb.manual_file}, section 1.14"]
        applied, ignored = None, []
        for e in man.get("endorsements", []):
            if e["Amends"].strip() != "7.3":
                continue
            ch = e["Change"].lower()
            scope = "non_metro" if "outside" in ch else "metro" if "within" in ch else None
            if scope != key:
                continue
            import re
            m = re.search(r"₹\s*([\d,]+)", e["Change"])
            if e["state"] == "approved" and e["effective"] and e["effective"] <= on and m:
                limit, applied = int(m.group(1).replace(",", "")), e
            else:
                ignored.append(e)
        if applied:
            src.insert(0, f"{self.kb.manual_file}, section 7.3 as amended by Annexure C endorsement {applied['No.']}")
        return {"city": city, "metro": metro, "limit": limit, "applied": applied, "ignored": ignored, "sources": src}

    # ------------------------------------------------ photo-assessment limit (SOP 4 + circular chain)

    def photo_settlement(self, claim_no: str, on: dt.date) -> dict | None:
        """A relief circular can let a flood claim in its region be settled on photographs when the assessed
        payable amount (not the garage estimate) is within a limit, e.g. LS/CL/2026/41 paragraph 3."""
        c = self.claim(claim_no)
        if not c or not c["cause"].startswith("flood"):
            return None
        loss = d(c["loss_date"])
        for circ in sorted(self.kb.circulars, key=lambda x: x["date"] or dt.date.min, reverse=True):
            for e in circ["effects"]:
                if e["kind"] != "photo_settle_payable":
                    continue
                if circ["cities"] and c["loss_city"] not in circ["cities"]:
                    continue
                if e["loss_from"] and not (e["loss_from"] <= loss <= e["loss_to"]):
                    continue
                if not self.kb.circular_in_force(circ, on):
                    continue
                return {"circular": circ, "limit": e["limit"], "para": e["para"],
                        "source": f"{circ['file']}, paragraph {e['para']}"}
        return None

    def photo_limit(self, claim_class: str, on: dt.date) -> dict:
        limit = self.kb.sop.get("photo_limit")
        src = [f"{self.kb.sop_file}, section 4"]
        chain = []
        for circ in sorted(self.kb.circulars, key=lambda c: c["date"] or dt.date.min):
            for e in circ["effects"]:
                if e["kind"] != "photo_limit" or (e["claim_class"] not in ("any", claim_class)):
                    continue
                active = self.kb.circular_in_force(circ, on) and (not e["from"] or e["from"] <= on)
                chain.append((circ, e, active))
                if active:
                    limit, src = e["limit"], [f"{circ['file']}, paragraph {e['para']}"] + src
        return {"limit": limit, "chain": chain, "sources": src}
