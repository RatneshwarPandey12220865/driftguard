## Contract check FAILED: shop-api

`#2 (v1.1)` compared with `v2`. Suggested version bump: **major**.

| Breaking | Risky | Safe | Waived |
|---:|---:|---:|---:|
| 8 | 2 | 0 | 1 |

### Breaking

| Rule | Endpoint | Field | Change | Affects |
|---|---|---|---|---|
| `RS108` | `GET /orders` | `$[].created_at` | can now be null: string(date-time) -> string(date-time) \| null | billing-worker |
| `RS101` | `GET /orders` | `$[].currency` | 'currency' was removed | - |
| `RS106` | `GET /orders` | `$[].total` | number -> string | mobile-app, billing-worker |
| `OP003` | `GET /orders/{order_id}/invoice` | `-` | GET /orders/{order_id}/invoice no longer returns 200 | billing-worker |
| `RS101` | `GET /users/{user_id}` | `email` | 'email' was removed | mobile-app |
| `RS101` | `GET /users/{user_id}` | `loyalty_tier` | 'loyalty_tier' was removed | - |
| `RS103` | `GET /users/{user_id}` | `user_id` | 'user_id' looks renamed to 'id' | mobile-app |
| `OP003` | `POST /orders` | `-` | POST /orders no longer returns 201 | - |

### Risky

| Rule | Endpoint | Field | Change | Affects |
|---|---|---|---|---|
| `OP004` | `GET /orders/{order_id}/invoice` | `-` | GET /orders/{order_id}/invoice can now return 404 | billing-worker |
| `OP004` | `POST /orders` | `-` | POST /orders can now return 202 | - |

### Waived

- `RS106` GET /users/{user_id} `$.address.postal_code`: No consumer parses postal codes; agreed in API review (until 2030-12-31)
