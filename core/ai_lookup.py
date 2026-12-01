"""Shared AI Lookup Names/Branch Name matching helpers for the Missing Ship-To and
Customer/Ship-To Mismatch tabs -- mirrors rgmc-worker-pool's so_import_worker.py tier
exactly (_build_ai_lookup_name_map/_build_ai_lookup_branch_map/_normalize_lookup_text),
so a suggestion surfaced here means the exact same thing it would if the worker pool
had resolved the order automatically. Duplicated rather than shared as a library since
these are two separate repos/services -- same convention core/config.py's
_COMPANY_KEYWORD_MAP already follows.
"""
import requests
from core.http_clients import _bc_api, _proxy_json


def _normalize_lookup_text(value: str | None) -> str:
    return (value or "").strip().upper().replace(" ", "")


def fetch_ai_lookup_name_map(company: str) -> dict[str, str]:
    """Upper-cased exact customer name -> customerNumber, for every BC AI Lookup Name
    row whose name resolves to exactly one customerNumber. A name split across more
    than one Customer record is dropped entirely -- never guessed, same as the worker
    pool's own ambiguity rule."""
    try:
        resp = _bc_api("GET", "/bc/custom/v2/ai-lookup-names", params={"company": company})
        body, status_code = _proxy_json(resp)
    except requests.RequestException:
        return {}
    if status_code != 200:
        return {}
    by_name: dict[str, set[str]] = {}
    for r in body.get("data") or []:
        name = (r.get("name") or "").strip().upper()
        customer_no = (r.get("customerNumber") or "").strip()
        if name and customer_no:
            by_name.setdefault(name, set()).add(customer_no)
    return {name: next(iter(nos)) for name, nos in by_name.items() if len(nos) == 1}


def fetch_ai_lookup_branch_map(company: str) -> dict[str, list[dict]]:
    """customerNumber -> [{"code", "name", "customerNumber", "_aiLookupBranchName"}, ...]
    for every ship-to address with a non-blank aiLookupBranchName, across the whole
    company (one call, reused for every order checked -- same pre-fetch-once pattern
    the worker pool and api_apply_known_overrides's own overrides fetch already use)."""
    try:
        resp = _bc_api("GET", "/bc/custom/v2/ship-to-addresses", params={"company": company})
        body, status_code = _proxy_json(resp)
    except requests.RequestException:
        return {}
    if status_code != 200:
        return {}
    by_customer: dict[str, list[dict]] = {}
    for r in body.get("data") or []:
        branch_name = (r.get("aiLookupBranchName") or "").strip()
        customer_no = (r.get("customerNumber") or "").strip()
        if not branch_name or not customer_no:
            continue
        by_customer.setdefault(customer_no, []).append({
            "code": r.get("code") or "", "name": r.get("name") or "",
            "customerNumber": customer_no, "_aiLookupBranchName": branch_name,
        })
    return by_customer


def suggest_ai_lookup_shipto(
    name_map: dict[str, str], branch_map: dict[str, list[dict]],
    customer_name: str | None, branch_text: str | None,
) -> dict | None:
    """{"code", "name", "customerNumber", "source"} if exactly one ship-to under this
    customer's AI Lookup Branch Name fuzzy-matches branch_text, else None.

    Same rule so_import_worker.py's _create_order uses: an exact customer-name match
    first, scoped to ONE resolved customer, THEN a fuzzy (substring, space-insensitive)
    branch match against only that customer's own ship-tos -- never compared across
    different customers. That scoping is what keeps this safe from the 2026-10-22
    cross-customer incident documented in so_import_worker.py (two unrelated customers
    sharing a branch name, e.g. both having a "San Rafael" branch) -- see that file's
    own comment for the full story.
    """
    customer_no = name_map.get((customer_name or "").strip().upper())
    if not customer_no:
        return None
    branch_norm = _normalize_lookup_text(branch_text)
    if not branch_norm:
        return None
    matches = [
        s for s in branch_map.get(customer_no, [])
        if _normalize_lookup_text(s["_aiLookupBranchName"]) in branch_norm
    ]
    if len(matches) != 1:
        return None
    m = matches[0]
    return {
        "code": m["code"], "name": m["name"], "customerNumber": m["customerNumber"],
        "source": "AI Lookup Names/Branch Name",
    }
