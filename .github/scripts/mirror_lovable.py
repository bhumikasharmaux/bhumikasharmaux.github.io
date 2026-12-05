"""Copy the published Lovable site into a folder that GitHub Pages can serve.

Run by .github/workflows/sync-lovable.yml. Standard library only.

  python .github/scripts/mirror_lovable.py <out_dir>

Env:
  LOVABLE_URL  published Lovable site (default https://bhumikasharma.lovable.app)
  LIVE_URL     this GitHub Pages site (default https://bhumikasharmaux.github.io)
  FORCE        "true" to deploy even if nothing changed

Writes changed=true|false to $GITHUB_OUTPUT. Exits non-zero (so nothing is
deployed) if the download looks broken.
"""
import os
import re
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urljoin, urlparse

SRC = os.environ.get("LOVABLE_URL", "https://bhumikasharma.lovable.app").rstrip("/") + "/"
LIVE = os.environ.get("LIVE_URL", "https://bhumikasharmaux.github.io").rstrip("/") + "/"
FORCE = os.environ.get("FORCE", "false").lower() == "true"
OUT = Path(sys.argv[1]).resolve()
OUT.mkdir(parents=True, exist_ok=True)
HOST = urlparse(SRC).netloc
UA = {"User-Agent": "Mozilla/5.0 (portfolio sync)"}

REF = re.compile(r"""["'(`]\s*(/?(?:assets|lovable-uploads|images|img|fonts|__l5e/assets-v1)/[^"'()`\s?#]+)""")
# Any other site file the app links to by absolute path (résumé PDF, videos, images).
MEDIA = re.compile(r"""["'`](/[^"'`\s?#()<>]+\.(?:pdf|png|jpe?g|webp|svg|gif|mp4|webm|mov|ico|woff2?|ttf|otf))["'`]""")
SLUG = re.compile(r"""slug:"([a-z0-9][a-z0-9-]*)\"""")
TOP = re.compile(r"""(?:href|src|content)=["'](/[^"'?#]+\.(?:png|jpe?g|webp|svg|ico|txt|xml|webmanifest|json))["']""")
# Lovable's own analytics script only works on lovable.app; on GitHub it 404s.
LOVABLE_ANALYTICS = re.compile(r"<script[^>]*/__l5e/[^>]*>\s*</script>\s*")


def get(url: str) -> bytes:
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise last


def save(path: str, data: bytes) -> None:
    p = (OUT / path.lstrip("/")).resolve()
    assert str(p).startswith(str(OUT)), path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def output(key: str, value: str) -> None:
    print(f"{key}={value}")
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


index = get(SRC + f"?sync={int(time.time())}").decode("utf-8")
index = LOVABLE_ANALYTICS.sub("", index)
# The remix kept the old Atrangi Studio link-preview picture. Use the portfolio's
# own card (og-image.png, kept in this repo) instead, until Lovable gets a new one.
OLD_SOCIAL = "social-images/social-1775739386950-image_24.webp"
if OLD_SOCIAL in index:
    index = re.sub(r'https://[^"\']*' + re.escape(OLD_SOCIAL), LIVE + "og-image.png", index)
if 'id="root"' not in index or not re.search(r'src="/assets/[^"]+\.js"', index):
    sys.exit("Lovable index.html looks wrong (no root div or app script); not deploying.")

queue = set(REF.findall(index)) | set(TOP.findall(index)) | set(MEDIA.findall(index)) | {"/favicon.ico", "/robots.txt", "/placeholder.svg"}
required = set(REF.findall(index))  # the app's own js/css must download
done, failed, slugs = set(), [], set()
while queue:
    path = "/" + queue.pop().lstrip("/")
    if path in done:
        continue
    done.add(path)
    url = urljoin(SRC, path)
    if urlparse(url).netloc != HOST:
        continue
    try:
        data = get(url)
    except Exception as e:  # noqa: BLE001
        failed.append(f"{path}: {e}")
        continue
    if path.endswith(".js") and b"formsubmit.co" in data:
        # FormSubmit can take >20 s to answer; give the contact form 90 s.
        data = data.replace(b"AbortSignal.timeout(2e4)", b"AbortSignal.timeout(9e4)")
    save(path, data)
    if path.endswith((".js", ".css", ".html")):
        text = data.decode("utf-8", "ignore")
        for ref in REF.findall(text) + MEDIA.findall(text):
            ref = "/" + ref.lstrip("/")
            if ref not in done:
                queue.add(ref)
        slugs.update(SLUG.findall(text))

missing = [f for f in failed if f.split(":")[0].lstrip("/") in {r.lstrip("/") for r in required}]
if missing:
    sys.exit("Could not download app files; not deploying:\n" + "\n".join(missing))
for f in failed:
    print("warning: skipped", f)

save("index.html", index.encode("utf-8"))
save("404.html", index.encode("utf-8"))  # lets page refreshes on sub-routes load the app
# Give each case study a real page (HTTP 200), so shared links preview properly.
for slug in sorted(slugs):
    save(f"work/{slug}/index.html", index.encode("utf-8"))
print("case-study pages:", ", ".join(sorted(slugs)) or "none")

try:
    live = get(LIVE + f"index.html?sync={int(time.time())}").decode("utf-8")
except Exception:  # noqa: BLE001
    live = ""
changed = FORCE or live.strip() != index.strip()
if not changed:
    # Files with fixed names (résumé PDF, favicon...) can change without the page
    # changing, so compare those byte for byte with what is live.
    for p in sorted(done):
        if p.startswith(("/assets/", "/__l5e/")) or not (OUT / p.lstrip("/")).is_file():
            continue
        try:
            same = get(LIVE + p.lstrip("/") + f"?sync={int(time.time())}") == (OUT / p.lstrip("/")).read_bytes()
        except Exception:  # noqa: BLE001
            same = False
        if not same:
            print("changed file:", p)
            changed = True
            break
print("files:", sum(1 for p in OUT.rglob("*") if p.is_file()))
output("changed", "true" if changed else "false")
