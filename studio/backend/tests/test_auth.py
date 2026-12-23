from studio.api import emailer


def test_register_me_logout_login(browser):
    user = browser.register(verify=False)
    assert user["email"] == "ada@example.com" and user["email_verified"] is False
    me = browser.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["user"]["id"] == user["id"]
    assert browser.post("/api/auth/logout").status_code == 200
    assert browser.get("/api/auth/me").status_code == 401
    bad = browser.post("/api/auth/login", json={"email": "ada@example.com", "password": "wrong password!!"})
    assert bad.status_code == 401
    good = browser.post("/api/auth/login", json={"email": "ADA@example.com", "password": "correct horse battery"})
    assert good.status_code == 200
    browser.csrf = good.json()["csrf_token"]
    assert browser.get("/api/auth/me").json()["user"]["email"] == "ada@example.com"


def test_duplicate_email_and_weak_password(browser, make_browser):
    browser.register()
    other = make_browser()
    assert other.post("/api/auth/register", json={"email": "ada@example.com", "password": "another long one"}).status_code == 409
    assert other.post("/api/auth/register", json={"email": "bob@example.com", "password": "short"}).status_code == 400


def test_email_verification(browser):
    browser.register(verify=False)
    token = emailer.OUTBOX[-1]["body"].split("token=")[1].split()[0]
    assert browser.post("/api/auth/verify-email", json={"token": token}).status_code == 200
    assert browser.get("/api/auth/me").json()["user"]["email_verified"] is True
    # A link works once.
    assert browser.post("/api/auth/verify-email", json={"token": token}).status_code == 400


def test_password_reset_signs_out_everywhere(browser, make_browser):
    browser.register()
    other = make_browser()
    assert other.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"}).status_code == 202
    assert len(emailer.OUTBOX) == 1  # Only the verification email: unknown addresses get nothing.
    assert other.post("/api/auth/password-reset/request", json={"email": "ada@example.com"}).status_code == 202
    token = emailer.OUTBOX[-1]["body"].split("token=")[1].split()[0]
    response = other.post("/api/auth/password-reset/confirm", json={"token": token, "new_password": "a brand new secret"})
    assert response.status_code == 200
    assert browser.get("/api/auth/me").status_code == 401
    login = other.post("/api/auth/login", json={"email": "ada@example.com", "password": "a brand new secret"})
    assert login.status_code == 200


def test_csrf_is_required_for_changes(browser):
    browser.register()
    response = browser.client.post("/api/projects", json={"name": "No token"})
    assert response.status_code == 403
    response = browser.client.post("/api/projects", json={"name": "Wrong"}, headers={"X-CSRF-Token": "nope"})
    assert response.status_code == 403
    assert browser.post("/api/projects", json={"name": "Right"}).status_code == 201


def test_login_rate_limit(browser, make_browser):
    browser.register()
    attacker = make_browser()
    codes = [attacker.post("/api/auth/login", json={"email": "ada@example.com", "password": "guess number x"}).status_code
             for _ in range(12)]
    assert codes[:10] == [401] * 10 and 429 in codes[10:]


def test_admin_routes_need_admin(browser):
    browser.register()
    assert browser.get("/api/admin/overview").status_code == 403
