"""Conexão com a caixa IMAP sempre protegida por TLS com certificado verificado.

- Porta 993: TLS direto (IMAPS).
- Qualquer outra porta: STARTTLS obrigatório. Se o servidor não oferecer, a conexão
  falha antes do LOGIN, para que usuário e senha nunca trafeguem em texto puro.

O certificado e o nome do servidor são conferidos com `ssl.create_default_context()`,
igual ao envio por SMTP. Servidores com certificado próprio precisam da CA instalada no
sistema (ou apontada em `SSL_CERT_FILE`).
"""

import contextlib
import imaplib
import ssl

IMAPS_PORT = 993


def connect(host: str, port: int, timeout: float | None = None) -> imaplib.IMAP4:
    context = ssl.create_default_context()
    if port == IMAPS_PORT:
        return imaplib.IMAP4_SSL(host, port, ssl_context=context, timeout=timeout)
    conn = imaplib.IMAP4(host, port, timeout=timeout)
    try:
        conn.starttls(ssl_context=context)
    except BaseException:
        with contextlib.suppress(OSError):
            conn.shutdown()
        raise
    return conn
