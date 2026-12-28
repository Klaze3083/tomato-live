#!/usr/bin/env python3
"""Exercise a Tomato Live evaluation server you control. Python 3.10+ standard library.

Set PAYMENT_WEBHOOK_SECRET in your shell first. Do not target a production server.
python3 tomato_sim.py --demo
python3 tomato_sim.py --orders 200 --riders 100 --seconds 80
python3 tomato_sim.py --orders 300 --riders 100 --seconds 120

Default URL http://localhost:8080. Supply --url https://YOUR-TEST-HOST for deployment.
The brief leaves the creation and status bodies unspecified. Adjust the two
builders below to match your published OpenAPI. IDs, tokens, statuses, totals
and the webhook format otherwise follow the supplied contract. Use integer
minor units for total. The speed and trips are synthetic, not road routing.
"""
import argparse
import collections
import concurrent.futures as cf
import hashlib
import hmac
import http.client
import json
import math
import os
import ssl
import sys
import threading
import time
import urllib.parse
import uuid

CENTER = {"lat": 30.964, "lng": 76.473}


def create_body(restaurant_id, i):
    return {"restaurant_id": restaurant_id,
            "items": [{"item_id": "meal", "quantity": 1}],
            "delivery_location": point(i, 37)}


def status_body(status):
    return {"status": status}


def point(i, step):
    angle = i * 2.39996 + step * 0.075
    radius = 0.0018 + (i % 9) * 0.00043
    return {"lat": round(CENTER["lat"] + radius * math.cos(angle), 6),
            "lng": round(CENTER["lng"] + 1.16 * radius * math.sin(angle), 6)}


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign(secret, raw, stamp):
    digest = hmac.new(secret, str(stamp).encode("ascii") + b"." + raw, hashlib.sha256)
    return f"t={stamp},v1={digest.hexdigest()}"


