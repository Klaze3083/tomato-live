"""Start two probe jobs and read their SSE stream. Run only against your own environment."""
import argparse
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Redirect blocked. Use the final production URL and check access controls.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base_url")
    args = p.parse_args()
    url = args.base_url.rstrip("/")
    u = urlsplit(url)
    if (not u.hostname or u.username is not None or u.query or u.fragment or u.path or
            not (u.scheme == "https" or (u.scheme == "http" and u.hostname in {"localhost", "127.0.0.1"}))):
        p.error("Provide an HTTPS origin or a local development origin")
    token = os.getenv("PROBE_TOKEN", "")
    if len(token) < 32:
        p.error("Set the same PROBE_TOKEN (at least 32 characters) locally and on the test deployment")
    headers = {"Authorization": "Bearer " + token}
    client = build_opener(DirectOnly())
    with client.open(Request(url + "/_probe/start", data=b"", headers=headers), timeout=28) as r:
        pid = UUID(json.load(r)["probe_id"])
    started = time.monotonic()
    first = None
    count = 0
    with client.open(Request(url + "/_probe/" + str(pid), headers=headers), timeout=90) as r:
        if r.headers.get_content_type() != "text/event-stream":
            raise ValueError("Expected an SSE response")
        for line in r:
            if not line.startswith(b"data:"):
                continue
            elapsed = time.monotonic() - started
            data = json.loads(line[5:])
            if first is None:
                first = elapsed
            count += 1
            print(f"+{elapsed:.1f}s  {data}", flush=True)
            a, b = data["immediate_s"], data["delayed_s"]
            if a is not None and b is not None:
                if b < 30:
                    raise ValueError("Delayed delivery occurred before 30 seconds")
                if count < 2 or elapsed - first < 1:
                    raise ValueError("Stream timing inconclusive. Check buffering and repeat.")
                print("Probe completed. Review the measured times. Run order tests separately.")
                return
    raise ValueError("Missing delivery. Inspect Vercel queue logs and database configuration.")


if __name__ == "__main__":
    try:
        main()
    except (HTTPError, URLError, OSError, ValueError, KeyError) as exc:
        sys.exit(f"Probe failed: {exc}")
