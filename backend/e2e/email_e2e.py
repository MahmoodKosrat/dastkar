"""Email verification, activation, password reset and account recovery over HTTPS, with the mail worker as its own
database role sending to Mailpit (deploy/rehearse.sh mail). Run against a disposable database only, in three parts:
`main` with the worker running, `down` with it stopped, `up` with it started again. Every code, request id and password
used is added to /seen/seen.txt, so that the rehearsal can search the logs for them."""

import atexit
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.db import connection  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

from django.db.models import F  # noqa: E402
from django.utils import timezone  # noqa: E402

from accounts.models import AccountRecovery, EmailBudget, EmailRequest, User  # noqa: E402

BASE, MAIL = os.environ["E2E_BASE"], os.environ["MAILPIT"] + "/api/v1/"
ROOT_PW = Path(sys.argv[1]).read_text()
PHASE = sys.argv[2] if len(sys.argv) > 2 else "main"
SEEN, STATE = Path("/seen/seen.txt"), Path("/seen/recovery.json")
STAMP = str(int(time.time()))[-7:]
PW, NEW = "Correct-Horse-91", "Another-Horse-47"
results, seen = [], {PW, NEW, ROOT_PW}


def keep_seen():
    before = SEEN.read_text().splitlines() if SEEN.exists() else []
    SEEN.write_text("\n".join(sorted(seen | set(before))) + "\n")


# Written even if a step crashes, so that the rehearsal can still search the logs.
atexit.register(keep_seen)


def parsed(text):
    try:
        return json.loads(text) if text else {}
    except ValueError:  # Mailpit answers a delete with plain "ok"
        return {}


def request(url, method="GET", body=None, headers=None):
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers or {}, method=method), timeout=30) as r:
            return r.status, parsed(r.read())
    except urllib.error.HTTPError as error:
        return error.code, parsed(error.read())


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    return request(BASE + path, method, body, headers)


def check(name, got, want=True):
    results.append(got == want)
    print(f"{'PASS' if got == want else 'FAIL'}  {name}" + ("" if got == want else f": got {got!r}, expected {want!r}"))


def mails(to):
    found = request(MAIL + "messages?limit=200")[1].get("messages", [])
    return [m for m in reversed(found) if any(a["Address"] == to for a in m["To"])]


def arrives(to, count, seconds=40):
    """The newest message to `to` once there are `count` of them, or None."""
    for _ in range(seconds * 2):
        found = mails(to)
        if len(found) >= count:
            return request(MAIL + "message/" + found[-1]["ID"])[1]
        time.sleep(0.5)
    return None


def code_of(message):
    code = re.search(r"(?m)^(\d{8})\r?$", message["Text"]).group(1)
    seen.add(code)
    return code


def forgot(address):
    status, body = call("POST", "auth/password/forgot/", {"email": address})
    assert status == 200, (status, body)
    seen.add(body["request"])
    return body["request"]


def reset(request_id, code, password=NEW):
    return call("POST", "auth/password/reset/", {"request": request_id, "code": code, "new_password": password})[0]


def sign_in(address, password):
    return call("POST", "auth/login/", {"email": address, "password": password})


