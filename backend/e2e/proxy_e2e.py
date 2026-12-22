"""The rehearsal's front door, from inside its network: HTTPS, forged forwarding headers, request sizes (declared and
chunked), the two media folders, and how many requests each client address gets. Usage (deploy/rehearse.sh test runs it
in several containers, each with its own address, and SSL_CERT_FILE naming the rehearsal's own certificate authority):
  proxy_e2e.py main|sizes|fresh|parallel"""

import http.client
import json
import os
import random
import socket
import ssl
import sys
import threading
import time
from pathlib import Path

CADDY, HTTPS_PORT, HTTP_PORT = "caddy", int(os.environ.get("HTTPS_PORT", "8443")), int(os.environ.get("HTTP_PORT", "8080"))
MEDIA, PRIVATE = Path("/srv/dastkar/media"), Path("/srv/dastkar/private")
results = []


def check(name, got, expected=True):
    results.append(got == expected)
    print(f"{'PASS' if got == expected else 'FAIL'}  {name}: {got!r}" + ("" if got == expected else f" (expected {expected!r})"))


def send(conn, method, path, body, headers, chunked):
    """Sends and reads the answer, also when the server answers before the body is all sent (as it should for 413)."""
    try:
        if chunked:
            conn.request(method, path, body=body, headers=headers, encode_chunked=True)
        else:
            conn.request(method, path, body=body, headers=headers)
    except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
        pass
    response = conn.getresponse()
    return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()


def call(method, path, body=None, headers=None, chunked=False, host=None, direct=False, timeout=30):
    headers = dict(headers or {})
    if host:
        headers["Host"] = host
    if direct:
        conn = http.client.HTTPConnection("web", 8000, timeout=timeout)
        headers.setdefault("Host", "localhost")
        headers.setdefault("X-Forwarded-Proto", "https")  # what the proxy adds; the application believes it, so only the proxy may reach it
    else:
        conn = http.client.HTTPSConnection(CADDY, HTTPS_PORT, timeout=timeout)
    try:
        return send(conn, method, path, body, headers, chunked)
    finally:
        conn.close()


