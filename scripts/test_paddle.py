import httpx, json, os

r = httpx.post(
    "https://sandbox-api.paddle.com/transactions",
    headers={"Authorization": f"Bearer {os.environ['PADDLE_API_KEY']}"},
    json={
        "items": [{"price_id": "pri_01m85zpfg5na9q51q36vh08r0c", "quantity": 1}],
        "collection_mode": "automatic",
        "custom_data": {"tenant_id": "test", "key_id": "test"},
    },
)
print(r.status_code)
print(json.dumps(r.json(), indent=2))