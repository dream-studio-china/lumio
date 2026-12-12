"""Validate design contracts offline. No application, credentials, or network required."""
import csv
import json
import re
from copy import deepcopy
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator as Validator, FormatChecker
from openapi_spec_validator import validate

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
CONTRACTS = DOCS / "04-design/contracts"
with (DOCS / "06-security/ACTIONS.csv").open(encoding="utf-8") as stream:
    rows = list(csv.DictReader(stream))
matrix = {row["action"]: row for row in rows}
operations = {}
examples = 0
uid = "df79abce-aec7-4a2c-a400-053195464d51"
now = "2026-12-12T00:00:00Z"


def require(ok, label):
    if not ok:
        raise ValueError(label)


def example(schema, data, expected):
    global examples
    validator = Validator(schema, format_checker=FormatChecker())
    errors = list(validator.iter_errors(data))
    require((not errors) == expected, (data, [e.message for e in errors][:2]))
    examples += 1


dictionary = (DOCS / "04-design/DATA_DICTIONARY.md").read_text()
relations = set(re.findall(r"^\| ([a-z_]+) \|", dictionary, re.M))
domain = (DOCS / "03-domain/DOMAIN_MODEL.md").read_text()
owners = set(re.findall(r"^\| (\w+) \|", domain, re.M))


def load_contract(group):
    doc = yaml.safe_load((CONTRACTS / f"{group}.openapi.yaml").read_text())
    validate(doc)
    require(doc["openapi"] == "3.1.1", group)
    require(doc["servers"] == [{"url": {"client": "/api/v1", "staff": "/staff/v1",
                                       "internal": "/internal/v1"}[group]}], group)
    for path, methods in doc["paths"].items():
        for method, op in methods.items():
            action = op["x-action"]
            require(action not in operations, action)
            operations[action] = (doc, op)
            row = matrix[action]
            realm = row["realm"]
            require({"service": "internal", "staff": "staff"}.get(realm, "client") == group, action)
            require(op["tags"] == [realm] and op["x-resource"] == row["resource"], action)
            require(op["operationId"] == action.replace(".", "_"), action)
            require(op["x-test"] in review, action)
            require(op["x-relation"] in relations and op["x-domain"] in owners, action)
            schemes = {"service": ["Workload"], "staff": ["Staff"],
                       "audience": ["Account", "Guest"]}.get(realm, ["Account"])
            if realm == "entry":
                require(action in {"guest.start", "registration.start", "signin.start",
                                   "identity.exchange", "recovery.start", "recovery.finish"}
                        and method == "post" and path.startswith("/identity/"), action)
                schemes = []
            if action == "playback.key":
                schemes = ["Playback"]
            require(op["security"] == [{k: []} for k in schemes], action)
            params = op.get("parameters", [])
            placeholders = re.findall(r"{(\w+)}", path)
            require(sorted(placeholders) == sorted(p["name"] for p in params
                    if p.get("in") == "path" and p["required"]), action)
            header = {"$ref": "#/components/parameters/IdempotencyKey"}
            require((header in params) == (method != "get"), action)
            if method != "get":
                key = doc["components"]["parameters"]["IdempotencyKey"]
                require(key["required"] and key["name"] == "Idempotency-Key", action)
            require(("requestBody" in op) == (method in {"post", "put"}), action)
            if "requestBody" in op:
                require(op["requestBody"]["required"], action)
            for status, response in op["responses"].items():
                if "$ref" in response:
                    response = doc["components"]["responses"][response["$ref"].split("/")[-1]]
                if status != "204":
                    require(response["headers"]["Cache-Control"]["schema"]["const"] == "no-store", action)
                if status.startswith("4") or status.startswith("5"):
                    require("application/problem+json" in response["content"], action)
            if action in {"job.key", "playback.key"}:
                require(list(op["responses"]["200"]["content"]) == ["application/octet-stream"], action)
    print(group, sum(map(len, doc["paths"].values())), "operations validated")


def body(action, status=None):
    doc, op = operations[action]
    container = op["requestBody"] if status is None else op["responses"][str(status)]
    definition = container["content"]["application/json"]["schema"]
    return {"components": doc["components"], **definition}


review = (DOCS / "specifications/AUTHORIZATION_REVIEW.md").read_text()
require(len(rows) == len(matrix), "Duplicate action in matrix")
for group in ("client", "staff", "internal"):
    load_contract(group)
