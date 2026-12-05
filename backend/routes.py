from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from datetime import datetime, timezone
from collections import defaultdict, deque
from threading import Lock
from time import monotonic
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID

try:
    from .auth import verify_user
    from .database import get_db
    from .finance import (
        calculate_landed_cost, calculate_profit,
        calculate_selling_price, calculate_break_even, money, sum_money,
    )
    from .agents import ask_agent
except ImportError:
    from auth import verify_user
    from database import get_db
    from finance import (
        calculate_landed_cost, calculate_profit,
        calculate_selling_price, calculate_break_even, money, sum_money,
    )
    from agents import ask_agent

router = APIRouter(prefix="/api", tags=["ImportProfit AI"])
_ai_request_times = defaultdict(deque)
_ai_rate_lock = Lock()
AI_REQUESTS_PER_MINUTE = 30


def _check_ai_rate_limit(user_id: str):
    now = monotonic()
    with _ai_rate_lock:
        requests = _ai_request_times[user_id]
        while requests and now - requests[0] >= 60:
            requests.popleft()
        if len(requests) >= AI_REQUESTS_PER_MINUTE:
            raise HTTPException(status_code=429, detail="AI request limit reached. Try again in a minute.")
        requests.append(now)


# =========================
# MODELS
# =========================
class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    sku: Optional[str] = Field(default=None, max_length=100)
    category: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=2000)
    supplier: Optional[str] = Field(default=None, max_length=200)
    purchase_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    shipping_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    customs_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    other_costs: float = Field(default=0, ge=0, allow_inf_nan=False)
    selling_price: float = Field(default=0, ge=0, allow_inf_nan=False)
    stock_quantity: int = Field(default=0, ge=0)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Product name cannot be blank.")
        return value

class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    sku: Optional[str] = Field(default=None, max_length=100)
    category: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=2000)
    supplier: Optional[str] = Field(default=None, max_length=200)
    purchase_cost: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    shipping_cost: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    customs_cost: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    other_costs: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    selling_price: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    stock_quantity: Optional[int] = Field(default=None, ge=0)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Product name cannot be blank.")
        return value


class LandedCostRequest(BaseModel):
    product_cost: float = Field(ge=0, allow_inf_nan=False)
    shipping: float = Field(ge=0, allow_inf_nan=False)
    customs_duty: float = Field(ge=0, allow_inf_nan=False)
    taxes: float = Field(ge=0, allow_inf_nan=False)
    other_costs: float = Field(ge=0, allow_inf_nan=False)
    quantity: int = Field(gt=0)


class ProfitRequest(BaseModel):
    cost_per_unit: float = Field(ge=0, allow_inf_nan=False)
    selling_price: float = Field(ge=0, allow_inf_nan=False)
    quantity: int = Field(default=1, gt=0)


class PriceRequest(BaseModel):
    cost_per_unit: float = Field(ge=0, allow_inf_nan=False)
    target_margin_percent: float = Field(ge=0, lt=100, allow_inf_nan=False)


class BreakEvenRequest(BaseModel):
    fixed_costs: float = Field(ge=0, allow_inf_nan=False)
    selling_price: float = Field(ge=0, allow_inf_nan=False)
    variable_cost_per_unit: float = Field(ge=0, allow_inf_nan=False)


class AgentRequest(BaseModel):
    agent: Literal["central_assistant", "website_operations", "financial_advisor"]
    message: str = Field(min_length=1, max_length=10000)
    conversation_id: Optional[str] = None


class FinanceQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=10000)


class ConversationCreate(BaseModel):
    agent: Literal["central_assistant", "website_operations", "financial_advisor"]
    title: str = Field(default="New conversation", min_length=1, max_length=160)


