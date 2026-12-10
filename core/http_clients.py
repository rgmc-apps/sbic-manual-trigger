"""Thin proxy helpers to the two backend services this app talks to: rgmc-bc-api (BC/Firestore) and rgmc-gcp-api (MSSQL/BigQuery)."""
import time
import requests
from flask import jsonify
from .config import BC_API_BASE, GCP_API_BASE, API_TIMEOUT

# Both backends return a clean 502/503/504 far more often than they raise a raw
# connection error — confirmed repeatedly live (rgmc-gcp-api's own BigQuery-backed
# routes in particular: "BigQuery read timed out after 120s" comes back as a real
# 504 response, not a dropped connection). Retrying THAT is safe regardless of HTTP
# method, since it means the upstream gateway/service gave up before completing the
# request — nothing was written. A raw request-level exception (timeout, connection
# reset) is murkier for a non-GET call (the write may have already landed
# server-side with only the response lost in transit), so that's only retried for
# GET, where a retry is inherently safe either way.
# shortcut: fixed attempt count/backoff regardless of which timeout a caller passed
# (API_TIMEOUT vs BQ_PROXY_TIMEOUT) — if the slow BigQuery-backed routes ever need a
# shorter retry budget than this, give _request_with_retry its own max-attempts kwarg.
_RETRYABLE_STATUS = (502, 503, 504)
_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = 1.5
# A failed attempt that already burned most of its own timeout budget before failing
# (a clean 5xx or a raised timeout exception) is a deterministic slow call, not a
# transient blip — confirmed live against /bigquery_routes/document-ai/search
# (int_document_ai is a dbt VIEW that re-scans its entire history on every call, per
# rgmc-worker-pool's bigquery_bridge.py, so the same query takes roughly the same long
# time every time). Retrying that just re-runs the same slow work and multiplies the
# wait for no benefit — a 93s single-day search could become a 280s+ wait across 3
# attempts. Only retry a failure that arrived FAST (a real transient gateway hiccup).
_SLOW_FAILURE_FRACTION = 0.5


def _request_with_retry(method: str, url: str, **kwargs) -> requests.Response:
    timeout = kwargs.get("timeout", API_TIMEOUT)
    for attempt in range(_RETRY_ATTEMPTS):
        last_attempt = attempt == _RETRY_ATTEMPTS - 1
        started = time.monotonic()
        try:
            resp = requests.request(method, url, **kwargs)
        except requests.RequestException:
            elapsed = time.monotonic() - started
            if method.upper() != "GET" or last_attempt or elapsed >= timeout * _SLOW_FAILURE_FRACTION:
                raise
            time.sleep(_RETRY_BACKOFF_SECONDS)
            continue
        elapsed = time.monotonic() - started
        if (
            resp.status_code in _RETRYABLE_STATUS
            and not last_attempt
            and elapsed < timeout * _SLOW_FAILURE_FRACTION
        ):
            time.sleep(_RETRY_BACKOFF_SECONDS)
            continue
        return resp


def _bc_api(method: str, path: str, **kwargs):
    # setdefault, not a hardcoded kwarg — a caller passing its own timeout= used to
    # collide with this one ("got multiple values for keyword argument 'timeout'"),
    # which is exactly why every route was stuck at API_TIMEOUT with no way to ask for
    # longer on a call that's known to need it (e.g. BigQuery queries — see _gcp_api's
    # document-ai/search caller).
    kwargs.setdefault("timeout", API_TIMEOUT)
    return _request_with_retry(method, f"{BC_API_BASE}{path}", **kwargs)


def _gcp_api(method: str, path: str, **kwargs):
    kwargs.setdefault("timeout", API_TIMEOUT)
    return _request_with_retry(method, f"{GCP_API_BASE}{path}", **kwargs)


def _proxy_json(resp: requests.Response):
    """Return (body, status) for a proxied response, tolerating a non-JSON error body."""
    try:
        body = resp.json()
    except Exception:
        body = {"error": resp.text}
    return body, resp.status_code


def _bc_proxy_get_json(path: str, params: dict | None = None):
    """GET path via _bc_api and hand the proxied JSON straight back as a Flask response
    tuple — the fetch+jsonify+network-error shape repeated across every list/search/
    history endpoint that just forwards BC's response with no extra processing."""
    try:
        resp = _bc_api("GET", path, params=params or {})
        body, status_code = _proxy_json(resp)
        return jsonify(body), status_code
    except requests.RequestException as exc:
        return jsonify({"error": f"Could not reach rgmc-bc-api: {exc}"}), 502
