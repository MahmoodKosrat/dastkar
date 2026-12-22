"""A stand-in for Firebase, for the tests and the rehearsal: Google's token endpoint and FCM's HTTP v1 send, over plain
HTTP on this machine (or the rehearsal's private network). Nothing in the application imports it. It shows that the
real sender and the worker's error handling work, not that a phone receives anything.

    python -m push.stub <port> <folder> <its own address>    # writes <folder>/service-account.json and serves
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

PROJECT, ACCESS_TOKEN = "rehearsal", "stub-access-token"
FCM_ERROR = "type.googleapis.com/google.firebase.fcm.v1.FcmError"


class Stub:
    def __init__(self):
        self.sent = []  # the `message` of every send that was authorised
        self.replies = []  # (status, error code, retry after) for the next sends; empty: accept
        self.token_status = 200
        self.server = None
        self.url = ""

    def reply(self, status, error_code=None, retry_after=None):
        self.replies.append((status, error_code, retry_after))

    def start(self, host="127.0.0.1", port=0):
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # the requests name installations: nothing is printed

            def answer(self, status, body, headers=()):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.answer(200, stub.sent)

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.path == "/token":
                    if stub.token_status != 200:
                        return self.answer(stub.token_status, {"error": "invalid_grant"})
                    return self.answer(200, {"access_token": ACCESS_TOKEN, "expires_in": 3600, "token_type": "Bearer"})
                if self.path != f"/v1/projects/{PROJECT}/messages:send":
                    return self.answer(404, {"error": {"code": 404, "status": "NOT_FOUND"}})
                if self.headers.get("Authorization") != f"Bearer {ACCESS_TOKEN}":
                    return self.answer(401, {"error": {"code": 401, "status": "UNAUTHENTICATED"}})
                status, code, retry_after = stub.replies.pop(0) if stub.replies else (200, None, None)
                stub.sent.append(json.loads(body)["message"])
                if status == 200:
                    return self.answer(200, {"name": f"projects/{PROJECT}/messages/{len(stub.sent)}"})
                details = [{"@type": FCM_ERROR, "errorCode": code}] if code else []
                headers = [("Retry-After", str(retry_after))] if retry_after else []
                self.answer(status, {"error": {"code": status, "status": code or "ERROR", "details": details}}, headers)

        self.server = ThreadingHTTPServer((host, port), Handler)
        self.url = f"http://{host}:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    def credentials(self, folder, url=None):
        """A service account file like Google's, with a key made now, whose tokens come from this stand-in."""
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        path = Path(folder) / "service-account.json"
        path.write_text(json.dumps({
            "type": "service_account", "project_id": PROJECT, "private_key_id": "stub", "private_key": pem.decode(),
            "client_email": "push@rehearsal.invalid", "client_id": "1", "token_uri": f"{url or self.url}/token",
        }), encoding="utf-8")  # fmt: skip
        return str(path)


if __name__ == "__main__":
    port, folder, url = int(sys.argv[1]), sys.argv[2], sys.argv[3]
    stub = Stub().start("0.0.0.0", port)
    stub.credentials(folder, url)
    print("ready", flush=True)
    threading.Event().wait()
