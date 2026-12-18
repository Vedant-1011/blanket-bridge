"""Blanket donation API: one Lambda function for donor, shelter, volunteer and admin."""
import base64
import hmac
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from store import Conflict, make_store

ITEMS = ["blanket", "sweater", "jacket", "shawl", "woollen cap", "socks"]
COMFORT_C = 20          # below this, a night counts as cold
DEFAULT_COLDNESS = 5    # used when the weather service cannot be reached

store = make_store()
_weather_cache = {}     # city -> (fetched_at, temperature or None)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# ---------- helpers ----------

def text(body, field, limit=80):
    value = str(body.get(field) or "").strip()
    if not value:
        raise ApiError(400, f"{field} is required")
    if len(value) > limit:
        raise ApiError(400, f"{field} is too long (max {limit} characters)")
    return value


def whole_number(body, field):
    raw = str(body.get(field, "")).strip()
    if not (raw.isascii() and raw.isdigit()) or not 1 <= int(raw) <= 500:
        raise ApiError(400, f"{field} must be a whole number from 1 to 500")
    return int(raw)


def item_type(body):
    value = str(body.get("item") or "").strip().lower()
    if value not in ITEMS:
        raise ApiError(400, "item must be one of: " + ", ".join(ITEMS))
    return value


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id():
    return secrets.token_hex(6)


def city_key(city):
    return " ".join(city.lower().split())


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=2) as response:
        return json.load(response)


def night_low(city):
    """Forecast low for the coming night in an Indian city, or None."""
    if os.environ.get("WEATHER") == "off":
        return None
    key = city_key(city)
    cached = _weather_cache.get(key)
    # keep a good answer for an hour, retry a failed one after five minutes
    if cached and time.time() - cached[0] < (300 if cached[1] is None else 3600):
        return cached[1]
    low = None
    try:
        query = urllib.parse.urlencode({"name": city, "count": 1, "countryCode": "IN"})
        place = fetch_json("https://geocoding-api.open-meteo.com/v1/search?" + query)["results"][0]
        query = urllib.parse.urlencode({
            "latitude": place["latitude"], "longitude": place["longitude"],
            "daily": "temperature_2m_min", "timezone": "Asia/Kolkata", "forecast_days": 2,
        })
        forecast = fetch_json("https://api.open-meteo.com/v1/forecast?" + query)
        low = round(forecast["daily"]["temperature_2m_min"][1])  # [1] = early tomorrow
    except Exception as error:  # weather must never break the app
        print(f"weather lookup failed for {city!r}: {error}")
    _weather_cache[key] = (time.time(), low)
    return low


def ranked_requests():
    """All requests, most urgent first: unclaimed shortfall x coldness."""
    rows = store.list("request")
    for row in rows:
        low = night_low(row["city"])
        coldness = DEFAULT_COLDNESS if low is None else max(COMFORT_C - low, 1)
        row["night_low"] = low
        row["urgency"] = row["open"] * coldness
    return sorted(rows, key=lambda r: (-r["urgency"], r["created"]))


def without(row, *private):
    return {k: v for k, v in row.items() if k not in private}


def is_admin(headers):
    expected = os.environ.get("ADMIN_KEY", "")
    given = headers.get("x-admin-key", "")
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


# ---------- donor and shelter ----------

def add_donation(body):
    quantity = whole_number(body, "quantity")
    row = {
        "id": new_id(), "created": now(), "item": item_type(body),
        "quantity": quantity, "available": quantity,
        "donor": text(body, "donor"), "phone": text(body, "phone", 15),
        "city": text(body, "city", 40), "address": text(body, "address", 200),
    }
    store.put("donation", row)
    return without(row, "phone", "address")


def add_request(body):
    quantity = whole_number(body, "quantity")
    row = {
        "id": new_id(), "created": now(), "item": item_type(body),
        "quantity": quantity, "open": quantity, "delivered": 0,
        "shelter": text(body, "shelter"), "phone": text(body, "phone", 15),
        "city": text(body, "city", 40), "address": text(body, "address", 200),
    }
    store.put("request", row)
    return without(row, "phone", "address")


# ---------- volunteer ----------

def list_matches():
    """Deliveries a volunteer can accept: same item, same city, stock available."""
    donations = sorted(store.list("donation"), key=lambda d: d["created"])
    left = {d["id"]: d["available"] for d in donations}
    matches = []
    for request in ranked_requests():
        need = request["open"]
        for donation in donations:
            if need == 0:
                break
            same = (donation["item"] == request["item"]
                    and city_key(donation["city"]) == city_key(request["city"]))
            quantity = min(need, left[donation["id"]]) if same else 0
            if quantity == 0:
                continue
            need -= quantity
            left[donation["id"]] -= quantity
            matches.append({
                "request_id": request["id"], "donation_id": donation["id"],
                "item": request["item"], "quantity": quantity, "city": request["city"],
                "donor": donation["donor"], "shelter": request["shelter"],
                "night_low": request["night_low"], "urgency": request["urgency"],
            })
    return matches


