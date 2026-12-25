"""Picture memory under load (remediation stage 1), for `deploy/rehearse.sh memory`. Runs inside a `cli` container of the
rehearsal and talks to the running stack through the proxy. Usage: memory_probe.py <password file> then one of
  formats             peak memory of one decode and re-encode, per format, each in a process of its own
  setup <format>      six Artisans with a shop and a product; three of them with a stored 4096 px application picture
  mix <rounds>        three 2048 px uploads (JPEG, transparent PNG, WebP) and one 4096 px publish at once, with browsing
  burst <workers> <rounds>   one 4096 px publish for every worker at once, then three transparent WebP uploads
Exit 1 when a request is not answered 2xx (a publish may be told to wait, 429, but every round publishes one) or a
health check takes over 2 seconds. Refuses anything but a dastkar_demo_* database."""

import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "dastkar.settings")
import django  # noqa: E402

django.setup()
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.db import connection  # noqa: E402
from PIL import Image  # noqa: E402

from artisans.models import PortfolioImage  # noqa: E402
from dastkar.images import clean_image  # noqa: E402

with connection.cursor() as cursor:
    cursor.execute("SELECT current_database()")
    assert cursor.fetchone()[0].startswith("dastkar_demo_"), "REFUSED: not a disposable database"

BASE = os.environ.get("E2E_BASE", "http://127.0.0.1:8001/api/")
PW = Path(sys.argv[1]).read_text()


# --- Pictures: each just under the 2 MiB upload cap, the hardest kinds found for the re-encoder --------------


def grain(side):
    base = Image.merge("RGB", [Image.effect_noise((64, 64), 120).resize((side, side), Image.BICUBIC) for _ in range(3)])
    return Image.blend(base, Image.merge("RGB", [Image.effect_noise((side, side), 60) for _ in range(3)]), 0.25)


def blocks(side, size, bands="RGBA"):
    small = side // size
    return Image.merge(bands, [Image.effect_noise((small, small), 90) for _ in bands]).resize((side, side), Image.NEAREST)


def smooth_alpha(side):
    picture = grain(side).convert("RGBA")
    picture.putalpha(Image.linear_gradient("L").resize((side, side)))
    return picture


KINDS = {  # name: (format, options, picture at a side)
    "jpeg": ("JPEG", {"quality": 55}, grain),
    "png-alpha": ("PNG", {"optimize": True}, lambda side: blocks(side, 8 if side > 2048 else 4)),
    "webp": ("WEBP", {"quality": 40}, grain),
    "webp-alpha": ("WEBP", {"quality": 40}, smooth_alpha),
}


def picture(kind, side):
    fmt, options, draw = KINDS[kind]
    out = io.BytesIO()
    draw(side).save(out, fmt, **options)
    assert out.tell() <= 2 * 1024 * 1024, f"{kind} {side}: {out.tell()} bytes is over the upload cap"
    return out.getvalue()


def stored(kind):
    """What an upload of a 4096 px picture left in storage before this stage."""
    return clean_image(SimpleUploadedFile("legacy", picture(kind, 4096)), max_side=4096).read()


def peak_kib():
    status = Path("/proc/self/status").read_text()
    return int(status.split("VmHWM:")[1].split()[0])


def formats():
    for side in (2048, 4096):
        for kind in KINDS:
            data = picture(kind, side) if side == 2048 else stored(kind)
            path = Path("/tmp") / "probe.bin"
            path.write_bytes(data)
            out = subprocess.run([sys.executable, __file__, sys.argv[1], "one", str(path)], capture_output=True, text=True, check=True)
            before, after = map(int, out.stdout.split())
            print(f"  {side} {kind:11} file {len(data) / 1048576:5.2f} MiB  decoding adds {(after - before) / 1024:6.0f} MiB")


def one(path):
    data = SimpleUploadedFile("p", Path(path).read_bytes())
    before = peak_kib()
    clean_image(data, max_bytes=10**8, max_side=4096)
    print(before, peak_kib())


# --- The stack, through the proxy ------------------------------------------------------------------------