class ApprovalCreate(BaseModel):
    action: str = Field(min_length=1, max_length=200)
    details: dict = Field(default_factory=dict)

    @field_validator("action")
    @classmethod
    def validate_action(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Approval action cannot be blank.")
        return value


class ApprovalUpdate(BaseModel):
    status: Literal["approved", "rejected"]


class SaleCreate(BaseModel):
    product_id: str = Field(min_length=1)
    quantity: int = Field(gt=0, le=1000000)
    unit_price: float = Field(ge=0, allow_inf_nan=False)
    sale_date: Optional[datetime] = None
    idempotency_key: UUID


class PurchaseCreate(BaseModel):
    product_id: str = Field(min_length=1)
    quantity: int = Field(gt=0, le=1000000)
    # Purchase costs are batch totals; the database function derives unit cost.
    purchase_cost: float = Field(ge=0, allow_inf_nan=False)
    shipping_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    customs_cost: float = Field(default=0, ge=0, allow_inf_nan=False)
    other_costs: float = Field(default=0, ge=0, allow_inf_nan=False)
    supplier: str = Field(default="", max_length=200)
    purchase_date: Optional[datetime] = None
    idempotency_key: UUID


class ExpenseCreate(BaseModel):
    category: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    amount: float = Field(ge=0, allow_inf_nan=False)
    expense_date: Optional[datetime] = None

    @field_validator("category")
    @classmethod
    def validate_category(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Expense category cannot be blank.")
        return value


class ExpenseUpdate(BaseModel):
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    description: Optional[str] = Field(default=None, max_length=1000)
    amount: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    expense_date: Optional[datetime] = None

    @field_validator("category")
    @classmethod
    def validate_category(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Expense category cannot be blank.")
        return value


class SupplierCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: Optional[str] = Field(default=None, max_length=320)
    phone: Optional[str] = Field(default=None, max_length=50)
    website: Optional[str] = Field(default=None, max_length=2048)
    address: Optional[str] = Field(default=None, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Supplier name cannot be blank.")
        return value


class SupplierUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    email: Optional[str] = Field(default=None, max_length=320)
    phone: Optional[str] = Field(default=None, max_length=50)
    website: Optional[str] = Field(default=None, max_length=2048)
    address: Optional[str] = Field(default=None, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Supplier name cannot be blank.")
        return value


class AutomationSettingUpdate(BaseModel):
    automation_key: Literal[
        "low_stock", "daily_summary", "sales_summary", "expense_summary",
        "website_monitor", "approval_reminders",
    ]
    enabled: bool
    settings: dict = Field(default_factory=dict)
    schedule: Literal["manual", "hourly", "daily", "weekly"] = "manual"


class WebsiteURLRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


# =========================
# HELPERS
# =========================

def log_activity(user_id, action, details=None):
    db = get_db()
    db.table("activity_logs").insert({
        "user_id": user_id,
        "action": action,
        "details": details or {}
    }).execute()


# =========================
# PRODUCTS
# =========================

@router.get("/products")
def products_endpoint(user=Depends(verify_user)):
    db = get_db()
    result = (
        db.table("products")
        .select("*")
        .eq("user_id", str(user.id))
        .order("created_at", desc=True)
        .execute()
    )
    return [row for row in (result.data or []) if row.get("archived_at") is None]


@router.post("/products")
def create_product_endpoint(
    product: ProductCreate,
    user=Depends(verify_user)
):
    db = get_db()
    payload = product.model_dump()
    payload["user_id"] = str(user.id)

    result = db.table("products").insert(payload).execute()
    log_activity(str(user.id), "product_created", {"name": product.name})
    return result.data


@router.post("/products/import")
def import_products_endpoint(
    products: list[ProductCreate] = Body(min_length=1, max_length=1000),
    user=Depends(verify_user)
):
    """Create a CSV-import batch in one database insert."""
    db = get_db()
    payload = [product.model_dump() | {"user_id": str(user.id)} for product in products]
    result = db.table("products").insert(payload).execute()
    log_activity(
        str(user.id),
        "products_imported",
        {"count": len(result.data or [])}
    )
    return result.data


@router.get("/products/{product_id}")
def get_product_endpoint(product_id: str, user=Depends(verify_user)):
    db = get_db()
    result = (
        db.table("products")
        .select("*")
        .eq("id", product_id)
        .eq("user_id", str(user.id))
        .execute()
    )

    if not result.data or result.data[0].get("archived_at") is not None:
        raise HTTPException(status_code=404, detail="Product not found")

    return result.data[0]



@router.put("/products/{product_id}")
def update_product_endpoint(
    product_id: str,
    updates: ProductUpdate,
    user=Depends(verify_user)
):
    db = get_db()
    payload = updates.model_dump(exclude_unset=True)

    if not payload:
        raise HTTPException(
            status_code=400,
            detail="No changes provided"
        )

    current = (db.table("products").select("id,archived_at")
               .eq("id", product_id).eq("user_id", str(user.id)).execute()).data
    if not current or current[0].get("archived_at") is not None:
        raise HTTPException(status_code=404, detail="Product not found")

    if "stock_quantity" in payload:
        try:
            result = db.rpc("update_importprofit_product", {
                "p_user_id": str(user.id),
                "p_product_id": product_id,
                "p_updates": payload,
            }).execute()
        except Exception as error:
            message = str(error).lower()
            if "product not found" in message:
                raise HTTPException(status_code=404, detail="Product not found")
            if "stock quantity cannot be negative" in message:
                raise HTTPException(status_code=422, detail="Stock quantity cannot be negative")
            raise HTTPException(status_code=500, detail="Product could not be updated")
        updated = result.data
        if isinstance(updated, list):
            updated = updated[0] if updated else None
        if not isinstance(updated, dict):
            raise HTTPException(status_code=404, detail="Product not found")
        result_data = [updated]
    else:
        result = (
            db.table("products")
            .update(payload)
            .eq("id", product_id)
            .eq("user_id", str(user.id))
            .execute()
        )
        if not result.data:
            raise HTTPException(status_code=404, detail="Product not found")
        result_data = result.data

    log_activity(
        str(user.id),
        "product_updated",
        {"id": product_id}
    )

    return result_data


@router.delete("/products/{product_id}")
def delete_product_endpoint(
    product_id: str,
    user=Depends(verify_user)
):
    raise HTTPException(
        status_code=409,
        detail="Products are archived through an owner approval request to preserve inventory and financial history.",
    )


def _all_user_rows(db, table: str, user_id: str, order_by: str) -> list[dict]:
    rows = []
    start = 0
    page_size = 1000
    while True:
        result = (db.table(table).select("*").eq("user_id", user_id)
                  .order(order_by, desc=False)
                  .range(start, start + page_size - 1).execute())
        database_page = result.data or []
        page = database_page
        if table == "products":
            page = [row for row in page if row.get("archived_at") is None]
        rows.extend(page)
        if len(database_page) < page_size:
            return rows
        start += page_size


def _record_datetime(record: dict, field: str) -> Optional[datetime]:
    value = record.get(field)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except (TypeError, ValueError):
        return None


@router.get("/dashboard")
def dashboard_endpoint(user=Depends(verify_user)):
    db = get_db()
    user_id = str(user.id)
    products = _all_user_rows(db, "products", user_id, "created_at")
    sales = _all_user_rows(db, "sales", user_id, "sale_date")
    purchases = _all_user_rows(db, "purchases", user_id, "purchase_date")
    expenses = _all_user_rows(db, "expenses", user_id, "expense_date")
    activities = (db.table("activity_logs").select("*")
                  .eq("user_id", user_id).order("created_at", desc=True)
                  .limit(10).execute()).data or []

    revenue = sum_money(row.get("total_amount") for row in sales)
    purchase_total = sum_money(
        sum((Decimal(str(row.get(k) or 0)) for k in (
            "purchase_cost", "shipping_cost", "customs_cost", "other_costs"
        )), Decimal("0"))
        for row in purchases
    )
    expense_total = sum_money(row.get("amount") for row in expenses)
    inventory_valuation_complete = all(
        int(row.get("stock_quantity") or 0) <= 0
        or row.get("landed_cost_per_unit") is not None
        or row.get("purchase_cost") is not None
        for row in products
    )
    inventory_value = sum_money(
        Decimal(str(
            row.get("landed_cost_per_unit")
            if row.get("landed_cost_per_unit") is not None
            else row.get("purchase_cost") if row.get("purchase_cost") is not None else 0
        )) * int(row.get("stock_quantity") or 0)
        for row in products
    ) if inventory_valuation_complete else None

    gross_profit_complete = all(row.get("gross_profit") is not None for row in sales)
    gross_profit = (
        sum_money(row.get("gross_profit") for row in sales)
        if gross_profit_complete else None
    )
    net_profit = money(Decimal(str(gross_profit)) - Decimal(str(expense_total))) if gross_profit is not None else None

    today = datetime.now(timezone.utc)
    month_keys = []
    year, month = today.year, today.month
    for _ in range(12):
        month_keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    month_keys.reverse()
    monthly = {
        key: {"month": key, "revenue": Decimal("0"), "sales_count": 0,
              "purchases": Decimal("0"), "expenses": Decimal("0"),
              "gross_profit": Decimal("0"), "gross_profit_complete": True}
        for key in month_keys
    }

    def add_monthly(rows, date_field, value_fn, target_key):
        for row in rows:
            date_value = _record_datetime(row, date_field)
            key = date_value.strftime("%Y-%m") if date_value else None
            if key in monthly:
                monthly[key][target_key] += value_fn(row)

    add_monthly(sales, "sale_date", lambda r: Decimal(str(r.get("total_amount") or 0)), "revenue")
    for row in sales:
        date_value = _record_datetime(row, "sale_date")
        key = date_value.strftime("%Y-%m") if date_value else None
        if key in monthly:
            monthly[key]["sales_count"] += 1
    add_monthly(purchases, "purchase_date", lambda r: sum((Decimal(str(r.get(k) or 0)) for k in (
        "purchase_cost", "shipping_cost", "customs_cost", "other_costs"
    )), Decimal("0")), "purchases")
    add_monthly(expenses, "expense_date", lambda r: Decimal(str(r.get("amount") or 0)), "expenses")
    for row in sales:
        date_value = _record_datetime(row, "sale_date")
        key = date_value.strftime("%Y-%m") if date_value else None
        if key in monthly:
            if row.get("gross_profit") is None:
                monthly[key]["gross_profit_complete"] = False
            else:
                monthly[key]["gross_profit"] += Decimal(str(row.get("gross_profit") or 0))
    for values in monthly.values():
        values["net_profit"] = (
            money(values["gross_profit"] - values["expenses"])
            if values["gross_profit_complete"] else None
        )
        for field in ("revenue", "purchases", "expenses", "gross_profit"):
            values[field] = money(values[field])

    yearly = {}
    def year_bucket(year_key):
        return yearly.setdefault(year_key, {
            "year": year_key, "sales_count": 0,
            "revenue": Decimal("0"), "purchases": Decimal("0"),
            "expenses": Decimal("0"), "gross_profit": Decimal("0"),
            "gross_profit_complete": True,
        })

    for row in sales:
        date_value = _record_datetime(row, "sale_date")
        if not date_value:
            continue
        values = year_bucket(str(date_value.year))
        values["sales_count"] += 1
        values["revenue"] += Decimal(str(row.get("total_amount") or 0))
        if row.get("gross_profit") is None:
            values["gross_profit_complete"] = False
        else:
            values["gross_profit"] += Decimal(str(row.get("gross_profit") or 0))
    for row in purchases:
        date_value = _record_datetime(row, "purchase_date")
        if date_value:
            year_bucket(str(date_value.year))["purchases"] += sum((
                Decimal(str(row.get(field) or 0)) for field in (
                    "purchase_cost", "shipping_cost", "customs_cost", "other_costs"
                )
            ), Decimal("0"))
    for row in expenses:
        date_value = _record_datetime(row, "expense_date")
        if date_value:
            year_bucket(str(date_value.year))["expenses"] += Decimal(str(row.get("amount") or 0))
    for values in yearly.values():
        values["net_profit"] = (
            money(values["gross_profit"] - values["expenses"])
            if values["gross_profit_complete"] else None
        )
        for field in ("revenue", "purchases", "expenses", "gross_profit"):
            values[field] = money(values[field])

    low_stock = [row for row in products if int(row.get("stock_quantity") or 0) <= 5]
    insights = []
    if low_stock:
        insights.append(f"{len(low_stock)} product(s) are at or below the 5-unit low-stock threshold.")
    if sales and not gross_profit_complete:
        insights.append("Some sales do not have a saved cost snapshot, so gross and net profit are incomplete.")
    if gross_profit is not None and gross_profit < 0:
        insights.append("Recorded sales show a negative gross profit; review unit costs and selling prices.")
    if not sales:
        insights.append("No sales are recorded yet, so revenue and profit reports are based on an empty sales history.")
    if not inventory_valuation_complete:
        insights.append("Inventory value is incomplete because one or more stocked products lack a recorded unit cost.")
    return {
        "totals": {
            "products": len(products),
            "stock_units": sum(int(row.get("stock_quantity") or 0) for row in products),
            "inventory_value": round(inventory_value, 2) if inventory_value is not None else None,
            "inventory_valuation_complete": inventory_valuation_complete,
            "sales_count": len(sales),
            "revenue": round(revenue, 2),
            "purchases": round(purchase_total, 2),
            "expenses": round(expense_total, 2),
            "gross_profit": round(gross_profit, 2) if gross_profit is not None else None,
            "net_profit": net_profit,
            "gross_profit_complete": gross_profit_complete,
        },
        "monthly": list(monthly.values()),
        "yearly": [yearly[key] for key in sorted(yearly)],
        "low_stock_threshold": 5,
        "low_stock_products": low_stock,
        "insights": insights,
        "recent_activity": activities,
    }


# =========================
# SALES, PURCHASES, EXPENSES
# =========================

def _safe_rpc_error(error: Exception) -> HTTPException:
    message = str(error).lower()
    if "idempotency key reused" in message:
        return HTTPException(status_code=409, detail="This request key was already used for different transaction details.")
    if "insufficient stock" in message:
        return HTTPException(status_code=409, detail="There is not enough stock for this sale.")
    if "product not found" in message:
        return HTTPException(status_code=404, detail="Product not found.")
    if "quantity must be positive" in message or "costs cannot be negative" in message:
        return HTTPException(status_code=422, detail="Quantity or cost values are invalid.")
    return HTTPException(status_code=500, detail="The financial record could not be saved.")


@router.get("/sales")
def list_sales(user=Depends(verify_user)):
    result = (get_db().table("sales").select("*")
              .eq("user_id", str(user.id)).order("sale_date", desc=True).execute())
    return result.data


@router.post("/sales")
def create_sale(data: SaleCreate, user=Depends(verify_user)):
    try:
        result = get_db().rpc("record_importprofit_sale_v2", {
            "p_user_id": str(user.id),
            "p_product_id": data.product_id,
            "p_quantity": data.quantity,
            "p_unit_price": data.unit_price,
            "p_sale_date": data.sale_date.isoformat() if data.sale_date else None,
            "p_idempotency_key": str(data.idempotency_key),
        }).execute()
    except Exception as error:
        raise _safe_rpc_error(error)
    return result.data


@router.get("/purchases")
def list_purchases(user=Depends(verify_user)):
    result = (get_db().table("purchases").select("*")
              .eq("user_id", str(user.id)).order("purchase_date", desc=True).execute())
    return result.data


@router.get("/inventory/movements")
def list_inventory_movements(
    product_id: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
    user=Depends(verify_user),
):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(status_code=422, detail="Limit must be 1–500 and offset cannot be negative.")
    query = (get_db().table("inventory_movements").select("*")
             .eq("user_id", str(user.id)).order("created_at", desc=True))
    if product_id:
        query = query.eq("product_id", product_id)
    result = query.range(offset, offset + limit - 1).execute()
    return result.data or []


@router.post("/purchases")
def create_purchase(data: PurchaseCreate, user=Depends(verify_user)):
    try:
        result = get_db().rpc("record_importprofit_purchase_v2", {
            "p_user_id": str(user.id),
            "p_product_id": data.product_id,
            "p_quantity": data.quantity,
            "p_purchase_cost": data.purchase_cost,
            "p_shipping_cost": data.shipping_cost,
            "p_customs_cost": data.customs_cost,
            "p_other_costs": data.other_costs,
            "p_supplier": data.supplier,
            "p_purchase_date": data.purchase_date.isoformat() if data.purchase_date else None,
            "p_idempotency_key": str(data.idempotency_key),
        }).execute()
    except Exception as error:
        raise _safe_rpc_error(error)
    return result.data


@router.get("/expenses")
def list_expenses(user=Depends(verify_user)):
    result = (get_db().table("expenses").select("*")
              .eq("user_id", str(user.id)).order("expense_date", desc=True).execute())
    return result.data


@router.post("/expenses")
def create_expense(data: ExpenseCreate, user=Depends(verify_user)):
    payload = data.model_dump(exclude_none=True)
    payload["user_id"] = str(user.id)
    result = get_db().table("expenses").insert(payload).execute()
    row = result.data[0] if result.data else {}
    log_activity(str(user.id), "expense_created", {"expense_id": row.get("id"), "amount": data.amount})
    return row


@router.put("/expenses/{expense_id}")
def update_expense(expense_id: str, data: ExpenseUpdate, user=Depends(verify_user)):
    payload = data.model_dump(exclude_unset=True)
    if not payload:
        raise HTTPException(status_code=400, detail="No changes provided.")
    result = (get_db().table("expenses").update(payload).eq("id", expense_id)
              .eq("user_id", str(user.id)).execute())
    if not result.data:
        raise HTTPException(status_code=404, detail="Expense not found.")
    log_activity(str(user.id), "expense_updated", {"expense_id": expense_id})
    return result.data[0]


@router.delete("/expenses/{expense_id}")
def delete_expense(expense_id: str, user=Depends(verify_user)):
    result = (get_db().table("expenses").delete().eq("id", expense_id)
              .eq("user_id", str(user.id)).execute())
    if not result.data:
        raise HTTPException(status_code=404, detail="Expense not found.")
    log_activity(str(user.id), "expense_deleted", {"expense_id": expense_id})
    return {"message": "Expense deleted"}


@router.get("/suppliers")
def list_suppliers(user=Depends(verify_user)):
    result = (get_db().table("suppliers").select("*")
              .eq("user_id", str(user.id)).order("name").execute())
    return result.data or []


@router.post("/suppliers")
def create_supplier(data: SupplierCreate, user=Depends(verify_user)):
    db = get_db()
    existing = (db.table("suppliers").select("id,name")
                .eq("user_id", str(user.id)).execute()).data or []
    if any(row.get("name", "").casefold() == data.name.casefold() for row in existing):
        raise HTTPException(status_code=409, detail="A supplier with this name already exists.")
    payload = data.model_dump(exclude_none=True)
    payload["user_id"] = str(user.id)
    try:
        result = db.table("suppliers").insert(payload).execute()
    except Exception as error:
        if "23505" in str(error) or "duplicate key" in str(error).lower():
            raise HTTPException(status_code=409, detail="A supplier with this name already exists.")
        raise HTTPException(status_code=500, detail="Supplier could not be saved.")
    if not result.data:
        raise HTTPException(status_code=500, detail="Supplier could not be saved.")
    supplier = result.data[0]
    log_activity(str(user.id), "supplier_created", {"supplier_id": supplier.get("id")})
    return supplier


@router.put("/suppliers/{supplier_id}")
def update_supplier(supplier_id: str, data: SupplierUpdate, user=Depends(verify_user)):
    payload = data.model_dump(exclude_unset=True)
    if not payload:
        raise HTTPException(status_code=400, detail="No changes provided.")
    db = get_db()
    existing = (db.table("suppliers").select("id,name")
                .eq("id", supplier_id).eq("user_id", str(user.id)).execute()).data
    if not existing:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    if payload.get("name"):
        suppliers = (db.table("suppliers").select("id,name")
                     .eq("user_id", str(user.id)).execute()).data or []
        if any(row["id"] != supplier_id and row.get("name", "").casefold() == payload["name"].casefold()
               for row in suppliers):
            raise HTTPException(status_code=409, detail="A supplier with this name already exists.")
    if payload.get("name") and payload["name"].casefold() != existing[0]["name"].casefold():
        for table_name in ("products", "purchases"):
            referenced = (db.table(table_name).select("id,supplier")
                          .eq("user_id", str(user.id)).execute()).data or []
            if any((row.get("supplier") or "").casefold() == existing[0]["name"].casefold()
                   for row in referenced):
                raise HTTPException(
                    status_code=409,
                    detail="This supplier is referenced by product or purchase history. Create a new supplier record instead of renaming it.",
                )
    try:
        result = (db.table("suppliers").update(payload)
                  .eq("id", supplier_id).eq("user_id", str(user.id)).execute())
    except Exception as error:
        if "23505" in str(error) or "duplicate key" in str(error).lower():
            raise HTTPException(status_code=409, detail="A supplier with this name already exists.")
        raise HTTPException(status_code=500, detail="Supplier could not be updated.")
    if not result.data:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    log_activity(str(user.id), "supplier_updated", {"supplier_id": supplier_id})
    return result.data[0]


@router.delete("/suppliers/{supplier_id}")
def delete_supplier(supplier_id: str, user=Depends(verify_user)):
    db = get_db()
    existing = (db.table("suppliers").select("id,name")
                .eq("id", supplier_id).eq("user_id", str(user.id)).execute()).data
    if not existing:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    supplier_name = existing[0]["name"].casefold()
    for table_name in ("products", "purchases"):
        referenced = (db.table(table_name).select("id,supplier")
                      .eq("user_id", str(user.id)).execute()).data or []
        if any((row.get("supplier") or "").casefold() == supplier_name for row in referenced):
            raise HTTPException(
                status_code=409,
                detail="This supplier is referenced by product or purchase history and cannot be deleted.",
            )
    result = (db.table("suppliers").delete()
              .eq("id", supplier_id).eq("user_id", str(user.id)).execute())
    if not result.data:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    log_activity(str(user.id), "supplier_deleted", {"supplier_id": supplier_id})
    return {"message": "Supplier deleted"}


# =========================
# FINANCIAL CALCULATIONS
# =========================

@router.post("/finance/landed-cost")
def landed_cost_endpoint(
    data: LandedCostRequest,
    user=Depends(verify_user)
):
    return calculate_landed_cost(**data.model_dump())


@router.post("/finance/profit")
def profit_endpoint(
    data: ProfitRequest,
    user=Depends(verify_user)
):
    return calculate_profit(**data.model_dump())


@router.post("/finance/selling-price")
def selling_price_endpoint(
    data: PriceRequest,
    user=Depends(verify_user)
):
    return calculate_selling_price(**data.model_dump())


@router.post("/finance/break-even")
def break_even_endpoint(
    data: BreakEvenRequest,
    user=Depends(verify_user)
):
    return calculate_break_even(**data.model_dump())


# =========================
# AI AGENTS
# =========================

def _central_assistant_command_response(message: str, user) -> Optional[str]:
    """Run only the small, explicit allowlist of safe assistant actions."""
    command = " ".join(message.casefold().strip().rstrip(".!?").split())
    if command in {"generate business report", "show business report", "summarize my business"}:
        dashboard = dashboard_endpoint(user)
        totals = dashboard["totals"]
        fmt = lambda value: "incomplete" if value is None else f"₹{float(value):,.2f}"
        report = (
            "Recorded business report: "
            f"revenue {fmt(totals['revenue'])}; purchases {fmt(totals['purchases'])}; "
            f"expenses {fmt(totals['expenses'])}; gross profit {fmt(totals['gross_profit'])}; "
            f"net profit {fmt(totals['net_profit'])}; inventory value {fmt(totals['inventory_value'])}; "
            f"{len(dashboard['low_stock_products'])} low-stock product(s)."
        )
        log_activity(str(user.id), "assistant_report_generated", {})
        return report

    if command in {"run low stock check", "check low stock", "check for low stock"}:
        try:
            outcome = run_automation("low_stock", user)
        except HTTPException as error:
            if "disabled" in str(error.detail).lower():
                return "I could not run the low-stock check: enable Low-stock alerts in Automation first."
            return f"I could not run the low-stock check: {error.detail}"
        details = outcome.get("result") or {}
        return (
            "Low-stock check completed using your current inventory. "
            f"It found {details.get('low_stock_count', 0)} low-stock product(s) and "
            f"created {details.get('notifications_created', 0)} new notification(s)."
        )

    return None

@router.post("/agents/chat")
async def agent_chat_endpoint(
    data: AgentRequest,
    user=Depends(verify_user)
):
    db = get_db()
    user_id = str(user.id)
    _check_ai_rate_limit(user_id)
    conversation_id = data.conversation_id

    if conversation_id:
        conversation = (db.table("ai_conversations").select("id,agent")
                        .eq("id", conversation_id).eq("user_id", user_id)
                        .execute()).data
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if conversation[0]["agent"] != data.agent:
            raise HTTPException(status_code=409, detail="The selected agent does not match this conversation.")
    else:
        created = db.table("ai_conversations").insert({
            "user_id": user_id,
            "agent": data.agent,
            "title": data.message[:160],
        }).execute()
        if not created.data:
            raise HTTPException(status_code=500, detail="Conversation could not be created.")
        conversation_id = created.data[0]["id"]

    history = (db.table("ai_messages").select("role,content")
               .eq("conversation_id", conversation_id).eq("user_id", user_id)
               .order("created_at", desc=True).limit(12).execute()).data or []
    history.reverse()

    db.table("ai_messages").insert({
        "user_id": user_id,
        "conversation_id": conversation_id,
        "role": "user",
        "agent": data.agent,
        "content": data.message,
    }).execute()

    context = _agent_business_context(db, user_id, data.agent)
    central_action_reply = (
        _central_assistant_command_response(data.message, user)
        if data.agent == "central_assistant" else None
    )
    deterministic_reply = (
        _deterministic_financial_answer(data.message, context)
        if data.agent == "financial_advisor" else None
    )
    if central_action_reply:
        response = {"agent": data.agent, "reply": central_action_reply}
    elif deterministic_reply:
        response = {"agent": data.agent, "reply": deterministic_reply}
    else:
        response = await ask_agent(
            data.agent,
            data.message,
            history=history,
            business_context=context,
        )
    if response.get("error"):
        log_activity(user_id, "ai_request_failed", {"agent": data.agent})
    reply = response.get("reply")
    if reply:
        db.table("ai_messages").insert({
            "user_id": user_id,
            "conversation_id": conversation_id,
            "role": "assistant",
            "agent": data.agent,
            "content": reply,
        }).execute()
    db.table("ai_conversations").update({
        "updated_at": datetime.now(timezone.utc).isoformat()
    }).eq("id", conversation_id).eq("user_id", user_id).execute()
    log_activity(user_id, "ai_message_sent", {
        "conversation_id": conversation_id,
        "agent": data.agent,
    })
    return {**response, "conversation_id": conversation_id}


def _agent_business_context(db, user_id: str, agent: str) -> dict:
    """Build a small, privacy-filtered context from only this user's records."""
    products = _all_user_rows(db, "products", user_id, "created_at")
    sales = _all_user_rows(db, "sales", user_id, "sale_date")
    purchases = _all_user_rows(db, "purchases", user_id, "purchase_date")
    expenses = _all_user_rows(db, "expenses", user_id, "expense_date")

    by_product = {str(p["id"]): p for p in products}
    sales_revenue = sum_money(s.get("total_amount") for s in sales)
    expense_total = sum_money(e.get("amount") for e in expenses)
    purchase_total = sum_money(
        sum((Decimal(str(p.get(k) or 0)) for k in (
            "purchase_cost", "shipping_cost", "customs_cost", "other_costs"
        )), Decimal("0"))
        for p in purchases
    )
    has_complete_cogs = all(s.get("gross_profit") is not None for s in sales)
    gross_profit = sum_money(
        s.get("gross_profit") for s in sales
    ) if has_complete_cogs else None

    product_summary = []
    for product in products:
        cost_value = (
            product.get("landed_cost_per_unit")
            if product.get("landed_cost_per_unit") is not None
            else product.get("purchase_cost")
        )
        price_value = product.get("selling_price")
        cost = Decimal(str(cost_value)) if cost_value is not None else None
        price = Decimal(str(price_value)) if price_value is not None else None
        unit_profit = price - cost if cost is not None and price is not None else None
        product_summary.append({
            "name": product.get("name"),
            "category": product.get("category"),
            "stock_quantity": int(product.get("stock_quantity") or 0),
            "unit_cost": money(cost) if cost is not None else None,
            "selling_price": money(price) if price is not None else None,
            "current_unit_profit_estimate": money(unit_profit) if unit_profit is not None else None,
            "current_margin_estimate_percent": money(unit_profit / price * 100) if unit_profit is not None and price else None,
        })

    monthly = {}
    for table_rows, date_field, amount_fn, kind in (
        (sales, "sale_date", lambda r: Decimal(str(r.get("total_amount") or 0)), "revenue"),
        (purchases, "purchase_date", lambda r: sum((Decimal(str(r.get(k) or 0)) for k in ("purchase_cost", "shipping_cost", "customs_cost", "other_costs")), Decimal("0")), "purchases"),
        (expenses, "expense_date", lambda r: Decimal(str(r.get("amount") or 0)), "expenses"),
    ):
        for row in table_rows:
            date_value = _record_datetime(row, date_field)
            if date_value:
                month_key = date_value.strftime("%Y-%m")
                monthly.setdefault(month_key, {"month": month_key, "sales_count": 0,
                                               "revenue": Decimal("0"), "purchases": Decimal("0"), "expenses": Decimal("0"),
                                               "gross_profit": Decimal("0"), "gross_profit_complete": True})
                monthly[month_key][kind] += amount_fn(row)
    for row in sales:
        date_value = _record_datetime(row, "sale_date")
        if date_value:
            monthly_row = monthly.setdefault(date_value.strftime("%Y-%m"), {
                "month": date_value.strftime("%Y-%m"), "sales_count": 0,
                "revenue": Decimal("0"), "purchases": Decimal("0"), "expenses": Decimal("0"),
                "gross_profit": Decimal("0"), "gross_profit_complete": True,
            })
            monthly_row["sales_count"] += 1
            if row.get("gross_profit") is None:
                monthly_row["gross_profit_complete"] = False
            else:
                monthly_row["gross_profit"] += Decimal(str(row.get("gross_profit") or 0))
    for item in monthly.values():
        item["net_profit_after_expenses"] = (
            money(item["gross_profit"] - item["expenses"])
            if item["gross_profit_complete"] else None
        )
        for field in ("revenue", "purchases", "expenses", "gross_profit"):
            item[field] = money(item[field])

    realized_by_product = {}
    for sale in sales:
        product_id = str(sale.get("product_id"))
        item = realized_by_product.setdefault(product_id, {
            "product": by_product.get(product_id, {}).get("name", "Unknown product"),
            "revenue": Decimal("0"), "gross_profit": Decimal("0"), "gross_profit_complete": True,
        })
        item["revenue"] += Decimal(str(sale.get("total_amount") or 0))
        if sale.get("gross_profit") is None:
            item["gross_profit_complete"] = False
        else:
            item["gross_profit"] += Decimal(str(sale.get("gross_profit") or 0))
    for item in realized_by_product.values():
        item["revenue"] = money(item["revenue"])
        item["gross_profit"] = money(item["gross_profit"])
    realized_items = list(realized_by_product.values())
    highest_current_margins = sorted(
        (item for item in product_summary if item["current_margin_estimate_percent"] is not None),
        key=lambda item: item["current_margin_estimate_percent"], reverse=True,
    )[:10]
    unprofitable_products = [
        {"product": item["product"], "gross_profit": item["gross_profit"]}
        for item in realized_items
        if item["gross_profit_complete"] and item["gross_profit"] < 0
    ][:50]

    result = {
        "record_window": "All user records were aggregated. Raw examples below are limited to 50 per table.",
        "records_loaded": {
            "products": len(products), "sales": len(sales),
            "purchases": len(purchases), "expenses": len(expenses),
        },
        "totals_for_loaded_records": {
            "revenue": sales_revenue,
            "purchase_cost_outflow": purchase_total,
            "expenses": expense_total,
            "gross_profit": gross_profit,
            "net_profit_after_expenses": money(Decimal(str(gross_profit)) - Decimal(str(expense_total))) if gross_profit is not None else None,
            "gross_profit_complete": has_complete_cogs,
        },
        "products": product_summary[:50],
        "highest_current_margin_products": highest_current_margins,
        "realized_product_profit": realized_items[:50],
        "unprofitable_products": unprofitable_products,
        "realized_product_profit_complete": all(item["gross_profit_complete"] for item in realized_items),
        "monthly_performance": [monthly[k] for k in sorted(monthly)][-24:],
        "sales": [{
            "product": by_product.get(str(s.get("product_id")), {}).get("name", "Unknown product"),
            "quantity": s.get("quantity"), "unit_price": s.get("unit_price"),
            "total_amount": s.get("total_amount"), "gross_profit": s.get("gross_profit"),
            "sale_date": s.get("sale_date"),
        } for s in sales[-50:]],
        "purchases": [{
            "product": by_product.get(str(p.get("product_id")), {}).get("name", "Unknown product"),
            "quantity": p.get("quantity"), "purchase_cost": p.get("purchase_cost"),
            "shipping_cost": p.get("shipping_cost"), "customs_cost": p.get("customs_cost"),
            "other_costs": p.get("other_costs"), "purchase_date": p.get("purchase_date"),
        } for p in purchases[-50:]],
        "expenses": [{
            "category": e.get("category"), "amount": e.get("amount"),
            "expense_date": e.get("expense_date"),
        } for e in expenses[-50:]],
    }
    if agent in ("website_operations", "central_assistant"):
        configs = (db.table("website_configs").select("website_url,updated_at")
                   .eq("user_id", user_id).limit(1).execute()).data or []
        result["configured_website"] = configs[0] if configs else None
    return result


def _deterministic_financial_answer(question: str, context: dict) -> Optional[str]:
    """Answer common numeric questions from backend aggregates, never model math."""
    import re

    text = question.casefold()
    totals = context.get("totals_for_loaded_records", {})
    monthly = context.get("monthly_performance", [])
    if any(phrase in text for phrase in ("selling price", "price should i charge", "recommend a price")):
        products = context.get("products", [])
        matched = [product for product in products
                   if product.get("name") and product["name"].casefold() in text]
        if len(matched) != 1:
            return "Name one product so I can use its recorded unit cost and selling price."
        product = matched[0]
        if product.get("unit_cost") is None:
            return f"A selling price cannot be calculated for {product['name']}: its unit cost is not recorded."
        margin_match = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        if not margin_match:
            current_price = product.get("selling_price")
            shown_price = f"{money(current_price):.2f}" if current_price is not None else "not recorded"
            return (f"{product['name']} has a recorded unit cost of {money(product['unit_cost']):.2f} "
                    f"and listed selling price {shown_price}. Tell me your target margin percentage "
                    "to calculate a recommended price.")
        try:
            calculation = calculate_selling_price(product["unit_cost"], float(margin_match.group(1)))
        except ValueError:
            return "Target margin must be at least 0% and less than 100%."
        return (f"For {product['name']}, a {calculation['target_margin_percent']:.2f}% margin gives a "
                f"recommended selling price of {calculation['recommended_selling_price']:.2f} "
                f"and expected profit of {calculation['expected_profit_per_unit']:.2f} per unit, "
                "using the recorded unit cost.")

    if any(term in text for term in ("capital for", "next import", "import capital", "fund my next import")):
        return ("I need the product, planned quantity, supplier price, shipping, customs, taxes, and other "
                "known costs to estimate the capital for an import. No external rates or costs are assumed.")

    if any(word in text for word in ("profit", "profitable", "margin", "revenue", "sales", "expense", "purchase")) and any(
        word in text for word in ("this month", "monthly", "month")
    ):
        current_month = datetime.now(timezone.utc).strftime("%Y-%m")
        item = next((row for row in monthly if row.get("month") == current_month), None)
        if not item:
            return f"There are no recorded financial transactions for {current_month}."
        if "expense" in text:
            return f"Recorded expenses for {current_month}: {float(item.get('expenses') or 0):.2f}."
        if "purchase" in text:
            return f"Recorded purchase cost outflow for {current_month}: {float(item.get('purchases') or 0):.2f}."
        if "revenue" in text or "sales" in text:
            return f"Recorded sales revenue for {current_month}: {float(item.get('revenue') or 0):.2f} from {int(item.get('sales_count') or 0)} sales."
        if "margin" in text:
            return "Monthly margin is not available from the recorded data; sale cost snapshots are required."
        value = item.get("net_profit_after_expenses")
        if value is None:
            return f"I cannot calculate profit for {current_month}: one or more sales lack a saved cost snapshot."
        return f"Recorded net profit for {current_month}: {value:.2f}. This uses saved sale cost snapshots and recorded expenses."

    if any(word in text for word in ("highest margin", "best margin")):
        candidates = context.get("highest_current_margin_products", [])
        if not candidates:
            return "I cannot compare current margins because product costs or selling prices are missing."
        best = candidates[:3]
        return "Highest current estimated margins, using saved unit cost and listed selling price: " + "; ".join(
            f"{p['name']}: {p['current_margin_estimate_percent']:.2f}%" for p in best
        ) + ". These are price-based estimates, not realized sales margins."

    if "most profitable product" in text or "highest gross profit product" in text:
        products = context.get("realized_product_profit", [])
        if not context.get("realized_product_profit_complete", True):
            return "I cannot rank realized product profit accurately because some sales lack cost snapshots."
        if not products:
            return "There are no recorded sales to rank by realized gross profit."
        best = sorted(products, key=lambda product: product.get("gross_profit", 0), reverse=True)[:3]
        return "Highest recorded gross profit by product: " + "; ".join(
            f"{item['product']}: {item['gross_profit']:.2f}" for item in best
        ) + "."

    if any(word in text for word in ("losing money", "unprofitable", "negative profit")):
        if not context.get("realized_product_profit_complete", True):
            return "I cannot identify all loss-making products yet because some sales lack saved cost snapshots."
        losses = context.get("unprofitable_products", [])
        return ("Products with negative recorded gross profit: " + ", ".join(
            f"{p['product']} ({float(p['gross_profit']):.2f})" for p in losses
        ) + ".") if losses else "No product has negative gross profit in the recorded sales with complete cost snapshots."

    is_total = any(word in text for word in ("total", "how much", "current", "overall"))
    if is_total and any(word in text for word in ("net profit", "total profit", "business profit", "profit overall")):
        value = totals.get("net_profit_after_expenses")
        if value is None:
            return "I cannot calculate net profit accurately because one or more sales lack saved cost snapshots."
        return f"Recorded net profit across all loaded business records: {value:.2f}."
    if is_total and any(word in text for word in ("expense", "expenses")):
        return f"Recorded expenses across all loaded records: {float(totals.get('expenses') or 0):.2f}."
    if is_total and any(word in text for word in ("purchase", "purchases", "import")):
        return f"Recorded purchase cost outflow across all loaded records: {float(totals.get('purchase_cost_outflow') or 0):.2f}."
    if is_total and any(word in text for word in ("revenue", "sales", "sold")):
        return f"Recorded sales revenue across all loaded records: {float(totals.get('revenue') or 0):.2f} from {context.get('records_loaded', {}).get('sales', 0)} sales."
    if "cash flow" in text or "cash balance" in text:
        return "Cash flow cannot be calculated accurately yet: the records do not track payment status, dates paid, or opening cash. I can summarize recorded sales, purchases, and expenses instead."
    return None


@router.get("/ai/conversations")
def list_ai_conversations(user=Depends(verify_user)):
    result = (get_db().table("ai_conversations").select("id,agent,title,created_at,updated_at")
              .eq("user_id", str(user.id)).order("updated_at", desc=True).limit(100).execute())
    return result.data


@router.post("/ai/conversations")
def create_ai_conversation(data: ConversationCreate, user=Depends(verify_user)):
    result = get_db().table("ai_conversations").insert({
        "user_id": str(user.id), "agent": data.agent, "title": data.title
    }).execute()
    if not result.data:
        raise HTTPException(status_code=500, detail="Conversation could not be created.")
    return result.data[0]


@router.get("/ai/conversations/{conversation_id}/messages")
def list_ai_messages(conversation_id: str, user=Depends(verify_user)):
    db = get_db()
    conversation = (db.table("ai_conversations").select("id")
                    .eq("id", conversation_id).eq("user_id", str(user.id)).execute()).data
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    result = (db.table("ai_messages").select("id,role,agent,content,created_at")
              .eq("conversation_id", conversation_id).eq("user_id", str(user.id))
              .order("created_at").limit(500).execute())
    return result.data


@router.get("/notifications")
def list_notifications(user=Depends(verify_user)):
    result = (get_db().table("notifications").select("*")
              .eq("user_id", str(user.id)).order("created_at", desc=True)
              .limit(100).execute())
    return result.data


@router.get("/automations/runs")
def list_automation_runs(user=Depends(verify_user)):
    result = (get_db().table("automation_runs").select("*")
              .eq("user_id", str(user.id)).order("started_at", desc=True)
              .limit(50).execute())
    return result.data


@router.patch("/notifications/{notification_id}/read")
def mark_notification_read(notification_id: str, user=Depends(verify_user)):
    result = (get_db().table("notifications").update({
        "read_at": datetime.now(timezone.utc).isoformat()
    }).eq("id", notification_id).eq("user_id", str(user.id)).execute())
    if not result.data:
        raise HTTPException(status_code=404, detail="Notification not found.")
    return result.data[0]


@router.get("/automations/settings")
def list_automation_settings(user=Depends(verify_user)):
    result = (get_db().table("automation_settings").select("*")
              .eq("user_id", str(user.id)).order("automation_key").execute())
    return result.data


@router.put("/automations/settings")
def save_automation_setting(data: AutomationSettingUpdate, user=Depends(verify_user)):
    if data.automation_key == "low_stock":
        threshold = data.settings.get("threshold", 5)
        if type(threshold) is not int or not 0 <= threshold <= 1000000:
            raise HTTPException(status_code=422, detail="Low-stock threshold must be a whole number from 0 to 1,000,000.")
    result = get_db().table("automation_settings").upsert({
        "user_id": str(user.id),
        "automation_key": data.automation_key,
        "enabled": data.enabled,
        "settings": data.settings,
        "schedule": data.schedule,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }, on_conflict="user_id,automation_key").execute()
    log_activity(str(user.id), "automation_setting_updated", {
        "automation_key": data.automation_key, "enabled": data.enabled,
        "schedule": data.schedule,
    })
    return result.data[0] if isinstance(result.data, list) and result.data else result.data


def _create_notification_once(db, payload: dict) -> bool:
    dedupe_key = payload.get("dedupe_key")
    if dedupe_key:
        existing = (db.table("notifications").select("id")
                    .eq("user_id", payload["user_id"])
                    .eq("dedupe_key", dedupe_key).limit(1).execute()).data or []
        if existing:
            return False
    try:
        db.table("notifications").insert(payload).execute()
        return True
    except Exception as error:
        message = str(error).lower()
        if dedupe_key and ("23505" in message or "duplicate key" in message or "unique constraint" in message):
            return False
        raise


@router.post("/automations/run/{automation_key}")
def run_automation(automation_key: str, user=Depends(verify_user)):
    allowed = {
        "low_stock", "daily_summary", "sales_summary", "expense_summary",
        "website_monitor", "approval_reminders",
    }
    if automation_key not in allowed:
        raise HTTPException(status_code=404, detail="Automation not found.")
    db = get_db()
    user_id = str(user.id)
    day_key = datetime.now(timezone.utc).date().isoformat()
    idempotency_key = f"{automation_key}:{day_key}"
    previous = (db.table("automation_runs").select("id,status,result")
                .eq("user_id", user_id).eq("idempotency_key", idempotency_key)
                .limit(1).execute()).data or []

    setting = (db.table("automation_settings").select("enabled,settings")
               .eq("user_id", user_id).eq("automation_key", automation_key)
               .limit(1).execute()).data or []
    if not setting or not setting[0].get("enabled"):
        raise HTTPException(status_code=409, detail="This automation is disabled.")
    options = setting[0].get("settings") or {}
    now = datetime.now(timezone.utc)
    run_id = None
    if previous:
        prior_run = previous[0]
        if prior_run["status"] == "succeeded":
            return {**prior_run, "already_ran": True}
        if prior_run["status"] == "running":
            raise HTTPException(status_code=409, detail="This automation is already running.")
        if prior_run["status"] != "failed":
            raise HTTPException(status_code=409, detail="This automation already has a run for today.")
        claimed = (db.table("automation_runs").update({
            "status": "running", "result": {}, "error_message": None,
            "started_at": now.isoformat(), "finished_at": None,
        }).eq("id", prior_run["id"]).eq("user_id", user_id)
          .eq("status", "failed").execute()).data or []
        if not claimed:
            raise HTTPException(status_code=409, detail="This automation is already running.")
        run_id = prior_run["id"]
    else:
        try:
            started = db.table("automation_runs").insert({
                "user_id": user_id, "automation_key": automation_key,
                "idempotency_key": idempotency_key, "status": "running",
                "result": {}, "started_at": now.isoformat(),
            }).execute()
        except Exception as error:
            message = str(error).lower()
            if "23505" in message or "duplicate key" in message or "unique constraint" in message:
                raise HTTPException(status_code=409, detail="This automation is already running.")
            raise HTTPException(status_code=500, detail="Automation could not be started.")
        if not started.data:
            raise HTTPException(status_code=500, detail="Automation could not be started.")
        run_id = started.data[0]["id"]
    messages = []
    result_data = {}

    try:
        if automation_key == "low_stock":
            threshold = int(options.get("threshold", 5))
            products = _all_user_rows(db, "products", user_id, "created_at")
            low = [p for p in products if int(p.get("stock_quantity") or 0) <= threshold]
            for product in low:
                dedupe = f"low_stock:{product['id']}:{day_key}"
                if _create_notification_once(db, {
                        "user_id": user_id, "notification_type": "low_stock",
                        "title": "Low stock alert",
                        "message": f"{product.get('name','Product')} has {int(product.get('stock_quantity') or 0)} unit(s) in stock.",
                        "details": {"product_id": product["id"], "threshold": threshold},
                        "dedupe_key": dedupe,
                    }):
                    messages.append(product["id"])
            result_data = {"low_stock_count": len(low), "notifications_created": len(messages)}
        elif automation_key in ("daily_summary", "sales_summary", "expense_summary"):
            dashboard = dashboard_endpoint(user)
            totals = dashboard["totals"]
            if automation_key == "sales_summary":
                text = f"Recorded revenue: {totals['revenue']:.2f} across {totals['sales_count']} sale(s)."
                details = {"revenue": totals["revenue"], "sales_count": totals["sales_count"]}
            elif automation_key == "expense_summary":
                text = f"Recorded expenses: {totals['expenses']:.2f}."
                details = {"expenses": totals["expenses"]}
            else:
                text = (f"Revenue {totals['revenue']:.2f}; purchases {totals['purchases']:.2f}; "
                        f"expenses {totals['expenses']:.2f}; net profit "
                        f"{totals['net_profit'] if totals['net_profit'] is not None else 'unavailable' }.")
                details = totals
            dedupe = f"{automation_key}:{day_key}"
            notification_created = _create_notification_once(db, {
                "user_id": user_id, "notification_type": automation_key,
                "title": "Business summary", "message": text,
                "details": details, "dedupe_key": dedupe,
            })
            result_data = {"notification_created": notification_created}
        elif automation_key == "approval_reminders":
            pending = (db.table("approvals").select("id,action")
                       .eq("user_id", user_id).eq("status", "pending").execute()).data or []
            if pending:
                dedupe = f"approval_reminders:{day_key}"
                _create_notification_once(db, {
                    "user_id": user_id, "notification_type": automation_key,
                    "title": "Pending approvals",
                    "message": f"{len(pending)} approval request(s) are waiting for review.",
                    "details": {"approval_ids": [item["id"] for item in pending]},
                    "dedupe_key": dedupe,
                })
            result_data = {"pending_approvals": len(pending)}
        elif automation_key == "website_monitor":
            configs = (db.table("website_configs").select("website_url")
                       .eq("user_id", user_id).limit(1).execute()).data or []
            if not configs:
                raise HTTPException(status_code=409, detail="Configure a website before monitoring it.")
            health = website_health_check({"url": configs[0]["website_url"]}, user)
            result_data = health
            if health.get("status") != "Online":
                dedupe = f"website_monitor:{day_key}"
                _create_notification_once(db, {
                    "user_id": user_id, "notification_type": automation_key,
                    "title": "Website availability warning", "message": health.get("message", "Website check failed."),
                    "details": {"status": health.get("status")}, "dedupe_key": dedupe,
                })

        run = (db.table("automation_runs").update({
            "status": "succeeded", "result": result_data,
            "error_message": None, "finished_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", run_id).eq("user_id", user_id).eq("status", "running").execute())
        if not run.data:
            raise RuntimeError("Automation run state could not be saved")
        log_activity(user_id, "automation_run_succeeded", {
            "automation_key": automation_key, "run_id": run_id,
        })
        return {"status": "succeeded", "result": result_data}
    except HTTPException as error:
        db.table("automation_runs").update({
            "status": "failed", "error_message": str(error.detail)[:500],
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", run_id).eq("user_id", user_id).eq("status", "running").execute()
        log_activity(user_id, "automation_run_failed", {"automation_key": automation_key})
        raise
    except Exception:
        db.table("automation_runs").update({
            "status": "failed", "error_message": "Automation failed. Check backend logs.",
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }).eq("id", run_id).eq("user_id", user_id).eq("status", "running").execute()
        log_activity(user_id, "automation_run_failed", {"automation_key": automation_key})
        raise HTTPException(status_code=500, detail="Automation failed. Check backend logs.")


@router.post("/finance/chat")
async def finance_chat_endpoint(
    data: FinanceQuestion,
    user=Depends(verify_user)
):
    question = data.question.strip()

    if not question:
        raise HTTPException(
            status_code=400,
            detail="Question is required"
        )

    _check_ai_rate_limit(str(user.id))

    try:
        context = _agent_business_context(get_db(), str(user.id), "financial_advisor")
        deterministic_reply = _deterministic_financial_answer(question, context)
        if deterministic_reply:
            return {"agent": "financial_advisor", "reply": deterministic_reply}
        return await ask_agent(
            "financial_advisor",
            question,
            business_context=context,
        )
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Financial analysis could not be completed."
        )

# =========================
# APPROVAL CENTER
# =========================

@router.get("/approvals")
def list_approvals(user=Depends(verify_user)):
    db = get_db()
    result = (
        db.table("approvals")
        .select("*")
        .eq("user_id", str(user.id))
        .order("created_at", desc=True)
        .execute()
    )
    return result.data


@router.post("/approvals")
def create_approval(
    data: ApprovalCreate,
    user=Depends(verify_user)
):
    db = get_db()
    details = data.details
    if data.action == "archive_product":
        product_id = details.get("product_id")
        if not isinstance(product_id, str) or not product_id:
            raise HTTPException(status_code=422, detail="A product ID is required for an archive request.")
        product = (db.table("products").select("id,name,archived_at,stock_quantity")
                   .eq("id", product_id).eq("user_id", str(user.id)).execute()).data
        if not product or product[0].get("archived_at") is not None:
            raise HTTPException(status_code=404, detail="Active product not found.")
        if int(product[0].get("stock_quantity") or 0) != 0:
            raise HTTPException(status_code=409, detail="Set product stock to zero before requesting an archive.")
        details = {"product_id": product_id, "product_name": product[0].get("name")}
    try:
        result = db.rpc("create_importprofit_approval", {
            "p_user_id": str(user.id),
            "p_action": data.action,
            "p_details": details,
        }).execute()
    except Exception:
        raise HTTPException(status_code=500, detail="Approval request could not be created.")

    approval = result.data
    if isinstance(approval, list):
        approval = approval[0] if approval else None
    if not isinstance(approval, dict):
        raise HTTPException(status_code=500, detail="Approval request could not be created.")
    return approval


@router.patch("/approvals/{approval_id}")
def update_approval(
    approval_id: str,
    data: ApprovalUpdate,
    user=Depends(verify_user)
):
    db = get_db()
    try:
        result = db.rpc("decide_importprofit_approval", {
            "p_user_id": str(user.id),
            "p_approval_id": approval_id,
            "p_status": data.status,
        }).execute()
    except Exception as error:
        if "pending approval not found" in str(error).lower():
            raise HTTPException(status_code=404, detail="Pending approval not found.")
        if "product is no longer available" in str(error).lower():
            raise HTTPException(status_code=409, detail="The product is no longer available to archive.")
        if "zero stock" in str(error).lower():
            raise HTTPException(status_code=409, detail="Set product stock to zero before archiving it.")
        raise HTTPException(status_code=500, detail="Approval decision could not be recorded.")

    approval = result.data
    if isinstance(approval, list):
        approval = approval[0] if approval else None
    if not isinstance(approval, dict):
        raise HTTPException(status_code=500, detail="Approval decision could not be recorded.")
    return approval


@router.get("/approvals/{approval_id}/events")
def list_approval_events(approval_id: str, user=Depends(verify_user)):
    db = get_db()
    approval = (db.table("approvals").select("id")
                .eq("id", approval_id).eq("user_id", str(user.id)).execute()).data
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found.")
    result = (db.table("approval_events").select("*")
              .eq("approval_id", approval_id).eq("user_id", str(user.id))
              .order("created_at").execute())
    return result.data


# =========================
# ACTIVITY LOG
# =========================

@router.get("/activity")
def get_activity(user=Depends(verify_user)):
    db = get_db()
    result = (
        db.table("activity_logs")
        .select("*")
        .eq("user_id", str(user.id))
        .order("created_at", desc=True)
        .limit(100)
        .execute()
    )
    return result.data

@router.post("/website/health-check")
def website_health_check(data: WebsiteURLRequest, user=Depends(verify_user)):
    import httpx
    from urllib.parse import urljoin

    url = data.url.strip()

    if not url:
        raise HTTPException(status_code=400, detail="Website URL is required")

    try:
        current_url = url
        status_code = None
        redirect_location = None
        with httpx.Client(timeout=15, follow_redirects=False, trust_env=False) as client:
            for redirect_count in range(6):
                response = _request_public_website(client, current_url)
                try:
                    status_code = response.status_code
                    redirect_location = response.headers.get("location")
                finally:
                    response.close()
                if status_code not in (301, 302, 303, 307, 308):
                    break
                if not redirect_location or redirect_count == 5:
                    break
                current_url = urljoin(current_url, redirect_location)

        if status_code is not None and status_code < 400:
            from urllib.parse import urlparse
            log_activity(str(user.id), "website_check_succeeded", {
                "host": urlparse(url).hostname,
                "http_status": status_code,
            })
            return {
                "status": "Online",
                "message": f"Website is reachable. HTTP {status_code}",
                "http_status": status_code
            }

        from urllib.parse import urlparse
        log_activity(str(user.id), "website_check_warning", {
            "host": urlparse(url).hostname,
            "http_status": status_code,
        })
        return {
            "status": "Warning",
            "message": "Website redirect limit reached." if status_code in (301, 302, 303, 307, 308) else f"Website returned HTTP {status_code}",
            "http_status": status_code
        }

    except httpx.RequestError:
        from urllib.parse import urlparse
        log_activity(str(user.id), "website_check_failed", {
            "host": urlparse(url).hostname,
        })
        return {
            "status": "Offline",
            "message": "Unable to connect to the website."
        }


@router.get("/website/config")
def get_website_config(user=Depends(verify_user)):
    result = (get_db().table("website_configs").select("id,website_url,updated_at")
              .eq("user_id", str(user.id)).order("updated_at", desc=True)
              .limit(1).execute())
    return result.data[0] if result.data else None


@router.post("/website/configure")
def configure_website(data: WebsiteURLRequest, user=Depends(verify_user)):
    url = data.url.strip()

    if not url:
        raise HTTPException(status_code=400, detail="Website URL is required")

    _validate_public_website_url(url)

    db = get_db()

    existing = (db.table("website_configs").select("id")
                .eq("user_id", str(user.id)).limit(1).execute()).data or []
    payload = {"website_url": url, "updated_at": datetime.now(timezone.utc).isoformat()}
    if existing:
        result = (db.table("website_configs").update(payload)
                  .eq("id", existing[0]["id"]).eq("user_id", str(user.id)).execute())
    else:
        result = db.table("website_configs").insert({
            **payload, "user_id": str(user.id)
        }).execute()

    from urllib.parse import urlparse
    log_activity(str(user.id), "website_configured", {
        "host": urlparse(url).hostname,
    })

    return {
        "status": "success",
        "message": "Website address saved successfully",
        "website_url": url
    }


def _validate_public_website_url(url: str):
    import ipaddress
    import socket
    from urllib.parse import urlparse

    try:
        parsed = urlparse(url)
        port = parsed.port
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid website URL.")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="Use a valid HTTP or HTTPS website URL.")
    if parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="Website URLs cannot contain credentials.")
    if parsed.query or parsed.fragment:
        raise HTTPException(status_code=400, detail="Website URLs cannot include query parameters or fragments.")
    expected_port = 443 if parsed.scheme == "https" else 80
    if port not in (None, expected_port):
        raise HTTPException(status_code=400, detail="Only standard web ports are allowed.")
    hostname = parsed.hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(".localhost") or hostname.endswith(".local"):
        raise HTTPException(status_code=400, detail="Local and private websites are not allowed.")
    try:
        addresses = {item[4][0].split("%")[0] for item in socket.getaddrinfo(hostname, port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise HTTPException(status_code=400, detail="Local and private websites are not allowed.")
    except HTTPException:
        raise
    except (OSError, ValueError):
        raise HTTPException(status_code=400, detail="Website host could not be resolved safely.")
    return sorted(addresses)


def _request_public_website(client, url: str):
    """Connect to a validated IP directly to prevent DNS rebinding between checks."""
    import ipaddress
    from urllib.parse import urlparse

    addresses = _validate_public_website_url(url)
    parsed = urlparse(url)
    address = ipaddress.ip_address(addresses[0])
    pinned_host = f"[{address.compressed}]" if address.version == 6 else address.compressed
    if parsed.port is not None:
        pinned_host = f"{pinned_host}:{parsed.port}"
    pinned_url = parsed._replace(netloc=pinned_host).geturl()
    request = client.build_request(
        "GET",
        pinned_url,
        headers={"Host": parsed.netloc},
        extensions={"sni_hostname": parsed.hostname},
    )
    return client.send(request, stream=True, follow_redirects=False)