def accept_delivery(body):
    volunteer = text(body, "volunteer")
    quantity = whole_number(body, "quantity")
    donation = store.get("donation", str(body.get("donation_id", "")))
    request = store.get("request", str(body.get("request_id", "")))
    if not donation or not request:
        raise ApiError(404, "donation or request not found")
    if (donation["item"] != request["item"]
            or city_key(donation["city"]) != city_key(request["city"])):
        raise ApiError(400, "donation and request do not match")

    delivery = {
        "id": new_id(), "created": now(), "status": "accepted", "token": secrets.token_urlsafe(16),
        "volunteer": volunteer, "item": request["item"], "quantity": quantity,
        "city": request["city"], "donation_id": donation["id"], "request_id": request["id"],
        "donor": donation["donor"], "shelter": request["shelter"],
    }
    # All three writes succeed together or not at all, so two volunteers
    # can never claim the same blankets.
    store.transact([
        {"kind": "donation", "id": donation["id"],
         "require": [("available", ">=", quantity)], "add": {"available": -quantity}},
        {"kind": "request", "id": request["id"],
         "require": [("open", ">=", quantity)], "add": {"open": -quantity}},
        {"kind": "delivery", "put": delivery},
    ])
    return delivery_with_contacts(delivery)


def delivery_with_contacts(delivery):
    donation = store.get("donation", delivery["donation_id"])
    request = store.get("request", delivery["request_id"])
    return {**delivery,
            "pickup": f"{donation['address']} (phone {donation['phone']})",
            "drop": f"{request['address']} (phone {request['phone']})"}


def owned_delivery(delivery_id, headers):
    delivery = store.get("delivery", delivery_id)
    if not delivery:
        raise ApiError(404, "delivery not found")
    token = headers.get("x-delivery-token", "")
    if not (hmac.compare_digest(token.encode(), delivery["token"].encode()) or is_admin(headers)):
        raise ApiError(403, "this delivery belongs to another volunteer")
    return delivery


def finish_delivery(delivery_id, action, headers):
    delivery = owned_delivery(delivery_id, headers)
    quantity = delivery["quantity"]
    status = "delivered" if action == "complete" else "cancelled"
    ops = [{"kind": "delivery", "id": delivery_id,
            "require": [("status", "=", "accepted")], "set": {"status": status}}]
    if action == "complete":
        ops.append({"kind": "request", "id": delivery["request_id"],
                    "add": {"delivered": quantity}})
    else:  # put the items back so another volunteer can take them
        ops.append({"kind": "donation", "id": delivery["donation_id"],
                    "add": {"available": quantity}})
        ops.append({"kind": "request", "id": delivery["request_id"],
                    "add": {"open": quantity}})
    store.transact(ops)
    return {"id": delivery_id, "status": status}


# ---------- admin ----------

def admin_overview(headers):
    if not is_admin(headers):
        raise ApiError(403, "wrong admin key")
    donations = store.list("donation")
    requests = ranked_requests()
    deliveries = sorted(store.list("delivery"), key=lambda d: d["created"], reverse=True)
    return {
        "totals": {
            "donated": sum(d["quantity"] for d in donations),
            "requested": sum(r["quantity"] for r in requests),
            "delivered": sum(r["delivered"] for r in requests),
            "unclaimed_need": sum(r["open"] for r in requests),
        },
        "donations": sorted(donations, key=lambda d: d["created"], reverse=True),
        "requests": requests,
        "deliveries": [without(d, "token") for d in deliveries],
    }


# ---------- routing ----------

def route(method, path, body, headers):
    parts = [p for p in path.split("/") if p]
    if method == "GET" and parts == ["items"]:
        return ITEMS
    if method == "POST" and parts == ["donations"]:
        return add_donation(body)
    if method == "POST" and parts == ["requests"]:
        return add_request(body)
    if method == "GET" and parts == ["requests"]:
        return [without(r, "phone", "address") for r in ranked_requests()]
    if method == "GET" and parts == ["matches"]:
        return list_matches()
    if method == "POST" and parts == ["deliveries"]:
        return accept_delivery(body)
    if len(parts) == 2 and parts[0] == "deliveries" and method == "GET":
        delivery = owned_delivery(parts[1], headers)
        return without(delivery_with_contacts(delivery), "token")
    if (len(parts) == 3 and parts[0] == "deliveries" and method == "POST"
            and parts[2] in ("complete", "cancel")):
        return finish_delivery(parts[1], parts[2], headers)
    if method == "GET" and parts == ["admin"]:
        return admin_overview(headers)
    raise ApiError(404, "not found")


def respond(status, data):
    return {"statusCode": status, "headers": {"content-type": "application/json"},
            "body": json.dumps(data)}


def handler(event, context=None):
    try:
        method = event["requestContext"]["http"]["method"]
        if method == "OPTIONS":  # browser pre-check; API Gateway adds the CORS headers
            return {"statusCode": 204}
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        raw = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw).decode()
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ApiError(400, "body must be a JSON object")
        return respond(200, route(method, event["rawPath"], body, headers))
    except ApiError as error:
        return respond(error.status, {"error": str(error)})
    except Conflict:
        return respond(409, {"error": "Someone else got there first. Refresh and try again."})
    except (json.JSONDecodeError, UnicodeDecodeError):
        return respond(400, {"error": "body is not valid JSON"})
