from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from uuid import uuid4
from unittest.mock import patch
import httpx

from fastapi.testclient import TestClient

from backend import auth, routes
from backend.main import app
from backend.finance import (
    calculate_break_even,
    calculate_landed_cost,
    calculate_profit,
    calculate_selling_price,
)


class Result:
    def __init__(self, data):
        self.data = data


class FakeQuery:
    def __init__(self, db, table):
        self.db = db
        self.table_name = table
        self.mode = "select"
        self.payload = None
        self.filters = []
        self.ordering = None
        self.start = None
        self.end = None
        self.row_limit = None

    def select(self, _columns="*"):
        self.mode = "select"
        return self

    def insert(self, payload):
        self.mode, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.mode, self.payload = "update", payload
        return self

    def delete(self):
        self.mode = "delete"
        return self

    def upsert(self, payload, on_conflict=None):
        self.mode, self.payload = "upsert", payload
        self.conflict_fields = (on_conflict or "").split(",")
        return self

    def eq(self, field, value):
        self.filters.append((field, value))
        return self

    def order(self, field, desc=False):
        self.ordering = (field, desc)
        return self

    def range(self, start, end):
        self.start, self.end = start, end
        return self

    def limit(self, count):
        self.row_limit = count
        return self

    def _matches(self, row):
        return all(str(row.get(key)) == str(value) for key, value in self.filters)

    def execute(self):
        rows = self.db.tables.setdefault(self.table_name, [])
        if self.mode == "select":
            selected = [deepcopy(row) for row in rows if self._matches(row)]
            if self.ordering:
                field, desc = self.ordering
                selected.sort(key=lambda row: str(row.get(field) or ""), reverse=desc)
            if self.start is not None:
                selected = selected[self.start : self.end + 1]
            elif self.row_limit is not None:
                selected = selected[: self.row_limit]
            return Result(selected)

        if self.mode in ("insert", "upsert"):
            payloads = self.payload if isinstance(self.payload, list) else [self.payload]
            inserted = []
            for payload in payloads:
                row = deepcopy(payload)
                if self.mode == "upsert":
                    conflict = getattr(self, "conflict_fields", [])
                    found = next((item for item in rows if conflict and all(
                        str(item.get(key)) == str(row.get(key)) for key in conflict
                    )), None)
                    if found:
                        found.update(row)
                        inserted.append(deepcopy(found))
                        continue
                row.setdefault("id", str(uuid4()))
                row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
                if self.table_name == "approvals":
                    row.setdefault("execution_status", "not_started")
                rows.append(row)
                inserted.append(deepcopy(row))
            return Result(inserted)

        if self.mode == "update":
            updated = []
            for row in rows:
                if self._matches(row):
                    row.update(deepcopy(self.payload))
                    updated.append(deepcopy(row))
            return Result(updated)

        if self.mode == "delete":
            deleted = [deepcopy(row) for row in rows if self._matches(row)]
            self.db.tables[self.table_name] = [row for row in rows if not self._matches(row)]
            return Result(deleted)

        raise AssertionError(f"Unsupported query mode: {self.mode}")