class Run:
    def __init__(self, opts, secret):
        self.opts, self.secret = opts, secret
        self.url = urllib.parse.urlsplit(opts.url)
        if (self.url.scheme not in ("http", "https") or not self.url.hostname or
                self.url.username or self.url.query or self.url.fragment):
            raise ValueError("Supply an HTTP(S) server base URL without credentials or query.")
        self.local = threading.local()
        self.tls = ssl.create_default_context() if self.url.scheme == "https" else None
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.actors = {}
        self.ready, self.winners, self.pending, self.delivered = {}, {}, {}, set()
        self.first_seen = {}
        self.errors = collections.Counter()
        self.calls = collections.Counter()
        self.peak, self.double, self.over, self.pings = 0, 0, 0, 0

    def conn(self, timeout=10):
        if self.tls:
            return http.client.HTTPSConnection(self.url.hostname, self.url.port,
                                               timeout=timeout, context=self.tls)
        return http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=timeout)

    def call(self, path, token=None, body=None, *, headers=None, codes=(200, 201, 202, 204)):
        payload = encode(body) if body is not None and not isinstance(body, bytes) else body
        h = {"Accept": "application/json", **(headers or {})}
        if token:
            h["Authorization"] = "Bearer " + token
        if payload is not None:
            h["Content-Type"] = "application/json"
        method = "GET" if payload is None else "POST"
        if not hasattr(self.local, "conn"):
            self.local.conn = self.conn()
        c = self.local.conn
        try:
            c.request(method, self.url.path.rstrip("/") + path, payload, h)
            r = c.getresponse()
            data = r.read()
        except Exception:
            c.close()
            raise
        with self.lock:
            self.calls[r.status] += 1
        if r.status not in codes:
            raise RuntimeError(f"{method} {path} returned HTTP {r.status}")
        if self.opts.demo and (r.status >= 400 or path.endswith("/accept")):
            print(f"  {r.status}  {method} {path}", flush=True)
        return json.loads(data) if data and r.status < 300 else {}

    def error(self, exc):
        with self.lock:
            self.errors[str(exc)] += 1
            if sum(self.errors.values()) <= 6:
                print("ERROR", str(exc), file=sys.stderr, flush=True)

    def status(self, oid, token, state, **kw):
        return self.call(f"/api/orders/{oid}/status", token, status_body(state), **kw)

    def ping(self, rider, i, step):
        self.call(f"/api/riders/{rider['id']}/location", rider["token"], point(i, step))
        with self.lock:
            self.pings += 1

    def seed(self):
        n = self.opts.riders
        self.actors = self.call("/api/eval/actors", body={
            "riders": n, "customers": min(100, self.opts.orders),
            "restaurants": min(5, self.opts.orders), "near": CENTER,
            "rider_capacity": self.opts.capacity})
        riders = self.actors["riders"]
        if len(riders) != n or any(r["capacity"] != self.opts.capacity for r in riders):
            raise ValueError("Unexpected rider count or capacity from /api/eval/actors")
        with cf.ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(lambda p: self.ping(p[1], p[0], 0), enumerate(riders)))

    def prepare(self, i):
        customers, restaurants = self.actors["customers"], self.actors["restaurants"]
        customer, rest = customers[i % len(customers)], restaurants[i % len(restaurants)]
        body = create_body(rest["id"], i)
        key = {"Idempotency-Key": str(uuid.uuid4())}
        def post():
            return self.call("/api/orders", customer["token"], body, headers=key)
        order = post()
        oid = order["id"]
        if order["status"] != "PLACED":
            raise ValueError("Expected a new PLACED order")
        if self.opts.demo:
            print(f"Order {oid}, total {order['total']}", flush=True)
            if post()["id"] != oid:
                raise ValueError("Duplicate creation returned a different ID")
            print("  Idempotent retry returned the same order ID", flush=True)
            self.status(oid, rest["token"], "ACCEPTED", codes=(400, 402, 409, 422))
        raw = encode({"id": str(uuid.uuid4()), "type": "payment.succeeded",
                      "data": {"order_id": oid, "amount": order["total"]}})
        ts = int(time.time())
        def webhook(header, **kw):
            return self.call("/api/payments/webhook", body=raw, headers={"X-Signature": header}, **kw)
        if self.opts.demo:
            webhook(f"t={ts},v1=" + "0"*64, codes=(400, 401, 403))
        signed = sign(self.secret, raw, ts)
        webhook(signed)
        if self.opts.demo:
            webhook(signed, codes=(400, 401, 403, 409, 422))
            threading.Thread(target=self.stream, args=(oid, customer["token"]), daemon=True).start()
        self.status(oid, rest["token"], "ACCEPTED")
        # Mark the time just before the READY request. It includes HTTP latency.
        with self.lock:
            self.ready[oid] = time.monotonic()
        self.status(oid, rest["token"], "READY")
        if self.opts.demo:
            print("READY. Waiting 30 seconds for the first offer to expire.", flush=True)
        return oid

    def stream(self, oid, token):
        c = self.conn(50)
        try:
            c.request("GET", self.url.path.rstrip("/") + f"/api/orders/{oid}/track",
                      headers={"Authorization": "Bearer " + token, "Accept": "text/event-stream"})
            r = c.getresponse()
            if r.status != 200 or "text/event-stream" not in r.getheader("Content-Type", ""):
                raise RuntimeError(f"SSE failed with HTTP {r.status}")
            while not self.stop.is_set():
                line = r.readline()
                if not line:
                    break
                if line.startswith(b"data:"):
                    print("  SSE", line[5:].strip().decode()[:450], flush=True)
                    self.sse_seen = True
        except Exception as e:
            if not self.stop.is_set():
                self.error(e)
        finally:
            c.close()

    def offers(self, r):
        return self.call(f"/api/riders/{r['id']}/offers", r["token"])["offers"]

    def accept(self, rider, offer, **kw):
        self.call(f"/api/riders/{rider['id']}/offers/{offer['offer_id']}/accept",
                  rider["token"], {}, **kw)

    def demo(self):
        self.sse_seen = False
        oid = self.prepare(0)
        start = time.monotonic()
        first, next_ping, step, won = None, start, 0, None
        while time.monotonic() - start < 50 and won is None:
            if time.monotonic() >= next_ping:
                step += 1
                for i, r in enumerate(self.actors["riders"]):
                    self.ping(r, i, step)
                next_ping += 5
            for rider in self.actors["riders"]:
                for off in self.offers(rider):
                    if off["order_id"] != oid:
                        continue
                    if first is None:
                        first = (rider, off)
                        print("First rider", rider["id"], "ignores the offer", flush=True)
                    elif off["offer_id"] != first[1]["offer_id"]:
                        if rider["id"] == first[0]["id"]:
                            raise ValueError("First rider offered again before second rider")
                        elapsed = time.monotonic() - self.ready[oid]
                        if elapsed < 30:
                            raise ValueError("Second offer appeared before the 30-second deadline")
                        print("Reoffered %.1f s after READY request" % elapsed, flush=True)
                        self.accept(*first, codes=(400, 403, 404, 409, 410, 422))
                        self.accept(rider, off)
                        won = rider
                        break
                if won is not None:
                    break
            if won is None:
                time.sleep(0.45)
        if won is None:
            raise ValueError("No offer for the second rider within 50 seconds")
        self.status(oid, won["token"], "PICKED_UP")
        customer = self.actors["customers"][0]["token"]
        rider_index = self.actors["riders"].index(won)
        origin = point(rider_index, step)
        dest = create_body(self.actors["restaurants"][0]["id"], 0).get("delivery_location", point(0, 37))
        for progress in (0.4, 0.85):
            time.sleep(5)
            position = {k: round(origin[k] + progress * (dest[k] - origin[k]), 6)
                        for k in ("lat", "lng")}
            self.call(f"/api/riders/{won['id']}/location", won["token"], position)
        try:
            self.check_support(oid, customer, won["id"])
        finally:
            self.status(oid, won["token"], "DELIVERED")
        time.sleep(1)
        if self.call(f"/api/orders/{oid}", customer)["status"] != "DELIVERED":
            raise ValueError("The final order status was not DELIVERED")
        if not self.sse_seen or self.errors:
            raise ValueError("Check SSE stream and errors")
        print("DELIVERED. Support matched the assigned order.")

    def check_support(self, oid, customer, rider_id):
        questions = [("Where is my order?", "get_order_status")]
        if self.opts.require_model:
            questions.append(("Why is it late?", "get_delay_reason"))
        for question, tool in questions:
            answer = self.call("/api/support/ask", customer, {"order_id": oid, "question": question})
            order = answer["order"]
            print("  Support", answer["source"], answer["tool"], answer["answer"], flush=True)
            if self.opts.require_model and answer["source"] != "model":
                raise ValueError("Model selection unavailable. Check support fallback logs.")
            if answer["tool"] != tool or order["id"] != oid or order["status"] != "PICKED_UP":
                raise ValueError("Support returned the wrong tool, order or status")
            if order["rider_id"] != rider_id or order["eta_seconds"] is None:
                raise ValueError("Support missed the assigned rider or current ETA")
            # The expired offer was replaced. This rider just pinged and picked up.
            if tool == "get_delay_reason" and answer["delay_code"] != "UNKNOWN":
                raise ValueError("Unexpected delay reason after reassignment")

    def ride(self, i, rider):
        trips = {}
        rid, token = rider["id"], rider["token"]
        step, next_ping = 0, time.monotonic() + 4.5
        if self.stop.wait(i / self.opts.riders * min(self.opts.poll, 1)):
            return
        while not self.stop.is_set():
            try:
                now = time.monotonic()
                if now >= next_ping:
                    step += 1
                    self.ping(rider, i, step)
                    next_ping = now + 5
                for oid, (when, state) in list(trips.items()):
                    if when > time.monotonic():
                        continue
                    self.status(oid, token, state)
                    if state == "PICKED_UP":
                        trips[oid] = (time.monotonic() + self.opts.trip, "DELIVERED")
                    else:
                        del trips[oid]
                        with self.lock:
                            self.delivered.add(oid)
                            self.pending.pop(oid, None)
                for offer in self.offers(rider):
                    oid = offer["order_id"]
                    with self.lock:
                        if oid not in self.ready:
                            continue
                        self.first_seen.setdefault(oid, time.monotonic() - self.ready[oid])
                    self.accept(rider, offer)
                    with self.lock:
                        if oid in self.winners:
                            self.double += 1
                            continue
                        self.winners[oid] = rid
                        self.pending[oid] = rid
                        trips[oid] = (time.monotonic() + 2, "PICKED_UP")
                        self.peak = max(self.peak, len(trips))
                        self.over += int(len(trips) > rider["capacity"])
            except Exception as exc:
                self.error(exc)
            self.stop.wait(self.opts.poll)

    def simulate(self):
        n, count = self.opts.riders, self.opts.orders
        with cf.ThreadPoolExecutor(max_workers=n) as riders:
            workers = [riders.submit(self.ride, i, r) for i, r in enumerate(self.actors["riders"])]
            try:
                with cf.ThreadPoolExecutor(max_workers=16) as creators:
                    start = time.monotonic()
                    jobs = []
                    for i in range(count):
                        due = start + self.opts.seconds * i / count
                        time.sleep(max(0.0, due - time.monotonic()))
                        if i and i % 50 == 0:
                            print(f"Submitted {i} in {time.monotonic()-start:.1f}s, "
                                  f"delivered {len(self.delivered)}", flush=True)
                        jobs.append(creators.submit(self.prepare, i))
                    submitted = time.monotonic() - start
                    prepared = 0
                    for job in jobs:
                        try:
                            job.result()
                            prepared += 1
                        except Exception as exc:
                            self.error(exc)
                    print(f"READY confirmed {prepared}/{count} in {time.monotonic()-start:.1f}s", flush=True)
                ready_done = time.monotonic()
                end = ready_done + self.opts.drain
                while time.monotonic() < end and len(self.delivered) < prepared:
                    time.sleep(0.25)
                drained = time.monotonic()
            finally:
                self.stop.set()
            for worker in workers:
                worker.result()
        seen = sorted(self.first_seen.values())
        def pct(p):
            return round(seen[math.ceil(p * len(seen)) - 1], 3) if seen else None
        # These are client observations. Verify invariants independently in SQL.
        print(json.dumps({"created_and_ready": prepared, "accepted": len(self.winners),
                          "submission_seconds": round(submitted, 2),
                          "ready_seconds": round(ready_done - start, 2),
                          "drain_seconds": round(drained - ready_done, 2),
                          "elapsed_seconds": round(drained - start, 2),
                          "delivered": len(self.delivered), "pings": self.pings,
                          "observed_peak_per_rider": self.peak,
                          "observed_duplicate_accepts": self.double,
                          "observed_capacity_violations": self.over,
                          "ready_request_to_first_poll_seconds_p50": pct(.50),
                          "ready_request_to_first_poll_seconds_p95": pct(.95),
                          "sample_count": len(seen), "http_statuses": dict(self.calls),
                          "errors": sum(self.errors.values())}, indent=2))
        if self.errors or self.double or self.over or len(self.delivered) != count:
            raise RuntimeError("Run incomplete or violations observed. Inspect logs and database.")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--demo", action="store_true", help="single order, timeout, late accept, tracking and support")
    p.add_argument("--require-model", action="store_true",
                   help="Check both demo support questions and fail on fallback. API charges may apply.")
    p.add_argument("--orders", type=int, default=200)
    p.add_argument("--riders", type=int, default=100)
    p.add_argument("--center", type=float, nargs=2, metavar=("LAT", "LNG"),
                   help="Use a separate pickup area for each evaluation run")
    p.add_argument("--capacity", type=int, default=2)
    p.add_argument("--seconds", type=float, default=80, help="creation window in seconds")
    p.add_argument("--trip", type=float, default=12, help="seconds between pickup and delivery")
    p.add_argument("--poll", type=float, default=1, help="offer polling interval per rider in seconds")
    p.add_argument("--drain", type=float, default=90, help="extra time to complete orders")
    opts = p.parse_args()
    if opts.require_model and not opts.demo:
        p.error("--require-model needs --demo")
    if opts.center:
        CENTER.update(lat=opts.center[0], lng=opts.center[1])
    if opts.demo:
        opts.orders, opts.riders = 1, 2
    if min(opts.orders, opts.riders, opts.capacity, opts.poll, opts.drain) <= 0 or min(opts.seconds, opts.trip) < 0:
        p.error("Use positive counts and times. --seconds and --trip can also be zero.")
    secret = os.getenv("PAYMENT_WEBHOOK_SECRET")
    if not secret:
        p.error("Set PAYMENT_WEBHOOK_SECRET to the eval webhook secret.")
    run = Run(opts, secret.encode())
    try:
        run.seed()
        if opts.demo:
            run.demo()
        else:
            run.simulate()
    finally:
        run.stop.set()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, RuntimeError, OSError, http.client.HTTPException) as exc:
        sys.exit(f"FAIL: {exc}")
