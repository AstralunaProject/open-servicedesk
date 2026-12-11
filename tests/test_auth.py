from app.extensions import db
from app.models import Category, Group, User
from app.settings import set_setting
from app.setup_code import pending_setup_code, setup_code

from .conftest import PASSWORD, login


def test_first_access_redirects_to_setup_and_creates_admin(tmp_path):
    from app import create_app

    app = create_app(
        {"TESTING": True, "WTF_CSRF_ENABLED": False, "DATA_DIR": str(tmp_path), "SECRET_KEY": "x"}
    )
    client = app.test_client()
    assert client.get("/").location.endswith("/configuracao-inicial")
    response = client.post(
        "/configuracao-inicial",
        data={
            "setup_code": setup_code("x").lower().replace("-", " "),
            "company_name": "Padaria Central",
            "name": "Dona Maria",
            "email": "maria@padaria.com",
            "password": "12345678",
            "confirm": "12345678",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        admin = db.session.scalar(db.select(User))
        assert admin.is_admin
        assert db.session.scalar(db.select(db.func.count(Group.id))) > 0
        assert db.session.scalar(db.select(db.func.count(Category.id))) > 0
    assert client.get("/configuracao-inicial").status_code == 302


def test_setup_requires_the_code_from_the_server(tmp_path):
    from app import create_app

    app = create_app(
        {"TESTING": True, "WTF_CSRF_ENABLED": False, "DATA_DIR": str(tmp_path), "SECRET_KEY": "x"}
    )
    client = app.test_client()
    data = {"name": "Intruso", "email": "x@rede.local", "password": "12345678", "confirm": "12345678"}
    for code in ("", "0000-0000-0000", setup_code("outra chave")):
        response = client.post("/configuracao-inicial", data={**data, "setup_code": code})
        assert response.status_code == 403
    assert pending_setup_code(app) == setup_code("x")
    with app.app_context():
        assert db.session.scalar(db.select(db.func.count(User.id))) == 0


def test_setup_code_command(tmp_path):
    from app import create_app

    app = create_app(
        {"TESTING": True, "WTF_CSRF_ENABLED": False, "DATA_DIR": str(tmp_path), "SECRET_KEY": "x"}
    )
    runner = app.test_cli_runner()
    assert runner.invoke(args=["codigo-configuracao"]).output.strip() == setup_code("x")
    with app.app_context():
        db.session.add(User(name="A", email="a@b.c", role="admin"))
        db.session.commit()
    assert pending_setup_code(app) is None
    assert "já foi feita" in runner.invoke(args=["codigo-configuracao"]).output


def test_login_rejects_wrong_password(app, requester):
    client = app.test_client()
    response = client.post("/entrar", data={"email": requester.email, "password": "errada"})
    assert response.status_code == 401


def test_login_blocks_after_repeated_failures(app, requester):
    client = app.test_client()
    for _ in range(10):
        client.post("/entrar", data={"email": requester.email, "password": "errada"})
    response = client.post("/entrar", data={"email": requester.email, "password": PASSWORD})
    assert response.status_code == 429


def test_login_blocks_ip_trying_many_emails(app, requester):
    client = app.test_client()
    for i in range(50):
        client.post("/entrar", data={"email": f"alvo{i}@empresa.com", "password": "errada"})
    response = client.post("/entrar", data={"email": requester.email, "password": PASSWORD})
    assert response.status_code == 429

    other_ip = app.test_client()
    response = other_ip.post(
        "/entrar",
        data={"email": requester.email, "password": PASSWORD},
        environ_base={"REMOTE_ADDR": "10.0.0.2"},
    )
    assert response.status_code == 302


def test_inactive_user_cannot_login(app, requester):
    requester.active = False
    db.session.commit()
    response = app.test_client().post("/entrar", data={"email": requester.email, "password": PASSWORD})
    assert response.status_code == 401


def test_login_ignores_external_next(app, requester):
    client = app.test_client()
    response = client.post(
        "/entrar?next=//evil.example.com", data={"email": requester.email, "password": PASSWORD}
    )
    assert response.location == "/"


def test_requester_cannot_open_admin_or_assets(app, requester):
    client = login(app, requester)
    assert client.get("/admin/usuarios").status_code == 403
    assert client.get("/ativos/").status_code == 403


def test_last_admin_cannot_be_demoted(app, admin):
    client = login(app, admin)
    client.post(
        f"/admin/usuarios/{admin.id}",
        data={"name": admin.name, "email": admin.email, "role": "user", "active": "1"},
    )
    db.session.refresh(admin)
    assert admin.is_admin


def test_registration_respects_allowed_domains(app, admin):
    from app.settings import set_setting

    set_setting("allow_registration", "1")
    set_setting("registration_domains", "empresa.com")
    db.session.commit()
    client = app.test_client()
    data = {"name": "Zé", "password": "12345678", "confirm": "12345678"}
    client.post("/cadastro", data={**data, "email": "ze@gmail.com"})
    assert db.session.scalar(db.select(User).where(User.email == "ze@gmail.com")) is None
    client.post("/cadastro", data={**data, "email": "ze@empresa.com"})
    assert db.session.scalar(db.select(User).where(User.email == "ze@empresa.com")) is not None


def _enable_mail():
    set_setting("notify_enabled", "1")
    set_setting("smtp_host", "smtp.test")
    set_setting("smtp_from", "suporte@empresa.com")
    db.session.commit()


def test_reset_link_ignores_host_header(app, requester):
    _enable_mail()
    client = app.test_client()
    client.post("/esqueci-senha", data={"email": requester.email}, headers={"Host": "evil.example"})
    body = app.extensions["outbox"][-1].get_content()
    assert "http://chamados.test/redefinir-senha/" in body
    assert "evil.example" not in body


def test_reset_not_sent_without_base_url(app, requester):
    _enable_mail()
    app.config["BASE_URL"] = ""
    client = app.test_client()
    response = client.post(
        "/esqueci-senha", data={"email": requester.email}, headers={"Host": "evil.example"}
    )
    assert response.status_code == 302
    assert not app.extensions.get("outbox")


def test_remember_cookie_follows_session_cookie_secure(tmp_path, monkeypatch):
    from app import create_app

    monkeypatch.setenv("SESSION_COOKIE_SECURE", "1")
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path), "SECRET_KEY": "x"})
    assert app.config["SESSION_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SECURE"] is True
    assert app.config["REMEMBER_COOKIE_SAMESITE"] == "Lax"


