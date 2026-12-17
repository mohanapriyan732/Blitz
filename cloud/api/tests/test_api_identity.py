"""Identity endpoint backed by the caller's profile row."""


async def test_me_returns_identity_and_profile(client, users, auth_headers, fake_jwks):
    response = await client.get("/v1/me", headers=auth_headers(users["alice"]))
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(users["alice"])
    assert body["role"] == "authenticated"
    assert body["profile"]["display_name"] == "alice"
    assert body["profile"]["timezone"] == "UTC"


async def test_me_is_never_cross_user(client, users, auth_headers, fake_jwks):
    alice = (await client.get("/v1/me", headers=auth_headers(users["alice"]))).json()
    bob = (await client.get("/v1/me", headers=auth_headers(users["bob"]))).json()
    assert alice["user_id"] == str(users["alice"])
    assert bob["user_id"] == str(users["bob"])
    assert alice["profile"]["display_name"] == "alice"
    assert bob["profile"]["display_name"] == "bob"
    assert alice["user_id"] != bob["user_id"]