def call(method, path, body=None, token=None, raw=None, kind="application/json"):
    headers = {"Content-Type": kind}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = raw if raw is not None else None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data, headers, method=method), timeout=60) as r:
            text = r.read()
            return r.status, json.loads(text) if text[:1] in (b"{", b"[") else text
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except OSError as e:
        return "no answer", str(e)


def ok(answer):
    status, body = answer
    assert status in (200, 201, 204), (status, body)
    return body


BOUNDARY = "memory-probe-9f3c1e7a5b2d4c60"  # long: a one-letter one turns up inside a picture's bytes by chance


def send(method, path, token, data):
    head = f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="image"; filename="p"\r\nContent-Type: application/octet-stream\r\n\r\n'
    body = head.encode() + data + f"\r\n--{BOUNDARY}--\r\n".encode()
    return call(method, path, token=token, raw=body, kind=f"multipart/form-data; boundary={BOUNDARY}")


def login(email):
    return ok(call("POST", "auth/login/", {"email": email, "password": PW}))["access"]


def setup(heavy):
    if call("POST", "auth/login/", {"email": "mem-a@example.test", "password": PW})[0] == 200:
        print("  the accounts are there already")
        return
    root = login("root@example.test")
    craft = next(c for c in ok(call("GET", "catalog/categories/"))["results"] if c["name"] == "Handmade Crafts")
    sub = next(s for s in ok(call("GET", f"catalog/categories/{craft['id']}/"))["subcategories"] if s["name"] == "Pottery and ceramics")["id"]
    legacy = stored(heavy)
    small = io.BytesIO()
    Image.new("RGB", (96, 96), "teal").save(small, "PNG")
    for n, name in enumerate("abcdef"):
        email = f"mem-{name}@example.test"
        ok(call("POST", "auth/register/", {"email": email, "full_name": f"Memory {name.upper()}", "phone_number": f"+96475099000{n}", "password": PW}))
        token = login(email)
        if os.environ.get("MEMORY_PUSH"):  # so the push worker has notices to send
            call("POST", "push/devices/", {"installation_id": f"rehearsal-memory-{name}-phone", "secret": "s" * 40, "platform": "android"}, token)
        ok(call("POST", "artisans/application/", {}, token))
        ok(call("PATCH", "artisans/application/", {"business_name": f"Memory shop {name}", "description": "d", "operates_from": "home",
                "city": "Erbil", "district": "Ankawa", "public_phone": "07501234567", "accept_terms": True, "accept_public_phone": True,
                "specialties": [sub]}, token))
        ok(send("POST", "artisans/application/portfolio/", token, small.getvalue()))
        application = ok(call("POST", "artisans/application/submit/", {}, token))["id"]
        ok(call("POST", f"admin/artisans/applications/{application}/approve/", {"specialties": [{"subcategory": sub, "approved": True, "reason": ""}]}, root))
        product = ok(call("POST", "artisans/products/", {"subcategory": sub, "title": f"Memory bowl {name}", "description": "d", "price_iqd": 9000,
                          "stock_quantity": 20, "attributes": {"materials": "Clay"}}, token))["id"]
        ok(send("POST", f"artisans/products/{product}/images/", token, small.getvalue()))
        ok(call("POST", f"artisans/products/{product}/publish/", {}, token))
        if name in "def":
            item = PortfolioImage.objects.get(application_id=application)
            Path(item.image.path).write_bytes(legacy)
    print(f"  six Artisans; d, e and f hold a stored 4096 px {heavy} picture of {len(legacy) / 1048576:.2f} MiB")