require(operations.keys() == matrix.keys(), "Missing actions")
require(len({op["operationId"] for _, op in operations.values()}) == len(operations), "Duplicate ID")

# TEST-50 through TEST-52. Exercise the actual operation bodies, including handoffs.
def fixture_id(i):
    return f"00000000-0000-4000-8000-{i:012d}"


def exchange(action, request, status, response):
    if request is not None:
        example(body(action), request, True)
    example(body(action, status), response, True)
    return response


def reject_extra(action, value, status=None):
    example(body(action, status), {**value, "actor_id": uid}, False)


guest = exchange("guest.start", {}, 201, dict(expires_at=now))
reject_extra("guest.start", {})
require(operations["guest.start"][1]["responses"]["201"]["headers"]["Set-Cookie"]["required"],
        "guest cookie missing")
email = dict(email="viewer@example.invalid")
for action in ("registration.start", "signin.start"):
    for start in (dict(method="email", **email), dict(method="google"), dict(method="apple")):
        challenge = exchange(action, start, 202, dict(challenge_id=fixture_id(1), expires_at=now))
    example(body(action), dict(method="email"), False)
    example(body(action), dict(method="apple", **email), False)
    example(body(action), dict(method="other"), False)
login = dict(challenge_id=challenge["challenge_id"], proof="synthetic-proof")
exchange("identity.exchange", login, 201, dict(account_id=uid, session_id=fixture_id(2),
                                              access_token="fixture-only", expires_at=now))
recovery = exchange("recovery.start", email, 202, dict(challenge_id=fixture_id(3), expires_at=now))
exchange("recovery.finish", dict(challenge_id=recovery["challenge_id"], proof="synthetic-recovery"),
         200, dict(state="reauthenticate"))
for action in ("identity.exchange", "recovery.finish"):
    example(body(action), dict(login, proof=""), False)
    reject_extra(action, login)
example(body("recovery.start", 202), dict(recovery, exists=True), False)
for action in ("session.end", "session.revoke_all"):
    exchange(action, {}, 200, dict(state="closed"))
    reject_extra(action, {})

reservation = exchange("submission.create", dict(title="Sample", source_bytes="42",
                       source_digest="a" * 64, rights_declaration="Original fixture"),
                       201, dict(submission_id=fixture_id(4), reservation_id=fixture_id(5), reservation_version=1,
                       upload_url="https://upload.example.invalid/fixture", expires_at=now, version=1))
example(body("submission.create", 201), dict(reservation, revision_id=uid), False)
metadata = exchange("submission.edit", dict(expected_version=reservation["version"], title="Sample",
                    description="Synthetic video", language="en"), 200,
                    dict(resource_id=reservation["submission_id"], version=2))
pending = exchange("upload.complete", dict(expected_version=reservation["reservation_version"]), 202,
                   dict(reservation_id=reservation["reservation_id"], version=2, state="verifying"))
example(body("upload.complete"), dict(expected_version=1, verified=True), False)
verified = exchange("upload.status", None, 200, dict(pending, state="verified",
                                                    source_id=fixture_id(6), version=3))
example(body("upload.complete", 202), verified, False)
example(body("upload.status", 200), dict(pending, state="verified"), False)
for state in ("expired", "rejected", "verifying"):
    example(body("upload.status", 200), dict(verified, state=state), False)
revision = exchange("revision.submit", dict(expected_version=metadata["version"],
                    source_id=verified["source_id"]), 201,
                    dict(revision_id=fixture_id(7), state="submitted", version=1))
example(body("revision.submit"), dict(expected_version=2, reservation_id=uid), False)
progress = exchange("processing.status", None, 200, dict(revision_id=revision["revision_id"],
                                                        state="processing", version=2))
example(body("processing.status", 200), dict(progress, source_url="private"), False)