def manage(*args):
    done = subprocess.run([sys.executable, "manage.py", *args], capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout + done.stderr


def report():
    print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
    sys.exit(0 if all(results) else 1)


def recover(*args):
    return manage("recover_account", *args)


# The owner's recovery runs in two parts, around a mail worker that rehearse.sh stops and starts again.
if PHASE == "down":
    state = json.loads(STATE.read_text())
    mine = state["mine"]
    code, out = recover("start", mine, "--new-email", state["new"], "--evidence", "photo-id", "phone-call", "--confirm")
    check("with the worker stopped, a recovery starts and queues its warning", (code, "warning is queued" in out), (0, True))
    row = AccountRecovery.objects.get(user__email=mine, status="pending")
    code, out = recover("finish", str(row.pk), "--confirm")
    check("it cannot be finished: the warning has not left", (code, "not reached the mail server" in out), (1, True))
    check("and the list says so", "warning not sent yet" in recover("list")[1])
    check("nothing arrives meanwhile", arrives(mine, state["mails"] + 1, seconds=10), None)
    report()

if PHASE == "up":
    state = json.loads(STATE.read_text())
    mine, new_address = state["mine"], state["new"]
    check("once the worker is back, the old address is warned", arrives(mine, state["mails"] + 1) is not None)
    row = AccountRecovery.objects.get(user__email=mine, status="pending")
    for _ in range(20):  # the worker records the handover just after the message is accepted
        if "  ready " in recover("list")[1]:
            break
        time.sleep(0.5)
    check("the worker's own role records the handover, and the hold starts", "  ready " in recover("list")[1])
    code, out = recover("finish", str(row.pk), "--confirm")
    check("it cannot be finished at once", (code, "72 hours" in out), (1, True))
    # As if 72 hours had passed since the warning left.
    EmailRequest.objects.filter(recovery_id=row.pk).update(sent_at=F("sent_at") - timedelta(hours=72))
    code, out = recover("finish", str(row.pk), "--confirm")
    check("it finishes", code, 0)
    check("the old password is gone", sign_in(mine, NEW)[0], 401)
    check("the account is at the new address, waiting", User.objects.get(pk=row.user_id).email_claim, "recovered")
    message = arrives(new_address, 1)
    check("the new address is told how to get in", bool(message))
    activation = forgot(new_address)
    message = arrives(new_address, 2)
    check("the holder sets a password from the new address", reset(activation, code_of(message), PW), 200)
    check("and signs in there", sign_in(new_address, PW)[0], 200)
    report()

request(MAIL + "messages", "DELETE")
root = sign_in("root@example.test", ROOT_PW)[1]["access"]

# An account an Admin makes: no password until its holder proves the address.
invited = f"invited{STAMP}@example.test"
person = {"email": invited, "full_name": "Invited Person", "phone_number": f"+9647511{STAMP[-6:]}"}
check("an admin cannot send a password", call("POST", "admin/users/", person | {"password": PW}, root)[0], 400)
status, made = call("POST", "admin/users/", person, root)
check("an admin makes an account without one", status, 201)
invitation = arrives(invited, 1)
check("the invitation arrives, with no code in it", bool(invitation) and not re.search(r"\d{8}", invitation["Text"]))
check("it cannot be signed into", sign_in(invited, PW)[0], 401)
activation = forgot(invited)
message = arrives(invited, 2)
check("the activation code arrives", bool(message))
check("the holder sets the password", reset(activation, code_of(message)), 200)
status, body = sign_in(invited, NEW)
check("and signs in, verified", (status, body.get("user", {}).get("email_status")), (200, "verified"))

# Someone who signed up verifies, then forgets the password.
mine = f"mine{STAMP}@example.test"
status, body = call("POST", "auth/register/", {"email": mine, "full_name": "Mine", "phone_number": f"+9647522{STAMP[-6:]}", "password": PW})
access = body["access"]
check("a new account is unverified", body["user"]["email_status"], "unverified")
check("a code is asked for", call("POST", "auth/email/send-code/", {}, access)[0], 200)
message = arrives(mine, 1)
status, body = call("POST", "auth/email/verify/", {"code": code_of(message), "current_password": PW}, access)
check("it verifies the address", (status, body.get("email_status")), (200, "verified"))
other = sign_in(mine, PW)[1]
forgotten = forgot(mine)
message = arrives(mine, 2)
check("a password is reset with the emailed code", reset(forgotten, code_of(message)), 200)
check("every session ends", (call("GET", "auth/me/", token=access)[0], call("GET", "auth/me/", token=other["access"])[0]), (401, 401))
check("the code works once", reset(forgotten, code_of(message), PW), 400)
check("the new password signs in", sign_in(mine, NEW)[0], 200)
check("the holder is told", arrives(mine, 3) is not None)

# Unverified and unknown addresses: the same answer, and nothing sent.
silent = f"silent{STAMP}@example.test"
call("POST", "auth/register/", {"email": silent, "full_name": "Silent", "phone_number": f"+9647533{STAMP[-6:]}", "password": PW})
forgot(silent), forgot(f"nobody{STAMP}@example.test")
check("nothing is sent to an unverified or unknown address", arrives(silent, 1, seconds=10), None)

# Through the proxy, so the client's network is the real one: three requests an hour for one address from one network.
answers = [call("POST", "auth/password/forgot/", {"email": f"nobody{STAMP}@example.test"})[0] for _ in range(3)]
check("a fourth request for one address from one network is refused", answers, [200, 200, 429])

# A security notice whose budget is used up waits and is not lost, under the worker's own role.
EmailBudget.objects.update_or_create(day=timezone.now().date(), key="notices", defaults={"used": 50})
access = sign_in(invited, NEW)[1]["access"]
before = len(mails(invited))
moved = {"email": f"changed{STAMP}@example.test", "current_password": NEW}
check("an address is changed", call("PATCH", "auth/me/", moved, access)[0], 200)
check("with the day's notices used up, nothing is sent", arrives(invited, before + 1, seconds=10), None)
row = EmailRequest.objects.get(kind="email_changed", address=invited)
check("and the notice is kept until tomorrow", (row.state, row.due_at.date() > timezone.now().date()), ("queued", True))
EmailBudget.objects.filter(key="notices").delete()  # as if it were tomorrow
EmailRequest.objects.filter(pk=row.pk).update(due_at=timezone.now())
check("it is sent then", arrives(invited, before + 1) is not None)
check("each account's code mail is counted", EmailBudget.objects.filter(key__startswith="resets:").exists())

STATE.write_text(json.dumps({"mine": mine, "new": f"recovered{STAMP}@example.test", "mails": len(mails(mine))}))
report()