class FakeRPC:
    def __init__(self, db, name, args):
        self.db, self.name, self.args = db, name, args

    def execute(self):
        args = self.args
        if self.name in ("record_importprofit_sale_v2", "record_importprofit_purchase_v2"):
            request_type = "sale" if "sale" in self.name else "purchase"
            request_payload = {key: value for key, value in args.items()
                               if key not in ("p_user_id", "p_idempotency_key")}
            existing_request = next((row for row in self.db.tables["business_requests"]
                                     if row["user_id"] == args["p_user_id"]
                                     and row["idempotency_key"] == args["p_idempotency_key"]), None)
            if existing_request:
                if (existing_request["request_type"] != request_type
                        or existing_request["payload"] != request_payload):
                    raise RuntimeError("Idempotency key reused for a different request")
                return Result(deepcopy(existing_request["response"]) | {"duplicate_request": True})
            legacy_name = self.name.removesuffix("_v2")
            response = FakeRPC(self.db, legacy_name, args).execute()
            self.db.tables["business_requests"].append({
                "user_id": args["p_user_id"], "idempotency_key": args["p_idempotency_key"],
                "request_type": request_type, "payload": request_payload,
                "response": deepcopy(response.data),
            })
            return response

        if self.name == "create_importprofit_approval":
            approval = {
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "requested_by": args["p_user_id"], "action": args["p_action"],
                "details": args["p_details"], "status": "pending",
                "execution_status": "not_started",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self.db.tables["approvals"].append(approval)
            self.db.tables["approval_events"].append({
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "approval_id": approval["id"], "event_type": "requested",
                "actor_user_id": args["p_user_id"], "details": {"action": args["p_action"]},
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            self.db.tables["activity_logs"].append({
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "action": "approval_requested", "details": {"approval_id": approval["id"]},
            })
            return Result(deepcopy(approval))

        if self.name == "decide_importprofit_approval":
            approval = next((row for row in self.db.tables["approvals"]
                             if row["id"] == args["p_approval_id"]
                             and row["user_id"] == args["p_user_id"]
                             and row["status"] == "pending"), None)
            if not approval:
                raise RuntimeError("Pending approval not found")
            approval.update({"status": args["p_status"], "decided_by": args["p_user_id"],
                             "decided_at": datetime.now(timezone.utc).isoformat()})
            if args["p_status"] == "rejected":
                approval["execution_status"] = "not_applicable"
            elif approval["action"] == "archive_product":
                product_id = approval["details"]["product_id"]
                product = next((row for row in self.db.tables["products"]
                                if row["id"] == product_id and row["user_id"] == args["p_user_id"]
                                and row.get("archived_at") is None), None)
                if not product:
                    raise RuntimeError("The product is no longer available to archive")
                product["archived_at"] = datetime.now(timezone.utc).isoformat()
                approval.update({
                    "execution_status": "succeeded",
                    "execution_result": {"product_id": product_id, "result": "archived"},
                    "executed_at": datetime.now(timezone.utc).isoformat(),
                })
                self.db.tables["activity_logs"].append({
                    "id": str(uuid4()), "user_id": args["p_user_id"],
                    "action": "product_archived", "details": {"product_id": product_id},
                })
            else:
                approval["execution_status"] = "not_applicable"
            self.db.tables["approval_events"].append({
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "approval_id": approval["id"], "event_type": args["p_status"],
                "actor_user_id": args["p_user_id"], "details": {},
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            self.db.tables["activity_logs"].append({
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "action": "approval_" + args["p_status"],
                "details": {"approval_id": approval["id"]},
            })
            return Result(deepcopy(approval))

        if self.name == "update_importprofit_product":
            product = next((row for row in self.db.tables["products"]
                            if row["id"] == args["p_product_id"]
                            and row["user_id"] == args["p_user_id"]), None)
            if not product:
                raise RuntimeError("Product not found")
            previous_stock = int(product.get("stock_quantity") or 0)
            product.update(deepcopy(args["p_updates"]))
            stock_delta = int(product.get("stock_quantity") or 0) - previous_stock
            if stock_delta:
                self.db.tables["inventory_movements"].append({
                    "id": str(uuid4()), "user_id": args["p_user_id"],
                    "product_id": product["id"], "movement_type": "adjustment",
                    "quantity_delta": stock_delta,
                })
                self.db.tables["activity_logs"].append({
                    "id": str(uuid4()), "user_id": args["p_user_id"],
                    "action": "inventory_adjusted",
                    "details": {"product_id": product["id"], "quantity_delta": stock_delta},
                })
            return Result(deepcopy(product))

        product = next((row for row in self.db.tables["products"]
                        if row["id"] == args["p_product_id"]
                        and row["user_id"] == args["p_user_id"]), None)
        if not product:
            raise RuntimeError("Product not found")
        quantity = int(args["p_quantity"])
        if self.name == "record_importprofit_sale":
            if product["stock_quantity"] < quantity:
                raise RuntimeError("Insufficient stock")
            raw_cost = product.get("landed_cost_per_unit")
            if raw_cost is None:
                raw_cost = product.get("purchase_cost")
            cost = Decimal(str(raw_cost)) if raw_cost is not None else None
            price = Decimal(str(args["p_unit_price"]))
            total = (price * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            profit = ((total - cost * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                      if cost is not None else None)
            sale = {
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "product_id": product["id"], "quantity": quantity,
                "unit_price": float(price), "total_amount": float(total),
                "unit_cost_snapshot": float(cost) if cost is not None else None,
                "gross_profit": float(profit) if profit is not None else None,
                "sale_date": args["p_sale_date"] or datetime.now(timezone.utc).isoformat(),
            }
            self.db.tables["sales"].append(sale)
            product["stock_quantity"] -= quantity
            return Result({"id": sale["id"], "total_amount": float(total),
                           "unit_cost_snapshot": sale["unit_cost_snapshot"], "gross_profit": sale["gross_profit"]})

        if self.name == "record_importprofit_purchase":
            values = [Decimal(str(args.get(key) or 0)) for key in (
                "p_purchase_cost", "p_shipping_cost", "p_customs_cost", "p_other_costs"
            )]
            batch_cost = (sum(values) / quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            old_stock = int(product["stock_quantity"])
            raw_old_cost = product.get("landed_cost_per_unit")
            if raw_old_cost is None:
                raw_old_cost = product.get("purchase_cost")
            old_cost = Decimal(str(raw_old_cost)) if raw_old_cost is not None else None
            weighted = (batch_cost if old_stock <= 0 else (
                (old_cost * old_stock + batch_cost * quantity) / (old_stock + quantity)
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if old_cost is not None else None)
            purchase = {
                "id": str(uuid4()), "user_id": args["p_user_id"],
                "product_id": product["id"], "quantity": quantity,
                "purchase_cost": float(values[0]), "shipping_cost": float(values[1]),
                "customs_cost": float(values[2]), "other_costs": float(values[3]),
                "landed_cost_per_unit": float(batch_cost),
                "purchase_date": args["p_purchase_date"] or datetime.now(timezone.utc).isoformat(),
            }
            self.db.tables["purchases"].append(purchase)
            product["stock_quantity"] += quantity
            product["landed_cost_per_unit"] = float(weighted) if weighted is not None else None
            return Result({"id": purchase["id"], "landed_cost_per_unit": float(batch_cost),
                           "weighted_cost_per_unit": float(weighted) if weighted is not None else None,
                           "stock_quantity": product["stock_quantity"]})

        raise AssertionError(f"Unexpected RPC: {self.name}")


class FakeDB:
    def __init__(self):
        self.tables = {name: [] for name in (
            "products", "sales", "purchases", "expenses", "activity_logs",
            "suppliers", "inventory_movements",
            "business_requests",
            "ai_conversations", "ai_messages", "website_configs", "approvals",
            "approval_events", "notifications", "automation_runs", "automation_settings",
        )}

    def table(self, name):
        return FakeQuery(self, name)

    def rpc(self, name, args):
        return FakeRPC(self, name, args)


class BusinessFlowTests(unittest.TestCase):
    user_id = "user-a"

    def setUp(self):
        self.db = FakeDB()
        self.original_get_db = routes.get_db
        self.original_ask_agent = routes.ask_agent
        routes.get_db = lambda: self.db
        routes.ask_agent = self.fake_ask_agent
        routes._ai_request_times.clear()
        app.dependency_overrides[auth.verify_user] = lambda: SimpleNamespace(id=self.user_id)
        self.client = TestClient(app)

    def tearDown(self):
        routes.get_db = self.original_get_db
        routes.ask_agent = self.original_ask_agent
        app.dependency_overrides.clear()

    async def fake_ask_agent(self, agent, message, history=None, business_context=None):
        return {"agent": agent, "reply": "Using the supplied business records."}

    def seed_product(self, **overrides):
        product = {
            "id": "product-1", "user_id": self.user_id, "name": "Capacitor",
            "sku": "CAP-1", "category": "Parts", "supplier": "Supplier A",
            "description": "10uF", "purchase_cost": 10, "landed_cost_per_unit": 10,
            "selling_price": 15, "shipping_cost": 0, "customs_cost": 0,
            "other_costs": 0, "stock_quantity": 8,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        product.update(overrides)
        self.db.tables["products"].append(product)
        return product

    def test_finance_calculations_use_known_expected_values(self):
        self.assertEqual(calculate_landed_cost(100, 20, 10, 0, 0, 10)["landed_cost_per_unit"], 13)
        profit = calculate_profit(10, 20, 3)
        self.assertEqual((profit["total_profit"], profit["margin_percent"], profit["markup_percent"]), (30, 50, 100))
        self.assertEqual(calculate_selling_price(75, 25)["recommended_selling_price"], 100)
        self.assertEqual(calculate_break_even(101, 20, 10)["break_even_units"], 11)

    def test_finance_rejects_non_finite_values(self):
        for invalid in (float("nan"), float("inf"), float("-inf"), "NaN", "Infinity"):
            with self.subTest(value=invalid):
                with self.assertRaises(ValueError):
                    calculate_profit(invalid, 20, 1)
                with self.assertRaises(ValueError):
                    calculate_landed_cost(10, invalid, 0, 0, 0, 1)

    def test_authentication_and_user_scoped_product_reads(self):
        self.seed_product()
        self.db.tables["products"].append({"id": "other-product", "user_id": "user-b", "name": "Private"})
        app.dependency_overrides.clear()
        self.assertEqual(self.client.get("/api/products").status_code, 401)
        app.dependency_overrides[auth.verify_user] = lambda: SimpleNamespace(id=self.user_id)
        response = self.client.get("/api/products")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.json()], ["product-1"])
        self.assertEqual(self.client.get("/api/products/other-product").status_code, 404)

    def test_product_create_update_import_and_history_safe_delete(self):
        created = self.client.post("/api/products", json={
            "name": "  Fuse  ", "purchase_cost": 4.25, "selling_price": 8,
            "stock_quantity": 5,
        })
        self.assertEqual(created.status_code, 200, created.text)
        product = created.json()[0]
        self.assertEqual(product["name"], "Fuse")
        self.assertEqual(product["user_id"], self.user_id)
        self.assertEqual(self.client.put(f"/api/products/{product['id']}", json={"name": " "}).status_code, 422)
        updated = self.client.put(f"/api/products/{product['id']}", json={"selling_price": 9})
        self.assertEqual(updated.status_code, 200, updated.text)
        imported = self.client.post("/api/products/import", json=[{"name": "Diode", "stock_quantity": 2}])
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(len(imported.json()), 1)
        self.db.tables["sales"].append({"id": "history", "user_id": self.user_id, "product_id": product["id"]})
        self.assertEqual(self.client.delete(f"/api/products/{product['id']}").status_code, 409)
        imported_id = imported.json()[0]["id"]
        self.assertEqual(self.client.delete(f"/api/products/{imported_id}").status_code, 409)
        self.assertEqual(self.client.put(f"/api/products/{imported_id}", json={"stock_quantity": 0}).status_code, 200)
        request = self.client.post("/api/approvals", json={
            "action": "archive_product", "details": {"product_id": imported_id},
        })
        self.assertEqual(request.status_code, 200, request.text)
        approved = self.client.patch(f"/api/approvals/{request.json()['id']}", json={"status": "approved"})
        self.assertEqual(approved.json()["execution_status"], "succeeded")

    def test_inventory_movement_history_is_scoped_and_filterable(self):
        self.db.tables["inventory_movements"].extend([
            {"id": "move-a", "user_id": self.user_id, "product_id": "product-1",
             "movement_type": "sale", "quantity_delta": -2, "created_at": "2026-01-02T00:00:00+00:00"},
            {"id": "move-b", "user_id": self.user_id, "product_id": "product-2",
             "movement_type": "purchase", "quantity_delta": 5, "created_at": "2026-01-01T00:00:00+00:00"},
            {"id": "move-private", "user_id": "user-b", "product_id": "product-1",
             "movement_type": "adjustment", "quantity_delta": 99, "created_at": "2026-01-03T00:00:00+00:00"},
        ])
        response = self.client.get("/api/inventory/movements?product_id=product-1")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["id"] for row in response.json()], ["move-a"])
        self.assertEqual(self.client.get("/api/inventory/movements?limit=501").status_code, 422)

    def test_manual_stock_edit_is_recorded_in_inventory_ledger(self):
        self.seed_product(stock_quantity=8)
        response = self.client.put("/api/products/product-1", json={
            "stock_quantity": 3, "selling_price": 18,
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()[0]["stock_quantity"], 3)
        self.assertEqual(self.db.tables["inventory_movements"][0]["quantity_delta"], -5)
        self.assertIn("inventory_adjusted", [row["action"] for row in self.db.tables["activity_logs"]])
        self.assertEqual(self.client.put("/api/products/product-1", json={"stock_quantity": -1}).status_code, 422)

    def test_supplier_directory_is_scoped_and_protects_referenced_names(self):
        created = self.client.post("/api/suppliers", json={
            "name": "North Components", "email": "sales@example.test", "phone": "555-0100",
        })
        self.assertEqual(created.status_code, 200, created.text)
        supplier_id = created.json()["id"]
        self.assertEqual(self.client.post("/api/suppliers", json={"name": "north components"}).status_code, 409)
        self.db.tables["suppliers"].append({"id": "foreign-supplier", "user_id": "user-b", "name": "Private Vendor"})
        self.assertEqual(self.client.put("/api/suppliers/foreign-supplier", json={"phone": "x"}).status_code, 404)

        self.seed_product(supplier="North Components")
        self.assertEqual(self.client.put(f"/api/suppliers/{supplier_id}", json={"name": "North Parts"}).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/suppliers/{supplier_id}").status_code, 409)
        updated = self.client.put(f"/api/suppliers/{supplier_id}", json={"notes": "Email before ordering"})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["notes"], "Email before ordering")
        self.db.tables["products"][0]["supplier"] = None
        self.assertEqual(self.client.delete(f"/api/suppliers/{supplier_id}").status_code, 200)

    def test_sale_and_purchase_update_stock_and_capture_cost(self):
        self.seed_product()
        sale = self.client.post("/api/sales", json={
            "product_id": "product-1", "quantity": 2, "unit_price": 15,
            "idempotency_key": str(uuid4()),
        })
        self.assertEqual(sale.status_code, 200, sale.text)
        self.assertEqual(sale.json()["gross_profit"], 10)
        self.assertEqual(self.db.tables["products"][0]["stock_quantity"], 6)
        self.assertEqual(self.client.post("/api/sales", json={
            "product_id": "product-1", "quantity": 99, "unit_price": 15,
            "idempotency_key": str(uuid4()),
        }).status_code, 409)

        purchase_request = {
            "product_id": "product-1", "quantity": 4, "purchase_cost": 40,
            "shipping_cost": 8, "customs_cost": 0, "other_costs": 0,
            "supplier": "Supplier A",
            "idempotency_key": str(uuid4()),
        }
        purchase = self.client.post("/api/purchases", json=purchase_request)
        self.assertEqual(purchase.status_code, 200, purchase.text)
        self.assertEqual(purchase.json()["weighted_cost_per_unit"], 10.8)
        retry = self.client.post("/api/purchases", json=purchase_request)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertTrue(retry.json()["duplicate_request"])
        self.assertEqual(len(self.db.tables["purchases"]), 1)
        self.assertEqual(self.db.tables["products"][0]["stock_quantity"], 10)

    def test_unknown_opening_stock_cost_is_never_reported_as_zero_profit_or_cost(self):
        self.seed_product(landed_cost_per_unit=None, purchase_cost=None, stock_quantity=4)
        sale = self.client.post("/api/sales", json={
            "product_id": "product-1", "quantity": 1, "unit_price": 20,
            "idempotency_key": str(uuid4()),
        })
        self.assertEqual(sale.status_code, 200, sale.text)
        self.assertIsNone(sale.json()["unit_cost_snapshot"])
        self.assertIsNone(sale.json()["gross_profit"])
        self.assertIsNone(self.db.tables["sales"][0]["gross_profit"])

        purchase = self.client.post("/api/purchases", json={
            "product_id": "product-1", "quantity": 2, "purchase_cost": 20,
            "idempotency_key": str(uuid4()),
        })
        self.assertEqual(purchase.status_code, 200, purchase.text)
        self.assertIsNone(purchase.json()["weighted_cost_per_unit"])
        self.assertIsNone(self.db.tables["products"][0]["landed_cost_per_unit"])

    def test_retried_sale_request_is_applied_once(self):
        self.seed_product(stock_quantity=8)
        request = {
            "product_id": "product-1", "quantity": 2, "unit_price": 15,
            "idempotency_key": str(uuid4()),
        }
        first = self.client.post("/api/sales", json=request)
        retry = self.client.post("/api/sales", json=request)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(retry.status_code, 200, retry.text)
        self.assertEqual(len(self.db.tables["sales"]), 1)
        self.assertEqual(self.db.tables["products"][0]["stock_quantity"], 6)
        self.assertTrue(retry.json()["duplicate_request"])

        conflict = self.client.post("/api/sales", json=request | {"quantity": 1})
        self.assertEqual(conflict.status_code, 409)

    def test_sale_and_purchase_require_client_idempotency_keys(self):
        self.seed_product()
        sale = self.client.post("/api/sales", json={
            "product_id": "product-1", "quantity": 1, "unit_price": 15,
        })
        purchase = self.client.post("/api/purchases", json={
            "product_id": "product-1", "quantity": 1, "purchase_cost": 10,
        })
        self.assertEqual(sale.status_code, 422)
        self.assertEqual(purchase.status_code, 422)

    def test_dashboard_totals_are_user_scoped_and_decimal_safe(self):
        self.seed_product()
        now = datetime.now(timezone.utc).isoformat()
        self.db.tables["sales"].append({
            "id": "sale-1", "user_id": self.user_id, "product_id": "product-1",
            "quantity": 2, "unit_price": 15, "total_amount": 30,
            "gross_profit": 10, "sale_date": now,
        })
        self.db.tables["purchases"].append({
            "id": "purchase-1", "user_id": self.user_id, "product_id": "product-1",
            "purchase_cost": 40, "shipping_cost": 8, "customs_cost": 0,
            "other_costs": 0, "purchase_date": now,
        })
        self.db.tables["expenses"].append({
            "id": "expense-1", "user_id": self.user_id, "amount": 3.55,
            "expense_date": now,
        })
        self.db.tables["sales"].append({
            "id": "foreign-sale", "user_id": "user-b", "total_amount": 100000,
            "gross_profit": 100000, "sale_date": now,
        })

        response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200, response.text)
        totals = response.json()["totals"]
        self.assertEqual(totals["products"], 1)
        self.assertEqual(totals["stock_units"], 8)
        self.assertEqual(totals["inventory_value"], 80)
        self.assertEqual(totals["revenue"], 30)
        self.assertEqual(totals["purchases"], 48)
        self.assertEqual(totals["expenses"], 3.55)
        self.assertEqual(totals["net_profit"], 6.45)
        self.assertEqual(response.json()["yearly"][0]["net_profit"], 6.45)

    def test_dashboard_does_not_invent_inventory_value_without_cost(self):
        self.seed_product(landed_cost_per_unit=None, purchase_cost=None, stock_quantity=3)
        response = self.client.get("/api/dashboard")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["totals"]["inventory_value"])
        self.assertFalse(response.json()["totals"]["inventory_valuation_complete"])

    def test_expense_crud_and_invalid_finance_input(self):
        created = self.client.post("/api/expenses", json={
            "category": "Shipping", "amount": 12.5, "description": "Parcel",
        })
        self.assertEqual(created.status_code, 200, created.text)
        expense_id = created.json()["id"]
        updated = self.client.put(f"/api/expenses/{expense_id}", json={"amount": 14})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["amount"], 14)
        self.assertEqual(self.client.delete(f"/api/expenses/{expense_id}").status_code, 200)
        self.assertEqual(self.client.post("/api/finance/profit", json={
            "cost_per_unit": -1, "selling_price": 2, "quantity": 1,
        }).status_code, 422)

    def test_financial_advisor_context_and_chat_use_real_rows(self):
        self.seed_product()
        now = datetime.now(timezone.utc).isoformat()
        self.db.tables["sales"].append({
            "id": "sale-1", "user_id": self.user_id, "product_id": "product-1",
            "quantity": 2, "unit_price": 15, "total_amount": 30,
            "gross_profit": 10, "sale_date": now,
        })
        self.db.tables["expenses"].append({
            "id": "expense-1", "user_id": self.user_id, "amount": 3.55,
            "expense_date": now,
        })
        context = routes._agent_business_context(self.db, self.user_id, "financial_advisor")
        self.assertEqual(context["totals_for_loaded_records"]["net_profit_after_expenses"], 6.45)
        self.assertEqual(context["realized_product_profit"][0]["gross_profit"], 10)
        price_answer = routes._deterministic_financial_answer(
            "What should the selling price for Capacitor be at a 25% margin?", context,
        )
        self.assertIn("13.33", price_answer)
        self.assertIn("3.33 per unit", price_answer)
        ranking_answer = routes._deterministic_financial_answer("most profitable product", context)
        self.assertIn("Capacitor: 10.00", ranking_answer)
        response = self.client.post("/api/agents/chat", json={
            "agent": "financial_advisor", "message": "Explain the profit",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["reply"], "Using the supplied business records.")
        self.assertEqual(len(self.db.tables["ai_messages"]), 2)

    def test_central_assistant_uses_only_explicit_allowlisted_actions(self):
        self.seed_product(stock_quantity=1)
        report = self.client.post("/api/agents/chat", json={
            "agent": "central_assistant", "message": "generate business report",
        })
        self.assertEqual(report.status_code, 200, report.text)
        self.assertIn("revenue ₹0.00", report.json()["reply"])
        self.assertIn("1 low-stock product", report.json()["reply"])

        disabled = self.client.post("/api/agents/chat", json={
            "agent": "central_assistant", "message": "run low stock check",
        })
        self.assertIn("enable", disabled.json()["reply"].lower())
        self.assertEqual(self.db.tables["automation_runs"], [])

        self.client.put("/api/automations/settings", json={
            "automation_key": "low_stock", "enabled": True,
            "schedule": "manual", "settings": {"threshold": 2},
        })
        executed = self.client.post("/api/agents/chat", json={
            "agent": "central_assistant", "message": "run low stock check",
        })
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertIn("check completed", executed.json()["reply"])
        self.assertEqual(self.db.tables["automation_runs"][0]["status"], "succeeded")

    def test_approval_records_decision_without_executing_external_action(self):
        created = self.client.post("/api/approvals", json={
            "action": "Review purchase request", "details": {"amount": 100},
        })
        self.assertEqual(created.status_code, 200, created.text)
        approval_id = created.json()["id"]
        decided = self.client.patch(f"/api/approvals/{approval_id}", json={"status": "approved"})
        self.assertEqual(decided.status_code, 200, decided.text)
        self.assertEqual(decided.json()["status"], "approved")
        self.assertEqual(self.db.tables["approvals"][0]["execution_status"], "not_applicable")
        self.assertEqual(self.client.get(f"/api/approvals/{approval_id}/events").json()[1]["event_type"], "approved")

    def test_product_archive_requires_owner_approval_and_preserves_the_record(self):
        self.seed_product(stock_quantity=0)
        requested = self.client.post("/api/approvals", json={
            "action": "archive_product", "details": {"product_id": "product-1"},
        })
        self.assertEqual(requested.status_code, 200, requested.text)
        approval_id = requested.json()["id"]
        self.assertEqual(self.client.delete("/api/products/product-1").status_code, 409)
        self.assertIsNone(self.db.tables["products"][0].get("archived_at"))
        result = self.client.patch(f"/api/approvals/{approval_id}", json={"status": "approved"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["execution_status"], "succeeded")
        self.assertIsNotNone(self.db.tables["products"][0].get("archived_at"))
        self.assertEqual(self.client.get("/api/products").json(), [])

    def test_website_monitor_rejects_private_host(self):
        response = self.client.post("/api/website/health-check", json={"url": "http://127.0.0.1"})
        self.assertEqual(response.status_code, 400)

    def test_website_check_pins_the_validated_public_ip(self):
        captured = {}
        original_client = httpx.Client
        transport = httpx.MockTransport(lambda request: self._website_response(request, captured))

        def client_factory(*args, **kwargs):
            return original_client(*args, transport=transport, **kwargs)

        with patch.object(routes, "_validate_public_website_url", return_value=["93.184.216.34"]), \
             patch.object(httpx, "Client", side_effect=client_factory):
            result = routes.website_health_check(
                routes.WebsiteURLRequest(url="https://store.example"),
                SimpleNamespace(id=self.user_id),
            )
        self.assertEqual(result["status"], "Online")
        self.assertEqual(captured["host"], "93.184.216.34")
        self.assertEqual(captured["host_header"], "store.example")
        self.assertEqual(captured["sni_hostname"], "store.example")

    @staticmethod
    def _website_response(request, captured):
        captured["host"] = request.url.host
        captured["host_header"] = request.headers.get("host")
        captured["sni_hostname"] = request.extensions.get("sni_hostname")
        return httpx.Response(200, request=request, text="ok")

    def test_frontend_api_calls_match_backend_routes_and_hide_server_secrets(self):
        root = Path(__file__).resolve().parents[2]
        html = (root / "frontend" / "index.html").read_text(encoding="utf-8")
        declared_routes = set(app.openapi()["paths"])
        requests = re.findall(r'\bapi\("(/api/[^" ]+)"', html)
        self.assertTrue(requests)
        dynamic_prefixes = (
            ("/api/products/", "/api/products/{product_id}"),
            ("/api/expenses/", "/api/expenses/{expense_id}"),
            ("/api/ai/conversations/", "/api/ai/conversations/{conversation_id}/messages"),
            ("/api/approvals/", "/api/approvals/"),
            ("/api/automations/run/", "/api/automations/run/{automation_key}"),
            ("/api/notifications/", "/api/notifications/{notification_id}/read"),
        )
        missing = []
        for request_path in requests:
            if request_path in declared_routes:
                continue
            mapped = any(
                request_path == prefix and (
                    template in declared_routes
                    or (template.endswith("/") and any(path.startswith(template + "{") for path in declared_routes))
                )
                for prefix, template in dynamic_prefixes
            )
            if not mapped:
                missing.append(request_path)
        self.assertEqual(missing, [])
        self.assertNotIn("SUPABASE_SERVICE_ROLE_KEY", html)
        self.assertNotIn("NVIDIA_API_KEY", html)

    def test_automation_requires_opt_in_and_is_idempotent(self):
        self.seed_product(stock_quantity=1)
        disabled = self.client.post("/api/automations/run/low_stock")
        self.assertEqual(disabled.status_code, 409)
        saved = self.client.put("/api/automations/settings", json={
            "automation_key": "low_stock", "enabled": True,
            "schedule": "daily", "settings": {"threshold": 2},
        })
        self.assertEqual(saved.status_code, 200, saved.text)
        first = self.client.post("/api/automations/run/low_stock")
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["result"]["notifications_created"], 1)
        second = self.client.post("/api/automations/run/low_stock")
        self.assertTrue(second.json()["already_ran"])
        notices = self.client.get("/api/notifications").json()
        self.assertEqual(len(notices), 1)
        read = self.client.patch(f"/api/notifications/{notices[0]['id']}/read")
        self.assertEqual(read.status_code, 200, read.text)
        self.assertIsNotNone(read.json()["read_at"])

    def test_failed_automation_can_be_retried(self):
        self.seed_product(stock_quantity=1)
        self.client.put("/api/automations/settings", json={
            "automation_key": "low_stock", "enabled": True,
            "schedule": "manual", "settings": {"threshold": 2},
        })
        with patch.object(routes, "_all_user_rows", side_effect=RuntimeError("temporary failure")):
            failed = self.client.post("/api/automations/run/low_stock")
        self.assertEqual(failed.status_code, 500)
        self.assertEqual(self.db.tables["automation_runs"][0]["status"], "failed")
        retried = self.client.post("/api/automations/run/low_stock")
        self.assertEqual(retried.status_code, 200, retried.text)
        self.assertEqual(len(self.db.tables["automation_runs"]), 1)
        self.assertEqual(self.db.tables["automation_runs"][0]["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()
