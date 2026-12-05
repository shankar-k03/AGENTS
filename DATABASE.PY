
import os
from functools import lru_cache

from dotenv import load_dotenv
from supabase import create_client, Client

load_dotenv()


@lru_cache(maxsize=1)
def get_supabase() -> Client:
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

    if not url or not key:
        raise RuntimeError(
            "Supabase server credentials are not configured."
        )

    return create_client(url, key)


def get_dashboard_data(owner_id: str):
    db = get_supabase()

    products = (
        db.table("products")
        .select("*")
        .eq("owner_id", owner_id)
        .execute()
    )

    sales = (
        db.table("sales")
        .select("*")
        .eq("owner_id", owner_id)
        .execute()
    )

    expenses = (
        db.table("expenses")
        .select("*")
        .eq("owner_id", owner_id)
        .execute()
    )

    inventory = (
        db.table("inventory")
        .select("*")
        .eq("owner_id", owner_id)
        .execute()
    )

    approvals = (
        db.table("approvals")
        .select("*")
        .eq("owner_id", owner_id)
        .eq("status", "pending")
        .execute()
    )

    activities = (
        db.table("activity_log")
        .select("*")
        .eq("owner_id", owner_id)
        .order("created_at", desc=True)
        .limit(10)
        .execute()
    )

    return {
        "products": products.data or [],
        "sales": sales.data or [],
        "expenses": expenses.data or [],
        "inventory": inventory.data or [],
        "approvals": approvals.data or [],
        "activities": activities.data or [],
    }


def create_activity(owner_id: str, action: str, details: dict):
    db = get_supabase()

    return (
        db.table("activity_log")
        .insert({
            "owner_id": owner_id,
            "action": action,
            "details": details
        })
        .execute()
    )


def create_approval(
    owner_id: str,
    action_type: str,
    description: str,
    payload: dict
):
    db = get_supabase()

    return (
        db.table("approvals")
        .insert({
            "owner_id": owner_id,
            "action_type": action_type,
            "description": description,
            "payload": payload,
            "status": "pending"
        })
        .execute()
    )


def list_approvals(owner_id: str):
    db = get_supabase()

    return (
        db.table("approvals")
        .select("*")
        .eq("owner_id", owner_id)
        .order("created_at", desc=True)
        .execute()
    ).data or []


def update_approval(
    owner_id: str,
    approval_id: str,
    new_status: str
):
    db = get_supabase()

    return (
        db.table("approvals")
        .update({"status": new_status})
        .eq("owner_id", owner_id)
        .eq("id", approval_id)
        .eq("status", "pending")
        .execute()
    )


def add_product(owner_id: str, product: dict):
    db = get_supabase()

    product["owner_id"] = owner_id

    return (
        db.table("products")
        .insert(product)
        .execute()
    )


def get_business_context(owner_id: str):
    db = get_supabase()

    products = (
        db.table("products")
        .select("name,category,description,unit_cost,selling_price,stock_quantity")
        .eq("owner_id", owner_id)
        .limit(100)
        .execute()
    )

    inventory = (
        db.table("inventory")
        .select("product_id,quantity,location")
        .eq("owner_id", owner_id)
        .limit(100)
        .execute()
    )

    sales = (
        db.table("sales")
        .select("product_id,quantity,unit_price,total,created_at")
        .eq("owner_id", owner_id)
        .limit(100)
        .execute()
    )

    expenses = (
        db.table("expenses")
        .select("category,amount,description,created_at")
        .eq("owner_id", owner_id)
        .limit(100)
        .execute()
    )

    return {
        "products": products.data or [],
        "inventory": inventory.data or [],
        "sales": sales.data or [],
        "expenses": expenses.data or []
    }
