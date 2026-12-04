"""Hostile requests against the disposable server. Usage: security_e2e.py <passfile>"""

import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = "http://127.0.0.1:8000/api/"
PASSWORD = Path(sys.argv[1]).read_text()
stamp = str(int(time.time()))[-8:]
results = []


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data, headers, method=method)
    try:
        with urllib.request.urlopen(request) as r:
            status, text = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, text = e.code, e.read()
    return status, json.loads(text) if text else {}


def check(name, got, expected):
    results.append(got == expected)
    print(f"{'PASS' if got == expected else 'FAIL'}  {name}: {got} (expected {expected})")


def person(tag, n, **extra):
    return {"email": f"{tag}{stamp}@example.test", "full_name": tag,
            "phone_number": f"+9647{n}{stamp}0", "password": PASSWORD} | extra


# Registration cannot grant privileges.
for field, value in [("is_staff", True), ("is_superuser", True), ("is_artisan", True),
                     ("is_driver", True), ("roles", ["admin"]), ("permissions", ["manage_users"])]:
    check(f"register with {field}", call("POST", "auth/register/", person("x", 1, **{field: value}))[0], 400)

status, customer = call("POST", "auth/register/", person("cust", 2))
check("customer registers", status, 201)
c_token, c_id = customer["access"], customer["user"]["id"]
status, root = call("POST", "auth/login/", {"email": "root@example.test", "password": PASSWORD})
check("super admin signs in", status, 200)
r_token, r_id = root["access"], root["user"]["id"]


def new_admin(tag, n, permissions):
    status, a = call("POST", "admin/admins/", person(tag, n, permissions=permissions), r_token)
    check(f"super admin creates {tag}", status, 201)
    status, login = call("POST", "auth/login/", {"email": a["email"], "password": PASSWORD})
    return a["id"], login["access"]


a_id, a_token = new_admin("limited", 3, ["manage_users", "manage_artisans"])
other_id, _ = new_admin("other", 4, [])

# Guests and customers.
endpoints = [("GET", "admin/users/"), ("POST", "admin/users/"), ("GET", f"admin/users/{c_id}/"),
             ("PATCH", f"admin/users/{c_id}/"), ("DELETE", f"admin/users/{c_id}/"),
             ("GET", "admin/admins/"), ("POST", "admin/admins/"), ("PUT", f"admin/admins/{c_id}/"),
             ("DELETE", f"admin/admins/{a_id}/"), ("GET", "admin/audit-logs/")]
for method, path in endpoints:
    body = {} if method in ("POST", "PATCH", "PUT") else None
    check(f"guest {method} {path}", call(method, path, body)[0], 401)
    check(f"customer {method} {path}", call(method, path, body, c_token)[0], 403)
for method, path in [("GET", "auth/me/"), ("PATCH", "auth/me/")]:
    check(f"guest {method} {path}", call(method, path, {} if method == "PATCH" else None)[0], 401)
check("guest health", call("GET", "health/")[0], 200)
check("customer promotes self on /me", call("PATCH", "auth/me/", {"preferred_language": "en", "is_staff": True}, c_token)[0], 400)
check("forged token", call("GET", "auth/me/", token=c_token[:-4] + "AAAA")[0], 401)

# Limited admin.
for label, path in [("self", a_id), ("another admin", other_id), ("super admin", r_id)]:
    check(f"admin edits {label}", call("PATCH", f"admin/users/{path}/", {"full_name": "Hacked"}, a_token)[0], 403)
    check(f"admin deletes {label}", call("DELETE", f"admin/users/{path}/", None, a_token)[0], 403)
check("admin views super admin", call("GET", f"admin/users/{r_id}/", None, a_token)[0], 404)
check("admin grants driver without permission", call("PATCH", f"admin/users/{c_id}/", {"is_driver": True}, a_token)[0], 403)
check("admin grants artisan with permission", call("PATCH", f"admin/users/{c_id}/", {"is_artisan": True}, a_token)[0], 200)
for field in ["is_staff", "is_superuser", "permissions", "password"]:
    check(f"admin sets {field}", call("PATCH", f"admin/users/{c_id}/", {field: True}, a_token)[0], 400)
check("admin creates admin", call("POST", "admin/admins/", person("evil", 5, permissions=[]), a_token)[0], 403)
check("admin creates staff via users", call("POST", "admin/users/", person("evil", 5, is_staff=True), a_token)[0], 400)
check("admin raises own permissions", call("PUT", f"admin/admins/{a_id}/", {"permissions": ["manage_drivers"]}, a_token)[0], 403)
check("admin reads audit log", call("GET", "admin/audit-logs/", None, a_token)[0], 403)

# The Super Admin account itself.
for method, path, body in [("PATCH", f"admin/users/{r_id}/", {"status": "suspended"}),
                           ("DELETE", f"admin/users/{r_id}/", None),
                           ("PUT", f"admin/admins/{r_id}/", {"permissions": []}),
                           ("DELETE", f"admin/admins/{r_id}/", None)]:
    check(f"super admin {method} on itself", call(method, path, body, r_token)[0], 403)

# Revoking and suspending apply at once.
call("DELETE", f"admin/admins/{a_id}/", None, r_token)
check("revoked admin's live token", call("GET", "admin/users/", None, a_token)[0], 403)
call("PATCH", f"admin/users/{c_id}/", {"status": "suspended"}, r_token)
check("suspended user's live token", call("GET", "auth/me/", token=c_token)[0], 401)
check("suspended user's refresh", call("POST", "auth/refresh/", {"refresh": customer["refresh"]})[0], 401)

# One refresh token, eight simultaneous redemptions, real server.
with ThreadPoolExecutor(8) as pool:
    codes = sorted(pool.map(lambda _: call("POST", "auth/refresh/", {"refresh": root["refresh"]})[0], range(8)))
check("simultaneous refresh", codes, [200] + [401] * 7)

# Rate limit.
codes = [call("POST", "auth/login/", {"email": f"nobody{i}@example.test", "password": "x"})[0] for i in range(12)]
check("login is rate limited", 429 in codes, True)

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