def test_password_change_ends_other_sessions(app, requester):
    current = login(app, requester)
    other = login(app, requester)
    data = {"current": PASSWORD, "password": "nova-senha-123", "confirm": "nova-senha-123"}
    current.post("/perfil/senha", data=data)
    assert current.get("/perfil").status_code == 200
    assert other.get("/perfil").status_code == 302


def test_password_reset_ends_open_sessions(app, requester):
    from app.views.auth import _serializer

    client = login(app, requester)
    token = _serializer().dumps({"id": requester.id, "h": requester.password_hash[-16:]})
    app.test_client().post(
        f"/redefinir-senha/{token}", data={"password": "nova-senha-123", "confirm": "nova-senha-123"}
    )
    assert client.get("/perfil").status_code == 302


def test_api_token_still_works_after_password_change(app, requester):
    token = requester.generate_api_token()
    requester.set_password("nova-senha-123")
    db.session.commit()
    response = app.test_client().get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200


def test_reset_requests_are_limited_per_ip(app, requester):
    _enable_mail()
    client = app.test_client()
    for _ in range(5):
        assert client.post("/esqueci-senha", data={"email": requester.email}).status_code == 302
    assert client.post("/esqueci-senha", data={"email": requester.email}).status_code == 429
    assert len(app.extensions["outbox"]) == 5