def error_code(body):
    try:
        return json.loads(body)["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None


def pieces(total, size=65536):
    sent = 0
    while sent < total:
        n = min(size, total - sent)
        sent += n
        yield b"x" * n


def main():
    print("-- HTTPS")
    plain = http.client.HTTPConnection(CADDY, HTTP_PORT, timeout=10)
    plain.request("GET", "/api/health/?q=1")
    r = plain.getresponse()
    r.read()
    check("plain HTTP is redirected", (r.status, r.getheader("Location")), (308, f"https://{CADDY}:{HTTPS_PORT}/api/health/?q=1"))
    status, headers, body = call("GET", "/api/health/")
    check("health over HTTPS", (status, json.loads(body)["status"]), (200, "ok"))
    check("HSTS is sent", headers.get("strict-transport-security", "").startswith("max-age="), True)
    check("content-type sniffing is off", headers.get("x-content-type-options"), "nosniff")
    check("the server software is not named", ("server" in headers, "x-powered-by" in headers, "via" in headers), (False, False, False))
    context = ssl.create_default_context()
    for name in ("caddy", "localhost"):
        with socket.create_connection((CADDY, HTTPS_PORT), timeout=10) as sock, context.wrap_socket(sock, server_hostname=name) as tls:
            names = {v for k, v in tls.getpeercert()["subjectAltName"] if k == "DNS"}
            check(f"the certificate for {name} names only {name}", names, {name})
            check(f"TLS 1.2 or newer ({tls.version()})", tls.version() in ("TLSv1.2", "TLSv1.3"), True)
    try:
        with socket.create_connection((CADDY, HTTPS_PORT), timeout=10) as sock:
            context.wrap_socket(sock, server_hostname="other.example")
        check("a certificate for another name is refused", "accepted", "refused")
    except ssl.SSLError:
        check("a certificate for another name is refused", "refused", "refused")
    status, _, body = call("GET", "/api/health/", host="evil.example")
    check(f"an unknown host name does not reach the API (status {status})", status in (400, 404, 421) and b'"ok"' not in body, True)
    status, _, body = call("GET", "/admin/")
    check("a path outside /api and /media is a JSON 404 from the proxy", (status, error_code(body)), (404, "not_found"))
    status, _, body = call("GET", "/api/nothing/here/")
    check("an unknown API path is the application's JSON 404", (status, error_code(body)), (404, "not_found"))

    print("-- media: public and private")
    (MEDIA / "rehearsal").mkdir(exist_ok=True)
    (PRIVATE / "rehearsal").mkdir(exist_ok=True)
    (MEDIA / "rehearsal" / "public.txt").write_text("PUBLIC-MARKER")
    (PRIVATE / "rehearsal" / "secret.txt").write_text("PRIVATE-MARKER")
    link = MEDIA / "rehearsal" / "link.txt"
    link.unlink(missing_ok=True)
    link.symlink_to(PRIVATE / "rehearsal" / "secret.txt")
    status, headers, body = call("GET", "/media/rehearsal/public.txt")
    check("a public file is served", (status, body), (200, b"PUBLIC-MARKER"))
    check("with a locked-down policy and no sniffing", (headers.get("content-security-policy"), headers.get("x-content-type-options")), ("default-src 'none'", "nosniff"))
    for url in ["/media/rehearsal/link.txt", "/media/../private/rehearsal/secret.txt", "/media/%2e%2e/private/rehearsal/secret.txt",
                "/media/rehearsal/..%2f..%2fprivate/rehearsal/secret.txt", "/media/rehearsal/../../private/rehearsal/secret.txt",
                "/private/rehearsal/secret.txt", "/private_media/rehearsal/secret.txt", "/media/%252e%252e/private/rehearsal/secret.txt",
                "/media/rehearsal/%00/secret.txt", "/api/private/rehearsal/secret.txt", "/srv/dastkar/private/rehearsal/secret.txt"]:
        status, _, body = call("GET", url)
        check(f"private file not reachable: {url}", (b"PRIVATE-MARKER" in body, status in (200, 301, 302, 308)), (False, False))
    for url in ["/media/", "/media/rehearsal/"]:
        check(f"no directory listing: {url}", call("GET", url)[0], 404)
    link.unlink()
    (MEDIA / "rehearsal" / "public.txt").unlink()
    (PRIVATE / "rehearsal" / "secret.txt").unlink()
    (MEDIA / "rehearsal").rmdir()
    (PRIVATE / "rehearsal").rmdir()

    print("-- forged forwarding headers and the per-address limit (this container's address only)")
    statuses = []
    for n in range(12):
        forged = {"X-Forwarded-For": f"203.0.113.{random.randint(1, 250)}", "X-Forwarded-Proto": "http", "X-Real-IP": "198.51.100.9",
                  "Forwarded": "for=192.0.2.60", "Content-Type": "application/json"}
        status, headers, body = call("POST", "/api/auth/register/", b"{}", forged)
        statuses.append(status)
    check("registration: 10 answered, the rest refused, whatever X-Forwarded-For says", (statuses[:10], set(statuses[10:])), ([400] * 10, {429}))
    check("a refusal says when to come back", "retry-after" in headers and error_code(body) is not None, True)


def sizes():
    print("-- request sizes (declared, chunked, with and without the proxy)")
    path, JSON = "/api/auth/refresh/", {"Content-Type": "application/json"}
    blob = lambda n: json.dumps({"refresh": "x" * n}).encode()  # noqa: E731
    status, _, body = call("POST", path, blob(100_000), JSON)
    check("100 KB JSON reaches the application", status in (400, 401) and status != 413, True)
    status, headers, body = call("POST", path, blob(140_000), JSON)
    check("140 KB JSON: the application's own 413", (status, error_code(body), headers.get("content-type", "").startswith("application/json")), (413, "request_too_large", True))
    status, _, body = call("POST", path, blob(300_000), JSON)
    check("300 KB JSON: the proxy's 413, in the same JSON shape", (status, error_code(body)), (413, "request_too_large"))
    status, _, body = call("POST", path, pieces(300_000), JSON, chunked=True)
    check("300 KB JSON sent chunked, with no length: 411, never read", (status, error_code(body)), (411, "length_required"))
    status, _, body = call("POST", path, iter([b'{"refresh": "x"}']), JSON, chunked=True)
    check("even a small chunked body is refused, not read as empty", (status, error_code(body)), (411, "length_required"))
    multipart = {"Content-Type": "multipart/form-data; boundary=x"}
    status, _, body = call("POST", path, b"x" * 12_000_000, multipart)
    check("12 MB multipart: 413", (status, error_code(body)), (413, "request_too_large"))
    status, _, body = call("POST", path, pieces(12_000_000), multipart, chunked=True)
    check("12 MB multipart sent chunked: 411", (status, error_code(body)), (411, "length_required"))
    status, _, body = call("POST", path, b"x" * 2_000_000, JSON)
    check("2 MB declared as JSON: 413", status, 413)
    # Without the proxy (as if it were misconfigured): the application alone never reads a body it was not told the size of.
    started = time.time()
    status, _, body = call("POST", path, pieces(20_000_000), JSON, chunked=True, direct=True)
    check(f"directly: 20 MB chunked is not read ({status}, within seconds)", (status, time.time() - started < 10), (411, True))
    status, _, body = call("POST", path, blob(140_000), JSON, direct=True)
    check("directly: 140 KB declared is refused before it is read", (status, error_code(body)), (413, "request_too_large"))


def fresh():
    status, _, _ = call("POST", "/api/auth/register/", b"{}", {"Content-Type": "application/json"})
    check("another address starts with its own allowance (first registration is answered, not refused)", status, 400)


def parallel():
    print("-- 40 simultaneous sign-in attempts from one address (limit 10 a minute, three server processes)")
    statuses, lock = [], threading.Lock()

    def attempt(n):
        body = json.dumps({"email": f"nobody{n}@example.test", "password": "wrong-password-1"}).encode()
        status, _, _ = call("POST", "/api/auth/login/", body, {"Content-Type": "application/json", "X-Forwarded-For": f"203.0.113.{n}"})
        with lock:
            statuses.append(status)

    threads = [threading.Thread(target=attempt, args=(n,)) for n in range(40)]
    started = time.time()
    [t.start() for t in threads]
    [t.join() for t in threads]
    answered, refused = statuses.count(401), statuses.count(429)
    check(f"exactly 10 answered, 30 refused (in {time.time() - started:.1f} s)", (answered, refused), (10, 30))


{"main": main, "sizes": sizes, "fresh": fresh, "parallel": parallel}[sys.argv[1]]()
print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
