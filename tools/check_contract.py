#!/usr/bin/env python3
"""Read-only comparison of the published OpenAPI routes with the Tomato Live brief."""
import argparse
import json
import re
import sys
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROUTES = (
    ("POST", "/api/orders"),
    ("POST", "/api/orders/{id}/status"),
    ("POST", "/api/riders/{id}/location"),
    ("POST", "/api/riders/{id}/offers/{offerId}/accept"),
    ("GET", "/api/orders/{id}"),
    ("GET", "/api/orders/{id}/track"),
    ("POST", "/api/eval/actors"),
    ("GET", "/api/riders/{id}/offers"),
    ("POST", "/api/payments/webhook"),
    ("POST", "/api/support/ask"),
)
HEADERS = {"/api/orders": "Idempotency-Key", "/api/payments/webhook": "X-Signature"}


def normalized(path):
    return re.sub(r"\{[^/{}]+\}", "{}", path)


def compare(spec):
    paths = spec.get("paths", {})
    failures, warnings = [], []
    if not isinstance(paths, dict):
        raise ValueError("Expected an OpenAPI paths object")
    for method, path in ROUTES:
        matches = [key for key in paths if normalized(key) == normalized(path)
                   and method.lower() in paths[key]]
        if not matches:
            failures.append(f"missing {method} {path}")
            continue
        match = path if path in matches else matches[0]
        if path != match:
            warnings.append(f"{method} {match} uses different parameter names from {path}")
        entry = paths[match]
        op = entry[method.lower()]
        if path in HEADERS:
            params = entry.get('parameters', []) + op.get('parameters', [])
            if not any(p.get("in") == "header" and p.get("name", "").lower() ==
                       HEADERS[path].lower() for p in params):
                warnings.append(f"Check {HEADERS[path]} on {path} manually, including any references")
        if path.endswith("/track"):
            content = op.get("responses", {}).get("200", {}).get("content", {})
            if "text/event-stream" not in content:
                warnings.append("Confirm GET tracking returns text/event-stream and document it")
    return failures, warnings


def fetch(url):
    req = Request(url, headers={"User-Agent": "TomatoLive-Contract-Check/1"})
    with urlopen(req, timeout=12) as response:
        data = response.read(5_000_001)
        if len(data) > 5_000_000 or not data:
            raise ValueError("Unexpected document size")
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="Base URL of your own evaluation deployment")
    parser.add_argument("--schema", default="/openapi.json", help="Path to the published JSON schema")
    opts = parser.parse_args()
    parts = urlsplit(opts.url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or
            parts.username is not None or parts.query or parts.fragment):
        parser.error("Use a plain HTTP(S) base URL without credentials, query or fragment")
    base = opts.url.rstrip("/")
    page = fetch(base + "/docs")
    if b"swagger" not in page.lower() and b"openapi" not in page.lower() and b"redoc" not in page.lower():
        print("REVIEW /docs returned content without a known documentation marker.")
    spec = json.loads(fetch(base + "/" + opts.schema.lstrip("/")))
    if not isinstance(spec, dict) or "paths" not in spec:
        raise ValueError("No OpenAPI paths in the response")
    failures, warnings = compare(spec)
    for issue in failures:
        print("MISSING", issue)
    for warning in warnings:
        print("REVIEW", warning)
    print(f"{len(ROUTES)-len(failures)}/{len(ROUTES)} required method and route shapes found.")
    print("Route check only. Verify tool names, bodies, access, behavior and private browsing separately.")
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, AttributeError, TypeError, KeyError) as e:
        sys.exit(f"Cannot check documentation: {e}")
