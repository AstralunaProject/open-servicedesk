"""Código que libera a configuração inicial.

Enquanto não existe nenhum usuário, quem abrir /configuracao-inicial primeiro vira administrador.
Para que isso não fique ao alcance de qualquer pessoa na rede, a tela pede um código que só aparece
para quem tem acesso ao servidor: no terminal ao iniciar e no comando
``flask --app wsgi codigo-configuracao``. O código vem da SECRET_KEY, então é o mesmo em todos os
processos e reinícios, sem precisar ser guardado.
"""

import hashlib
import hmac

from .extensions import db


def setup_code(secret_key: str) -> str:
    digest = hmac.new(secret_key.encode(), b"configuracao-inicial", hashlib.sha256).hexdigest()
    return "-".join(digest[i : i + 4] for i in range(0, 12, 4)).upper()


def check_setup_code(secret_key: str, typed: str) -> bool:
    cleaned = "".join(ch for ch in typed.upper() if ch.isalnum())
    expected = setup_code(secret_key).replace("-", "")
    return hmac.compare_digest(cleaned.encode(), expected.encode())


def pending_setup_code(app) -> str | None:
    """O código, se a configuração inicial ainda não foi feita; senão None."""
    from .models import User

    with app.app_context():
        if db.session.scalar(db.select(db.func.count(User.id))):
            return None
        return setup_code(app.config["SECRET_KEY"])
