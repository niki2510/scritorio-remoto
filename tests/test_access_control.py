import re

import pytest

import app as app_module
from modules import access_control
from modules.access_control import BLACKLIST, WHITELIST, AccessControl, AccessError, resolve_client_ip

SERVER = "1.1.1.1"
PHONE = "8.8.8.8"


def test_proxy_headers_only_trusted_from_this_machine():
    headers = {"CF-Connecting-IP": PHONE}
    assert resolve_client_ip("127.0.0.1", headers) == PHONE
    assert resolve_client_ip("9.9.9.9", headers) == "9.9.9.9"
    assert resolve_client_ip("192.168.1.20", headers) == "192.168.1.20"
    assert resolve_client_ip("127.0.0.1", {"X-Forwarded-For": f"{SERVER}, {PHONE}"}) == PHONE
    assert resolve_client_ip("127.0.0.1", {"CF-Connecting-IP": "basura"}) == ""


def test_lists_only_accept_public_ips(tmp_path):
    access = AccessControl(str(tmp_path / "access.json"))
    for local in ("192.168.1.10", "10.0.0.1", "127.0.0.1", "texto"):
        with pytest.raises(AccessError):
            access.add(WHITELIST, local)
    assert access.add(WHITELIST, "2606:4700:4700::1111") == "2606:4700:4700::/64"
    assert access.is_whitelisted("2606:4700:4700::abcd")
    assert access.permits("192.168.1.10", True)
    assert not access.permits("", True)


def test_server_ip_is_protected_and_follows_changes(tmp_path):
    access = AccessControl(str(tmp_path / "access.json"))
    access.set_server_ip(SERVER)
    with pytest.raises(AccessError):
        access.remove(WHITELIST, SERVER)
    with pytest.raises(AccessError):
        access.add(BLACKLIST, SERVER)
    access.set_server_ip("9.9.9.9")
    assert not access.is_whitelisted(SERVER)
    assert access.is_whitelisted("9.9.9.9")


def test_five_wrong_codes_block_even_across_codes_and_restarts(tmp_path):
    now = [1000.0]
    path = str(tmp_path / "access.json")
    access = AccessControl(path, clock=lambda: now[0])
    challenge, code = access.create_challenge(PHONE)
    wrong = "000000" if code != "000000" else "111111"
    for remaining in (4, 3, 2):
        assert access.verify(challenge, PHONE, wrong) == ("wrong", remaining)
    access = AccessControl(path, clock=lambda: now[0])
    challenge, code = access.create_challenge(PHONE)
    wrong = "000000" if code != "000000" else "111111"
    assert access.verify(challenge, PHONE, wrong) == ("wrong", 1)
    assert access.verify(challenge, PHONE, wrong) == ("blocked", 0)
    assert AccessControl(path).is_blocked(PHONE)


def test_code_expires_and_is_bound_to_ip(tmp_path):
    now = [1000.0]
    access = AccessControl(str(tmp_path / "access.json"), clock=lambda: now[0])
    challenge, code = access.create_challenge(PHONE)
    with pytest.raises(AccessError):
        access.create_challenge(PHONE)
    assert access.verify(challenge, "9.9.9.9", code)[0] == "expired"
    now[0] += access_control.CODE_LIFETIME + 1
    assert access.verify(challenge, PHONE, code)[0] == "expired"


