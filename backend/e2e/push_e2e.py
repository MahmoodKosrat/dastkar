"""Stage 13.1 end to end, in the rehearsal (`deploy/rehearse.sh push`): a phone registers over HTTPS, the database queues
a push for each new notice, and the worker, signed in as `dastkar_push`, sends it to a stand-in for Firebase
(`push/stub.py`). Usage, inside the `cli` container: push_e2e.py <file containing a password>. The notices are inserted
directly, as the server's role: what writes them is tested elsewhere. The last part is a real conversation over HTTPS
with a shop (its rows made as the server's role), so the worker judges message notices with only its own grants.
Refuses anything but a dastkar_demo_* database."""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.db import connection  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

from django.utils import timezone  # noqa: E402

from accounts.models import User  # noqa: E402
from artisans.models import Application, ApprovedSpecialty, BusinessProfile, Notification  # noqa: E402
from catalog.models import Subcategory  # noqa: E402
from push.models import Delivery, Device  # noqa: E402
from push.text import BODY, TITLE  # noqa: E402

BASE, STUB = os.environ["E2E_BASE"], os.environ["FCM_STUB"]
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-7:]
PHONE, SECRET = f"rehearsal-phone-{STAMP}", "rehearsal-secret-" + "x" * 30
results = []


def call(method, path, body=None, token=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data, headers, method=method), timeout=30) as r:
            text = r.read()
            return r.status, json.loads(text) if text else {}
    except urllib.error.HTTPError as error:
        text = error.read()
        return error.code, json.loads(text) if text else {}


def check(name, got, want=True):
    results.append(got == want)
    print(f"{'PASS' if got == want else 'FAIL'}  {name}" + ("" if got == want else f": got {got!r}, expected {want!r}"))


def received(fid=PHONE):
    with urllib.request.urlopen(STUB, timeout=10) as response:
        return [m for m in json.load(response) if m["fid"] == fid]


def arrives(count, fid=PHONE, seconds=30):
    deadline = time.monotonic() + seconds
    while len(received(fid)) < count and time.monotonic() < deadline:
        time.sleep(1)
    return received(fid)


def account(n):
    email = f"push{n}-{STAMP}@example.test"
    status, _ = call("POST", "auth/register/", {"email": email, "full_name": "Push Test", "phone_number": f"+964751{n}{STAMP[-6:]}", "password": PW})
    assert status == 201, f"registration answered {status}"
    status, body = call("POST", "auth/login/", {"email": email, "password": PW})
    assert status == 200, f"sign-in answered {status}"
    return email, body["user"]["id"], body["access"], body["refresh"]


def register(access, fid=PHONE):
    return call("POST", "push/devices/", {"installation_id": fid, "secret": SECRET, "platform": "android"}, access)


email, me, access, refresh = account(1)
status, registration = register(access)
check("a phone registers over HTTPS", status, 200)

first = Notification.objects.create(user_id=me, kind="order_confirmed", message="DK-E2E-SECRET")
sent = arrives(1)
check("the new notice reaches the stand-in through the worker", len(sent), 1)
message = sent[0]
check("one generic sentence", (message["notification"]["title"], message["notification"]["body"] in BODY.values()), (TITLE, True))
check("it carries nothing about the order", "DK-E2E-SECRET" in json.dumps(message), False)
check("only a reference in its data", sorted(message["data"]), ["ref"])
ref = message["data"]["ref"]
status, item = call("GET", f"push/open/{ref}/", token=access)
check("the reference opens the notice for its account", (status, item.get("id")), (200, first.pk))
_, _, other_access, _ = account(2)
check("and nothing for another account", call("GET", f"push/open/{ref}/", token=other_access)[0], 404)

User.objects.filter(pk=me).update(is_artisan=True)
Notification.objects.create(user_id=me, kind="shop_order_placed", message="DK-E2E")
check("a shop notice reaches an Artisan", len(arrives(2)), 2)
User.objects.filter(pk=me).update(is_driver=True)
Notification.objects.create(user_id=me, kind="delivery_offered", message="DK-E2E")
check("a delivery notice reaches a Driver", len(arrives(3)), 3)
time.sleep(1)
check("each is recorded as sent", sorted(Delivery.objects.filter(device__user_id=me).values_list("status", flat=True)), ["sent"] * 3)

status, rotated = call("POST", "auth/refresh/", {"refresh": refresh})
check("the registration lasts as long as the refreshed session",
      (status, Device.objects.get(user_id=me).expires_at.timestamp() > time.time() + 6 * 86400), (200, True))
