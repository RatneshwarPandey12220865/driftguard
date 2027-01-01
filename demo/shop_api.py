"""A small shop API that ships in three versions.

* ``v1``   - the version consumers integrated with.
* ``v1.1`` - additive changes only.
* ``v2``   - a "harmless cleanup" that silently breaks its consumers.

Choose one with the ``SHOP_VERSION`` environment variable or ``create_app(version)``.
"""

from __future__ import annotations

import os
from typing import Annotated, Any

from fastapi import Body, FastAPI, HTTPException

USERS = {
    101: {"name": "Rahul Verma", "email": "rahul@example.com", "city": "Pune", "pin": "411001"},
    102: {"name": "Meera Iyer", "email": "meera@example.com", "city": "Chennai", "pin": "600001"},
}
ORDERS = [
    {"order_id": 9001, "user": 101, "total": 1499.5, "status": "paid", "sku": "KB-87", "qty": 1},
    {"order_id": 9002, "user": 102, "total": 349.0, "status": "shipped", "sku": "MS-02", "qty": 2},
]


def _user_v1(user_id: int) -> dict[str, Any]:
    u = USERS[user_id]
    return {
        "user_id": user_id,
        "name": u["name"],
        "email": u["email"],
        "address": {"city": u["city"], "postal_code": u["pin"]},
    }


def _order_v1(order: dict[str, Any]) -> dict[str, Any]:
    return {
        "order_id": order["order_id"],
        "user_id": order["user"],
        "total": order["total"],
        "status": order["status"],
        "created_at": "2026-11-02T10:15:00Z",
        "items": [{"sku": order["sku"], "quantity": order["qty"]}],
    }


def create_app(version: str = "v1") -> FastAPI:
    app = FastAPI(title="shop-api", version=version)

    @app.get("/users/{user_id}")
    def get_user(user_id: int) -> dict[str, Any]:
        if user_id not in USERS:
            raise HTTPException(404, "no such user")
        user = _user_v1(user_id)
        if version == "v1.1":
            user["loyalty_tier"] = "silver"
        if version == "v2":
            user["id"] = user.pop("user_id")
            del user["email"]
            user["address"]["postal_code"] = int(user["address"]["postal_code"])
        return user

    @app.get("/orders")
    def list_orders() -> list[dict[str, Any]]:
        orders = [_order_v1(o) for o in ORDERS]
        if version == "v1.1":
            for order in orders:
                order["currency"] = "INR"
        if version == "v2":
            for order in orders:
                order["total"] = f"{order['total']:.2f}"  # "avoid float rounding"
            orders[1]["created_at"] = None  # backfill still pending
        return orders

    @app.post("/orders", status_code=202 if version == "v2" else 201)
    def create_order(order: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        return {"order_id": 9003, "status": "queued" if version == "v2" else "paid"}

    if version != "v2":

        @app.get("/orders/{order_id}/invoice")
        def invoice(order_id: int) -> dict[str, Any]:
            return {"order_id": order_id, "url": f"https://shop.example.com/i/{order_id}.pdf"}

    return app


app = create_app(os.environ.get("SHOP_VERSION", "v1"))