@pytest.fixture
def web(tmp_path, monkeypatch):
    access = AccessControl(str(tmp_path / "access.json"))
    access.set_server_ip(SERVER)
    mails = []
    monkeypatch.setattr(app_module, "ACCESS", access)
    monkeypatch.setattr(app_module.mailer, "send_mail", lambda settings, subject, body: mails.append(subject))
    monkeypatch.setattr(app_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(app_module, "check_password_hash", lambda stored, given: given == "clave")
    for key, value in {"username": "admin", "email_verification_enabled": True, "smtp_provider": "gmail",
                       "smtp_username": "a@example.com", "smtp_password": "x"}.items():
        monkeypatch.setitem(app_module.cfg, key, value)
    # El cliente de pruebas de Socket.IO no rellena REMOTE_ADDR; en real llega de cloudflared (local).
    monkeypatch.setattr(access_control, "resolve_client_ip",
                        lambda remote, headers: resolve_client_ip(remote or "127.0.0.1", headers))
    return app_module.app.test_client(), access, mails


def _from(ip):
    return {"headers": {"CF-Connecting-IP": ip}}


def _login(client, ip):
    return client.post("/login", data={"username": "admin", "password": "clave"}, **_from(ip))


def _request_code(client, ip, mails):
    assert _login(client, ip).headers["Location"].endswith("/verify")
    client.get("/verify", **_from(ip))
    client.post("/verify/send", **_from(ip))
    return re.search(r"\d{6}", mails[-1]).group()


def test_unknown_ip_needs_mailed_code_before_password(web):
    client, access, mails = web
    assert client.get("/login", **_from(PHONE)).headers["Location"].endswith("/verify")
    page = client.get("/verify", **_from(PHONE)).get_data(as_text=True)
    assert 'name="code"' in page and 'name="password"' not in page and mails == []
    code = _request_code(client, PHONE, mails)
    # Ni con la contraseña correcta se entra sin el código.
    assert client.get("/api/access", **_from(PHONE)).status_code == 401
    assert client.post("/verify", data={"code": code}, **_from(PHONE)).headers["Location"].endswith("/login")
    assert access.is_whitelisted(PHONE)
    # El código no inicia sesión por sí solo: falta usuario y contraseña.
    assert client.get("/api/access", **_from(PHONE)).status_code == 401
    assert _login(client, PHONE).headers["Location"].endswith("/")
    assert client.get("/api/access", **_from(PHONE)).status_code == 200
    assert client.get("/api/access", **_from("9.9.9.9")).status_code == 401


def test_reload_reuses_code_and_total_mail_limit(web, monkeypatch):
    client, access, mails = web
    _request_code(client, PHONE, mails)
    page = app_module.app.test_client().get("/verify", **_from(PHONE)).get_data(as_text=True)
    assert "send-form" in page and ".submit()" not in page and len(mails) == 1
    monkeypatch.setattr(access_control, "MAX_CODES_PER_HOUR_TOTAL", 1)
    with pytest.raises(AccessError):
        access.create_challenge("9.9.9.9")


def test_whitelisted_and_local_enter_without_code(web):
    client, _access, mails = web
    assert _login(client, SERVER).headers["Location"].endswith("/")
    assert _login(client, "192.168.1.30").headers["Location"].endswith("/")
    assert mails == []


def test_wrong_codes_lead_to_blocked_page(web):
    client, access, mails = web
    code = _request_code(client, PHONE, mails)
    wrong = "000000" if code != "000000" else "111111"
    responses = [client.post("/verify", data={"code": wrong}, **_from(PHONE)) for _ in range(5)]
    assert [r.status_code for r in responses] == [200, 200, 200, 200, 403]
    assert client.get("/login", **_from(PHONE)).status_code == 403
    assert access.is_blocked(PHONE)


def test_admin_manages_lists_and_socket_respects_them(web):
    client, access, _mails = web
    _login(client, SERVER)
    added = client.post("/api/access/add", json={"list": BLACKLIST, "ip": PHONE}, **_from(SERVER))
    assert added.get_json()["blacklist"][0]["ip"] == PHONE
    assert not app_module.socketio.test_client(app_module.app, headers={"CF-Connecting-IP": PHONE},
                                               auth={"agent_token": app_module.cfg["device_agent_token"]}).is_connected()
    removed = client.post("/api/access/remove", json={"list": BLACKLIST, "ip": PHONE}, **_from(SERVER))
    assert removed.get_json()["blacklist"] == []
    viewer = app_module.socketio.test_client(app_module.app, flask_test_client=client,
                                             headers={"CF-Connecting-IP": SERVER})
    assert viewer.is_connected()
    viewer.disconnect()


def test_failed_test_mail_does_not_enable_or_save(web, monkeypatch):
    client, _access, _mails = web
    app_module.cfg["email_verification_enabled"] = False
    _login(client, SERVER)

    def fail(*_args):
        raise app_module.mailer.MailError("rechazado")

    saved = []
    monkeypatch.setattr(app_module.mailer, "send_mail", fail)
    monkeypatch.setattr(app_module.config_module, "save_settings", lambda updates: saved.append(updates) or {})
    response = client.post("/api/settings/email", json={
        "smtp_provider": "gmail", "smtp_username": "b@example.com", "smtp_password": "abcd efgh",
        "verification_enabled": True}, **_from(SERVER))
    assert response.status_code == 400
    assert saved == [] and app_module.cfg["email_verification_enabled"] is False


def test_code_is_asked_only_once_per_ip(web, monkeypatch):
    client, access, mails = web
    code = _request_code(client, PHONE, mails)
    client.post("/verify", data={"code": code}, **_from(PHONE))
    _login(client, PHONE)
    client.get("/logout", **_from(PHONE))
    # Tras reiniciar la aplicación, otro navegador con la misma IP ve ya usuario y contraseña.
    monkeypatch.setattr(app_module, "ACCESS", AccessControl(access.path))
    other = app_module.app.test_client()
    page = other.get("/login", **_from(PHONE))
    assert page.status_code == 200 and 'name="password"' in page.get_data(as_text=True)
    assert _login(other, PHONE).headers["Location"].endswith("/")
    assert len(mails) == 1
