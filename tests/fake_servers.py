"""最小化的本机 IMAP / SMTP 服务器，让同步和发信走真实的协议代码路径。"""

from __future__ import annotations

import base64
import re
import socketserver
import threading
from dataclasses import dataclass, field


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, handler, state) -> None:
        super().__init__(("127.0.0.1", 0), handler)
        self.state = state


class _Running:
    def __init__(self, handler) -> None:
        self.log: list[str] = []
        self._server = _Server(handler, self)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@dataclass
class StoredMail:
    uid: int
    raw: bytes
    flags: set[str] = field(default_factory=set)


class _ImapHandler(socketserver.StreamRequestHandler):
    def send(self, text: str) -> None:
        self.wfile.write((text + "\r\n").encode("utf-8"))

    def handle(self) -> None:
        server: FakeImap = self.server.state
        self.send("* OK fake IMAP ready")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            tag, _, command = line.decode("utf-8").rstrip("\r\n").partition(" ")
            verb = command.split(" ", 1)[0].upper()
            server.log.append("LOGIN ***" if verb == "LOGIN" else command)
            if verb == "CAPABILITY":
                self.send("* CAPABILITY IMAP4rev1 ID")
            elif verb == "LOGIN":
                user, password = re.findall(r'"((?:[^"\\]|\\.)*)"', command)
                if (user, password) != (server.username, server.password):
                    self.send(f"{tag} NO [AUTHENTICATIONFAILED] invalid credentials")
                    continue
            elif verb == "ID":
                self.send("* ID NIL")
            elif verb in ("EXAMINE", "SELECT"):
                self.send(f"* {len(server.mails)} EXISTS")
                self.send("* 0 RECENT")
            elif verb == "UID" and command.upper().startswith("UID SEARCH"):
                self.send(" ".join(["* SEARCH", *(str(m.uid) for m in server.mails)]))
            elif verb == "UID" and command.upper().startswith("UID FETCH"):
                self._fetch(server, command)
            elif verb == "LOGOUT":
                self.send("* BYE")
                self.send(f"{tag} OK logout")
                return
            else:
                self.send(f"{tag} BAD unsupported")
                continue
            self.send(f"{tag} OK done")

    def _fetch(self, server: "FakeImap", command: str) -> None:
        wanted = {int(u) for u in command.split()[2].split(",")}
        headers_only = "[HEADER]" in command
        for sequence, mail in enumerate(server.mails, start=1):
            if mail.uid not in wanted:
                continue
            data = mail.raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n" if headers_only else mail.raw
            part = "BODY[HEADER]" if headers_only else "BODY[]"
            flags = " ".join(sorted(mail.flags))
            self.send(f"* {sequence} FETCH (UID {mail.uid} FLAGS ({flags}) RFC822.SIZE {len(mail.raw)} {part} {{{len(data)}}}")
            self.wfile.write(data)
            self.send(")")


class FakeImap(_Running):
    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        self.mails: list[StoredMail] = []
        super().__init__(_ImapHandler)

    def deliver(self, raw: bytes, *flags: str) -> StoredMail:
        mail = StoredMail(max((m.uid for m in self.mails), default=0) + 1, raw, set(flags))
        self.mails.append(mail)
        return mail

    def full_fetches(self) -> list[str]:
        return [c for c in self.log if c.upper().startswith("UID FETCH") and "BODY.PEEK[]" in c]


class _SmtpHandler(socketserver.StreamRequestHandler):
    def send(self, text: str) -> None:
        self.wfile.write((text + "\r\n").encode("ascii"))

    def handle(self) -> None:
        server: FakeSmtp = self.server.state
        self.send("220 fake ESMTP")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            command = line.decode("ascii").rstrip("\r\n")
            verb = command.split(" ", 1)[0].upper()
            server.log.append(verb)
            if verb == "EHLO":
                self.send("250-fake")
                self.send("250 AUTH PLAIN")
            elif verb == "AUTH":
                _, user, password = base64.b64decode(command.split()[2]).decode("utf-8").split("\0")
                ok = (user, password) == (server.username, server.password)
                self.send("235 accepted" if ok else "535 authentication failed")
            elif verb in ("MAIL", "RCPT", "RSET", "NOOP"):
                self.send("250 ok")
            elif verb == "DATA":
                self.send("354 go ahead")
                lines = []
                while (chunk := self.rfile.readline()) not in (b".\r\n", b""):
                    lines.append(chunk[1:] if chunk.startswith(b"..") else chunk)
                server.messages.append(b"".join(lines))
                self.send("250 queued")
            elif verb == "QUIT":
                self.send("221 bye")
                return
            else:
                self.send("502 unsupported")


class FakeSmtp(_Running):
    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        self.messages: list[bytes] = []
        super().__init__(_SmtpHandler)