class Load:
    """Counts every answer, and asks for the health page all along."""

    def __init__(self):
        self.answers, self.health, self.stop = Counter(), [], threading.Event()
        self.threads = [threading.Thread(target=self.poll), threading.Thread(target=self.browse)]

    def __enter__(self):
        for thread in self.threads:
            thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        for thread in self.threads:
            thread.join()

    def note(self, name, answer):
        self.answers[f"{name} {answer[0]}"] += 1
        return answer

    def poll(self):
        while not self.stop.is_set():
            started = time.monotonic()
            status = call("GET", "health/")[0]
            self.health.append(time.monotonic() - started)
            self.answers[f"health {status}"] += 1
            time.sleep(0.2)

    def browse(self):
        shops = ok(call("GET", "shops/"))["results"]
        while not self.stop.is_set():
            for path in ("products/", "shops/", f"shops/{shops[0]['slug']}/", "catalog/categories/"):
                self.note("browse", call("GET", path))
            time.sleep(0.1)

    def report(self):
        for name, count in sorted(self.answers.items()):
            print(f"  {name}: {count}")
        slow = sorted(self.health)
        print(f"  health: {len(slow)} checks, median {slow[len(slow) // 2]:.2f} s, slowest {slow[-1]:.2f} s")
        bad = sum(n for name, n in self.answers.items() if name.split()[-1] not in ("200", "201", "204") and name != "publish 4096 429")
        verdict = "PASS" if not bad and slow[-1] < 2 else "FAIL"
        print(f"  {verdict}: {bad} requests without a 2xx answer, slowest health check {slow[-1]:.2f} s")
        sys.exit(verdict != "PASS")


def publisher(name):
    """(access token, the stored application picture this Artisan publishes)"""
    email = f"mem-{name}@example.test"
    return login(email), PortfolioImage.objects.get(application__user__email=email).pk


def publish(load, person):
    token, item = person
    body = {"kind": "portfolio", "id": item, "confirm": True}
    status, shop = load.note("publish 4096", call("POST", "artisans/shop/publish-application-picture/", body, token))
    if status == 200:  # the shop takes twelve: remove the copy again
        load.note("delete", call("DELETE", f"artisans/shop/portfolio/{shop['portfolio'][-1]['id']}/", token=token))
    return status


def uploader(name, kind):
    """(access token, the product picture this Artisan replaces, a 2048 px picture, its kind)"""
    token = login(f"mem-{name}@example.test")
    product = ok(call("GET", "artisans/products/", token=token))["results"][0]["id"]
    image = ok(call("GET", f"artisans/products/{product}/", token=token))["images"][0]["id"]
    return token, f"artisans/products/{product}/images/{image}/", picture(kind, 2048), kind


def upload(load, person):
    token, path, data, kind = person
    load.note(f"upload 2048 {kind}", send("PUT", path, token, data))


def mix(rounds):
    uploaders = [uploader(name, kind) for name, kind in (("a", "jpeg"), ("b", "png-alpha"), ("c", "webp-alpha"))]
    last = publisher("d")
    for token in [person[0] for person in uploaders] + [last[0]]:  # the mail worker has something to send
        call("POST", "auth/email/send-code/", {}, token)  # three an hour per account: later runs may get 429, ignored
    with Load() as load, ThreadPoolExecutor(4) as pool:
        for _ in range(rounds):
            jobs = [pool.submit(upload, load, person) for person in uploaders] + [pool.submit(publish, load, last)]
            for job in jobs:
                job.result()
    load.report()


def burst(workers, rounds):
    publishers = [publisher(name) for name in "def"[:workers]]
    uploaders = [uploader(name, "webp-alpha") for name in "abc"]
    with Load() as load, ThreadPoolExecutor(workers + 3) as pool:
        for _ in range(rounds):
            published = [pool.submit(publish, load, person) for person in publishers]
            time.sleep(0.2)  # the publishes reach the workers first
            uploaded = [pool.submit(upload, load, person) for person in uploaders]
            if 200 not in [job.result() for job in published]:
                load.answers["round without a publish"] += 1
            for job in uploaded:
                job.result()
    load.report()


action, args = sys.argv[2], sys.argv[3:]
if action == "formats":
    formats()
elif action == "one":
    one(args[0])
elif action == "setup":
    setup(args[0])
elif action == "mix":
    mix(int(args[0]))
elif action == "burst":
    burst(int(args[0]), int(args[1]))
else:
    sys.exit("unknown action")
