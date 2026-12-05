try:
    from .database import get_db
except ImportError:
    from database import get_db


def list_products(user_id: str):
    db = get_db()
    result = (db.table("products").select("*").eq("user_id", str(user_id))
              .order("created_at", desc=True).execute())
    return result.data


def get_product(product_id: str, user_id: str):
    db = get_db()
    result = (db.table("products").select("*").eq("id", product_id)
              .eq("user_id", str(user_id)).execute())
    return result.data[0] if result.data else None


def create_product(product: dict, user_id: str):
    db = get_db()
    result = db.table("products").insert({**product, "user_id": str(user_id)}).execute()
    return result.data


def update_product(product_id: str, user_id: str, updates: dict):
    db = get_db()
    result = (db.table("products").update(updates).eq("id", product_id)
              .eq("user_id", str(user_id)).execute())
    return result.data


def delete_product(product_id: str, user_id: str):
    db = get_db()
    result = (db.table("products").delete().eq("id", product_id)
              .eq("user_id", str(user_id)).execute())
    return result.data