cash = dict(amount_minor="299", currency="USD")
for i, price in enumerate((cash, dict(points="50"))):
    offer = dict(offer_version_id=fixture_id(10+i), kind="title", price=price, terms="Permanent")
    quote = exchange("quote.create", dict(offer_version_id=offer["offer_version_id"]), 201,
                     dict(quote_id=fixture_id(20+i), confirmation_id=fixture_id(30+i),
                          expires_at=now, offer=offer))
    example(body("quote.create"), dict(offer_version_id=uid, price=price), False)
    ids = dict(confirmation_id=quote["confirmation_id"], quote_id=quote["quote_id"])
    if "currency" in price:
        order = exchange("order.create", dict(quote_id=quote["quote_id"], expected_total=price),
                         201, dict(order_id=fixture_id(40), total=price, payment="pending",
                                   fulfillment="pending", version=1))
        example(body("order.create", 201), dict(order, payment="confirmed"), False)
        example(body("order.create", 201), dict(order, fulfillment="applied"), False)
        exchange("checkout.confirm", dict(ids, expected_total=order["total"]), 200,
                 dict(order_id=order["order_id"], payment_attempt_id=fixture_id(41), state="pending"))
    else:
        example(body("order.create"), dict(quote_id=quote["quote_id"], expected_total=price), False)
        exchange("points.spend", dict(ids, offer_version_id=offer["offer_version_id"],
                                     expected_points=price["points"]), 201,
                 dict(debit_id=fixture_id(42), grant_id=fixture_id(43)))


spend = dict(confirmation_id=uid, quote_id=uid, offer_version_id=uid, expected_points="50")
example(body("points.spend"), spend, True)
for change in ({"account_id": uid}, {"expected_points": 50}, {"expected_points": "0"},
               {"expected_points": "-1"}, {"confirmation_id": "bad"}):
    example(body("points.spend"), {**spend, **change}, False)
example(body("points.spend"), {"quote_id": uid}, False)
session = dict(session_id=uid, viewing_id=uid, release_id=uid, expires_at=now,
               playlist_url="https://media.example.invalid/fixture.m3u8", scope="preview")
for action, scope in (("playback.preview", "preview"), ("playback.full", "full")):
    for requested in ("preview", "full"):
        example(body(action, 201), dict(session, scope=requested), requested == scope)
example(body("playback.preview"), {"release_id": uid, "pass_id": uid}, False)
for action, method in (("source.read", "GET"), ("candidate.write", "PUT")):
    for requested in ("GET", "PUT"):
        example(body(action, 200), dict(url="https://storage.example.invalid/o", expires_at=now,
                                      method=requested), method == requested)
example(body("job.complete"), dict(step="encode", generation=0, manifest_id=uid, digest="a"*64), False)
example(body("checkout.confirm"), dict(confirmation_id=uid, quote_id=uid,
        expected_total={"amount_minor": "10.05", "currency": "USD"}), False)
example(body("checkout.confirm"), dict(confirmation_id=uid, quote_id=uid,
        expected_total={"amount_minor": "1005", "currency": "USD"}), True)

receipt = dict(merchant="sandbox", event_ref="event1", receipt_ref="receipt1",
               order_id=uid, kind="refunded", amount={"currency": "USD", "amount_minor": "1005"},
               occurred_at=now, payload_digest="0"*64)
example(body("payment.ingest"), receipt, False)
example(body("payment.ingest"), dict(receipt, reversal_ref="ref1"), True)
example(body("payment.ingest"), dict(receipt, kind="confirmed"), True)
for state, amount, valid in [("pending", None, True), ("pending", "0", False),
                             ("assessed", None, False), ("assessed", "0", True)]:
    item = dict(assessment_id=uid, currency="USD", state=state)
    if amount is not None:
        item["amount_minor"] = amount
    example(body("earnings.read", 200), {"items": [item]}, valid)

events = json.loads((CONTRACTS / "events.schema.json").read_text())
Validator.check_schema(events)
samples = {
    "VideoPublished": ("video", dict(revision_id=uid, release_id=uid, generation=1)),
    "VideoWithdrawn": ("video", dict(generation=2)),
    "ReceiptConfirmed": ("receipt", dict(order_id=uid, allocation="surplus")),
    "GrantRevoked": ("grant", dict(account_id=uid)),
    "AssessmentFrozen": ("assessment", dict(batch_id=uid, channel_id=uid)),
}
require(len(events["oneOf"]) == len(samples), "Unexpected event types")
for name, (kind, payload) in samples.items():
    event = dict(event_id=uid, event_type=name, schema_version=1, aggregate_kind=kind,
                 aggregate_id=uid, aggregate_version=2, sequence=1, occurred_at=now,
                 correlation_id=uid, payload=payload)
    example(events, event, True)
    for change in (dict(schema_version=2), dict(sequence=0), dict(aggregate_kind="unknown"),
                   dict(payload={**payload, "token": "fixture"})):
        example(events, {**event, **change}, False)
    incomplete = deepcopy(event)
    del incomplete["correlation_id"]
    example(events, incomplete, False)
print(len(operations), "unique action mappings,", len(samples), "events,", examples, "example checks passed")
