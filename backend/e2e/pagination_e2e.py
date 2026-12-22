"""Stage 10.7: pagination while other HTTP clients write, against a disposable server and database. Usage (from
backend/, with the same environment as `scripts/demo-env.sh server`): pagination_e2e.py <file with the Super Admin password>

Independent clients on their own threads page back through a history, poll forward, page an inbox and the
notification centre while messages arrive. History pages are keyed on the sequence and must neither repeat nor
skip. Inbox and notification pages are keyed on activity and are not a snapshot: a row that moves up may be
missed until a reload from the top, never shown twice, and the reload must hold every row once. Cursors and
references of one account must reach nothing of another's. Refuses anything but dastkar_demo_*."""

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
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
from accounts.tokens import AccessToken  # noqa: E402

from accounts.models import User  # noqa: E402
from artisans.models import Application, ApprovedSpecialty, BusinessProfile  # noqa: E402
from catalog.models import Subcategory  # noqa: E402
from messaging import services  # noqa: E402

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()
STAMP = str(int(time.time()))[-7:]
passed = failed = 0
statuses = Counter()


def call(method, path, body=None, token=None, key=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if key:
        headers["Idempotency-Key"] = key
    request = urllib.request.Request(BASE + path, None if body is None else json.dumps(body).encode(), headers, method=method)
    try:
        with urllib.request.urlopen(request) as r:
            text, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        text, status = e.read(), e.code
    statuses[status] += 1
    return status, json.loads(text) if text else {}


def check(name, got, want):
    global passed, failed
    good = got == want
    passed, failed = passed + good, failed + (not good)
    print(("PASS  " if good else "FAIL  ") + name + ("" if good else f": got {got!r}, wanted {want!r}"))


def k():
    return uuid.uuid4().hex


if call("POST", "auth/login/", {"email": "root@example.test", "password": PW})[0] != 200:
    sys.exit("REFUSED: the server on 8001 is not the disposable one")

# --- Fixtures, made in the database: registration and creation limits would otherwise be the thing measured --------
boss = User.objects.get(email="root@example.test")
sub = Subcategory.objects.filter(is_active=True, category__is_active=True).order_by("pk").first()


def person(tag, n, **flags):
    return User.objects.create_user(email=f"p{tag}{n}{STAMP}@example.test", password=PW, full_name=f"{tag} {n}",
                                    phone_number=f"+9647{tag_digit[tag]}{n:02d}{STAMP}", **flags)  # fmt: skip


tag_digit = {"owner": 1, "buyer": 2}


def shop(n):
    owner = person("owner", n, is_artisan=True)
    app = Application.objects.create(user=owner, status="approved", business_name=f"Page shop {n}{STAMP}", slug=f"page-{n}-{STAMP}")
    profile = BusinessProfile.objects.create(
        user=owner, application=app, slug=app.slug, business_name=app.business_name, description="d", operates_from="home", city="E",
        district="D", public_phone="07501234567", public_phone_consent_version="v", public_phone_consent_at=timezone.now(), approved_at=timezone.now(),
    )  # fmt: skip
    ApprovedSpecialty.objects.create(profile=profile, subcategory=sub, approved_by=boss, source="application")
    return owner, profile


owner, profile = shop(1)
other_owner, other_profile = shop(2)
buyers = [person("buyer", n) for n in range(26)]


def start(who, slug, body="Hello"):
    return services.start(who, {"kind": "shop", "shop": slug, "body": body}, k()).conversation.ref


refs = {b.pk: start(b, profile.slug) for b in buyers}
main, me = refs[buyers[0].pk], buyers[0]
for n in range(150):  # a long history, built through the services (HTTP allows 30 sends a minute per account)
    services.send(me if n % 2 else owner, main, {"body": f"seed {n}"}, k())
start(buyers[1], other_profile.slug)
tokens = {u.pk: str(AccessToken.for_user(u)) for u in [owner, other_owner, *buyers]}
mine, theirs = tokens[me.pk], tokens[owner.pk]
C, N = "messages/conversations/", "notifications/"


def writer(token, ref, count, label, done):
    for n in range(count):
        status, answer = call("POST", f"{C}{ref}/messages/", {"body": f"{label} {n}"}, token, k())
        if status == 201:
            done.append(answer["message"]["seq"])
        time.sleep(0.02)


def run(*jobs):
    errors = []

    def guarded(job):
        try:
            job()
        except Exception as error:  # noqa: BLE001 - reported as a failed check
            errors.append(repr(error))
        finally:
            connection.close()

    threads = [threading.Thread(target=guarded, args=(j,)) for j in jobs]
    [t.start() for t in threads]
    [t.join(180) for t in threads]
    return errors, [t for t in threads if t.is_alive()]


# --- 1. Older pages and forward polling while both sides write ------------------------------------------------------
_, newest = call("GET", f"{C}{main}/messages/?limit=10", None, mine)
top, first_page = newest["after"], [m["seq"] for m in newest["results"]]
older_seen, polled = list(first_page), []
sent_mine, sent_theirs = [], []
writing = threading.Event()


def page_back():
    before = newest["before"]
    while before is not None:
        status, page = call("GET", f"{C}{main}/messages/?limit=10&before={before}", None, mine)
        assert status == 200, (status, page)
        older_seen[:0] = [m["seq"] for m in page["results"]]
        before = page["before"]
        time.sleep(0.05)


def poll_forward():
    after = top
    while True:
        finished = writing.is_set()
        status, page = call("GET", f"{C}{main}/messages/?after={after}&limit=7", None, theirs)
        assert status == 200, (status, page)
        polled.extend(m["seq"] for m in page["results"])
        after = page["after"] if page["after"] is not None else after
        if finished and not page["has_newer"]:
            return
        time.sleep(0.15)


def write_both():
    run(lambda: writer(mine, main, 28, "customer", sent_mine), lambda: writer(theirs, main, 28, "shop", sent_theirs))
    writing.set()


errors, stuck = run(write_both, page_back, poll_forward)
check("no client failed or hung", (errors, len(stuck)), ([], 0))
_, state = call("GET", f"{C}{main}/messages/?limit=1", None, mine)
last = state["state"]["last_seq"]
check("concurrent sends took distinct sequences", sorted(sent_mine + sent_theirs), list(range(top + 1, last + 1)))
check("older pages hold every earlier message once, in order", older_seen, list(range(1, top + 1)))
check("forward polling holds every later message once, in order", polled, list(range(top + 1, last + 1)))


# --- 2. The inbox and the notification centre while rows move -------------------------------------------------------
def collect(path, token, key, limit, pause):
    seen, cursor = [], None
    while True:
        status, page = call("GET", f"{path}&limit={limit}" + (f"&cursor={cursor}" if cursor else ""), None, token)
        assert status == 200, (status, page)
        seen.extend(row[key] for row in page["results"])
        cursor = page["next"]
        if not cursor:
            return seen
        time.sleep(pause)


expected = set(refs.values())
inbox_seen, notice_seen = [], []


def bump():
    for b in buyers[1:26:2]:  # the oldest conversations, at the far end of the list, move to its front
        status, _ = call("POST", f"{C}{refs[b.pk]}/messages/", {"body": "bump"}, tokens[b.pk], k())
        assert status == 201, status
        time.sleep(0.05)


errors, stuck = run(
    bump,
    lambda: inbox_seen.extend(collect(f"{C}?audience=shop", theirs, "ref", 3, 0.08)),
    lambda: notice_seen.extend(collect(f"{N}?audience=shop", theirs, "id", 3, 0.08)),
)
check("no client failed or hung while rows moved", (errors, len(stuck)), ([], 0))
check("an inbox paged while rows move repeats nothing and invents nothing", (len(inbox_seen) - len(set(inbox_seen)), set(inbox_seen) - expected), (0, set()))
check("notification pages repeat nothing", len(notice_seen) - len(set(notice_seen)), 0)
missed = len(expected - set(inbox_seen))
_, moved_front = call("GET", f"{C}?audience=shop&limit=3", None, theirs)
full_inbox = collect(f"{C}?audience=shop", theirs, "ref", 10, 0)
full_notices = collect(f"{N}?audience=shop", theirs, "id", 10, 0)
check("a reload from the top holds every conversation once", (len(full_inbox), set(full_inbox)), (len(expected), expected))
check("its first page is the newest activity", [r["ref"] for r in moved_front["results"]], full_inbox[:3])
check("a reload holds every notice once", (len(full_notices), len(set(full_notices))), (len(expected), len(expected)))
check("every row missed while paging is in the reload", expected - set(inbox_seen) - set(full_inbox), set())
print(f"      (rows that moved past the reader during inbox paging: {missed}; accepted deep-page staleness)")

# --- 3. A cursor or reference of one account reaches nothing of another's --------------------------------------------
_, page = call("GET", f"{C}?audience=shop&limit=2", None, theirs)
_, notices = call("GET", f"{N}?audience=shop&limit=2", None, theirs)
for label, who in (("another shop", tokens[other_owner.pk]), ("a Customer", tokens[buyers[3].pk])):
    own = {r["ref"] for audience in ("customer", "shop") for r in call("GET", f"{C}?audience={audience}&limit=50", None, who)[1].get("results", [])}
    for audience in ("customer", "shop"):
        status, got = call("GET", f"{C}?audience={audience}&cursor={page['next']}", None, who)
        leaked = {r["ref"] for r in got.get("results", [])} - own
        check(f"{label} with the shop's inbox cursor ({audience}) sees only their own", (status in (200, 403), leaked), (True, set()))
    own_ids = {r["id"] for audience in ("customer", "shop") for r in call("GET", f"{N}?audience={audience}&limit=50", None, who)[1]["results"]}
    status, got = call("GET", f"{N}?audience=shop&cursor={notices['next']}", None, who)
    check(f"{label} with the shop's notice cursor sees only their own", (status, {r["id"] for r in got["results"]} - own_ids), (200, set()))
stranger = tokens[other_owner.pk]
check("another account cannot page the history", [call("GET", f"{C}{main}/messages/?before=20", None, stranger)[0], call("GET", f"{C}{main}/messages/?after=0", None, stranger)[0]], [404, 404])
check("a tampered cursor is refused", [call("GET", f"{C}?audience=shop&cursor={page['next'][:-3]}x!", None, theirs)[0], call("GET", f"{N}?audience=shop&cursor=AAAA", None, theirs)[0]], [400, 400])

# --- 4. Access lost between pages, then restored -----------------------------------------------------------------
User.objects.filter(pk=owner.pk).update(is_artisan=False)
status, _ = call("GET", f"{C}?audience=shop&cursor={page['next']}", None, theirs)
check("the next inbox page after role loss is refused", status, 403)
_, hidden = call("GET", f"{N}?audience=shop&cursor={notices['next']}", None, theirs)
check("the next notice page after role loss holds no message notice", [r for r in hidden["results"] if r["kind"] == "shop_message_new"], [])
check("an open history is gone too", call("GET", f"{C}{main}/messages/?before=20", None, theirs)[0], 404)
User.objects.filter(pk=owner.pk).update(is_artisan=True)
check("restored access restores the same rows", (collect(f"{C}?audience=shop", theirs, "ref", 10, 0), collect(f"{N}?audience=shop", theirs, "id", 10, 0)), (full_inbox, full_notices))

check("no server error or throttle answer", (sorted(s for s in statuses if s >= 500), statuses[429]), ([], 0))
print(f"\nHTTP answers: {dict(sorted(statuses.items()))}")
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
