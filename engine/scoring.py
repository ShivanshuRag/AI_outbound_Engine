from __future__ import annotations

from typing import Any


def score_company(company: dict[str, Any], config: dict[str, Any] | None = None) -> tuple[int, str, list[str]]:
    """Transparent rule-based ICP score. Tune weights in config; never invent missing data."""
    cfg = config or {}
    target_industries = {x.strip().lower() for x in cfg.get("target_industries", ["saas", "software", "information technology"])}
    target_countries = {x.strip().lower() for x in cfg.get("target_countries", ["united states", "usa", "us"])}
    min_employees = int(cfg.get("min_employees", 20))
    max_employees = int(cfg.get("max_employees", 1000))
    score = 0
    reasons: list[str] = []

    industry = str(company.get("industry") or "").lower()
    if industry and any(term in industry for term in target_industries):
        score += 25
        reasons.append("Industry matches target profile (+25)")
    elif industry:
        reasons.append("Industry does not match configured target industries (+0)")
    else:
        reasons.append("Industry missing (+0)")

    employees = company.get("employee_count")
    try:
        employees = int(employees) if employees not in (None, "", "nan") else None
    except (TypeError, ValueError):
        employees = None
    if employees is not None:
        if min_employees <= employees <= max_employees:
            score += 25
            reasons.append(f"Employee count is in range ({min_employees}–{max_employees}) (+25)")
        elif employees < min_employees:
            score += 8
            reasons.append("Company is smaller than target range (+8)")
        else:
            score += 12
            reasons.append("Company is larger than target range (+12)")
    else:
        reasons.append("Employee count missing (+0)")

    country = str(company.get("country") or "").lower()
    if country and any(term in country for term in target_countries):
        score += 15
        reasons.append("Geography matches target (+15)")
    elif country:
        score += 5
        reasons.append("Geography recorded but not a primary target (+5)")
    else:
        reasons.append("Country missing (+0)")

    if bool(company.get("hiring_signal")):
        score += 20
        reasons.append("Active hiring signal (+20)")
    else:
        reasons.append("No hiring signal recorded (+0)")

    funding = str(company.get("funding_stage") or "").lower()
    if funding and funding not in {"bootstrapped", "unknown", "none", "nan"}:
        score += 10
        reasons.append("Funding stage recorded (+10)")
    else:
        reasons.append("No qualifying funding stage recorded (+0)")

    if company.get("domain"):
        score += 5
        reasons.append("Company domain present (+5)")

    score = min(score, 100)
    tier = "A" if score >= 75 else "B" if score >= 50 else "C" if score >= 25 else "D"
    return score, tier, reasons


def score_payload(company: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
    score, tier, reasons = score_company(company, config)
    return {"score": score, "tier": tier, "reasons": reasons}