check("signing out succeeds", call("POST", "auth/logout/", {"refresh": rotated["refresh"]})[0], 204)
check("and forgets the phone", Device.objects.filter(user_id=me).count(), 0)
Notification.objects.create(user_id=me, kind="order_delivered", message="DK-E2E")
time.sleep(8)
check("nothing is sent after signing out", len(received()), 3)

status, body = call("POST", "auth/login/", {"email": email, "password": PW})
status, registration = register(body["access"])
check("the phone registers again after a new sign-in", status, 200)
check("a release without signing in removes it",
      (call("POST", "push/release/", {"registration": registration["registration"], "secret": SECRET})[0], Device.objects.filter(user_id=me).count()),
      (204, 0))

# Chat: one push per unread conversation, each way.
_, buyer_id, buyer, _ = account(3)
_, maker_id, maker, _ = account(4)
owner, admin = User.objects.get(pk=maker_id), User.objects.filter(is_superuser=True).first()
User.objects.filter(pk=maker_id).update(is_artisan=True)
sub = Subcategory.objects.filter(is_active=True, archived_at=None, category__is_active=True, category__archived_at=None).first()
slug = f"push-shop-{STAMP}"
application = Application.objects.create(user=owner, status="approved", business_name="Push Shop", slug=slug)
shop = BusinessProfile.objects.create(
    user=owner, application=application, slug=slug, business_name="Push Shop", description="d", operates_from="home",
    city="Erbil", district="D", public_phone="07501234568", public_phone_consent_version="v",
    public_phone_consent_at=timezone.now(), approved_at=timezone.now(),
)  # fmt: skip
ApprovedSpecialty.objects.create(profile=shop, subcategory=sub, approved_by=admin, source="application")
BUYER, MAKER = f"rehearsal-phone-buyer-{STAMP}", f"rehearsal-phone-maker-{STAMP}"
check("each side registers a phone", (register(buyer, BUYER)[0], register(maker, MAKER)[0]), (200, 200))

C = "messages/conversations/"
numbers = iter(range(1, 100))


def say(token, path, body):
    status, answer = call("POST", path, body, token, key=f"push-{STAMP}-{next(numbers):08d}")
    assert status == 201, f"{path} answered {status}: {answer}"
    return answer


def quiet(fid, count):
    time.sleep(8)  # longer than the worker takes to send
    return len(received(fid)), count


ref = say(buyer, C, {"kind": "shop", "shop": slug, "body": "Hello"})["conversation"]["ref"]
check("a first message reaches the shop's phone", len(arrives(1, MAKER)), 1)
say(buyer, f"{C}{ref}/messages/", {"body": "Again"})
check("a second one, still unread, sends nothing more", *quiet(MAKER, 1))
check("the shop reads them", call("POST", f"{C}{ref}/read/", {"through": 2}, maker)[0], 200)
say(buyer, f"{C}{ref}/messages/", {"body": "Once more"})
check("after that the next message is announced", len(arrives(2, MAKER)), 2)
say(maker, f"{C}{ref}/messages/", {"body": "Yes"})
check("a reply reaches the Customer's phone", len(arrives(1, BUYER)), 1)
say(maker, f"{C}{ref}/messages/", {"body": "We do"})
check("a second reply, still unread, sends nothing more", *quiet(BUYER, 1))
check("the Customer reads them", call("POST", f"{C}{ref}/read/", {"through": 5}, buyer)[0], 200)
say(maker, f"{C}{ref}/messages/", {"body": "Anything else?"})
check("after that the next reply is announced", len(arrives(2, BUYER)), 2)
chat = json.dumps(received(BUYER) + received(MAKER))
check("no chat text or shop name is in a push", any(t in chat for t in ("Hello", "Once more", "Anything else", "Push Shop")), False)

# A password change keeps the phone it was made on and forgets the account's other one, with the server's own rights.
changer_email, changer, here, _ = account(5)
there = call("POST", "auth/login/", {"email": changer_email, "password": PW})[1]["access"]
HERE, THERE = f"rehearsal-phone-here-{STAMP}", f"rehearsal-phone-there-{STAMP}"
check("two phones of one account register", (register(here, HERE)[0], register(there, THERE)[0]), (200, 200))
status, _ = call("POST", "auth/password/", {"current_password": PW, "new_password": PW + "-changed"}, here)
check("the password changes over HTTPS", status, 200)
check("only that phone stays registered", list(Device.objects.filter(user_id=changer).values_list("installation_id", flat=True)), [HERE])
Notification.objects.create(user_id=changer, kind="order_confirmed", message="DK-E2E")
check("a notice reaches the phone that changed it", len(arrives(1, HERE)), 1)
check("and not the one that was signed out", *quiet(THERE, 0))
check("whose old token registers nothing", register(there, THERE)[0], 401)

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
