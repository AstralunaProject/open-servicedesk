import imaplib
import ssl

import pytest

from app import imap_client, mail_inbound
from app.extensions import db
from app.settings import set_setting

from .conftest import login


@pytest.fixture()
def fake_imap(monkeypatch):
    """Substitui o imaplib por um servidor falso que só registra a ordem dos comandos."""

    class FakeIMAP:
        error = imaplib.IMAP4.error
        abort = imaplib.IMAP4.abort
        created = []
        starttls_error = None

        def __init__(self, host, port, timeout=None, ssl_context=None):
            self.host = host
            self.port = port
            self.timeout = timeout
            self.ssl_context = ssl_context
            self.calls = []
            FakeIMAP.created.append(self)

        def starttls(self, ssl_context=None):
            self.calls.append("starttls")
            self.ssl_context = ssl_context
            if FakeIMAP.starttls_error is not None:
                raise FakeIMAP.starttls_error

        def login(self, user, password):
            self.calls.append("login")
            return "OK", [b"logado"]

        def select(self, mailbox="INBOX", readonly=False):
            self.calls.append("select")
            return "OK", [b"0"]

        def search(self, charset, *criteria):
            self.calls.append("search")
            return "OK", [b""]

        def logout(self):
            self.calls.append("logout")
            return "BYE", [b""]

        def shutdown(self):
            self.calls.append("shutdown")

    monkeypatch.setattr(imaplib, "IMAP4", FakeIMAP)
    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeIMAP)
    return FakeIMAP


def configure_imap(port):
    for key, value in {
        "imap_enabled": "1",
        "imap_host": "imap.empresa.test",
        "imap_port": str(port),
        "imap_user": "suporte@empresa.test",
        "imap_password": "senha-da-caixa",
    }.items():
        set_setting(key, value)
    db.session.commit()


def flashes(client):
    with client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def assert_verified(context):
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


def test_port_993_uses_verified_tls(fake_imap):
    conn = imap_client.connect("imap.empresa.test", 993, timeout=5)
    assert conn.timeout == 5
    assert conn.calls == []
    assert_verified(conn.ssl_context)


def test_other_ports_require_verified_starttls(fake_imap):
    conn = imap_client.connect("imap.empresa.test", 143)
    assert conn.calls == ["starttls"]
    assert_verified(conn.ssl_context)


def test_connect_closes_socket_when_starttls_fails(fake_imap):
    fake_imap.starttls_error = imaplib.IMAP4.abort("TLS not supported by server")
    with pytest.raises(imaplib.IMAP4.error):
        imap_client.connect("imap.empresa.test", 143)
    assert fake_imap.created[0].calls == ["starttls", "shutdown"]


def test_admin_test_button_uses_starttls_before_login(app, admin, fake_imap):
    configure_imap(143)
    client = login(app, admin)
    response = client.post("/admin/configuracoes/testar-imap")
    assert response.status_code == 302
    conn = fake_imap.created[0]
    assert conn.calls == ["starttls", "login", "select", "logout"]
    assert_verified(conn.ssl_context)
    assert flashes(client) == ["Conexão IMAP funcionando."]


def test_admin_test_button_never_sends_password_without_tls(app, admin, fake_imap):
    configure_imap(143)
    fake_imap.starttls_error = imaplib.IMAP4.abort("TLS not supported by server")
    client = login(app, admin)
    client.post("/admin/configuracoes/testar-imap")
    assert "login" not in fake_imap.created[0].calls
    assert flashes(client) == ["Falha na conexão IMAP: TLS not supported by server"]


def test_poll_mailbox_uses_verified_connection(app, admin, fake_imap):
    configure_imap(143)
    assert mail_inbound.poll_mailbox() == 0
    conn = fake_imap.created[0]
    assert conn.calls[:2] == ["starttls", "login"]
    assert conn.calls[-1] == "logout"
    assert_verified(conn.ssl_context)
