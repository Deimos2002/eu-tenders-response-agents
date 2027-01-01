"""Builds the examples page of one project: its own interface, with real answers saved as files.

    python build.py <app> <interface: built folder or index.html> <out> [source of the answers]

Needs httpx. Only the copilot's questions call a model: 16 questions, a few cents.
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
HOST = "https://{}.ashyisland-fb3eded8.italynorth.azurecontainerapps.io/"
# live app, GitHub repository, and what saved.js needs to know about the app's requests
APPS = {
    "tenders": ("tenders-demo", "eu-tenders-response-agents",
                'api: /^api\\//, french: true, post: (path, b) => path === "api/bids" && !b.live ? `api/bids/${b.tender_id}` : null'),
    "alerts": ("alert2attack-demo", "alert2attack-agent",
               'api: /^(health|me|scenarios|investigations|reviews|search\\/)/, empty: /^reviews|\\/feedback$/, '
               'search: (path, x, hit) => path === "scenarios" ? x.filter((r) => hit([r.scenario_id, r.rule_title, r.host])) '
               ': { ...x, events: x.events.filter((e) => hit([JSON.stringify(e).replaceAll("\\\\\\\\", "\\\\")])) }'),
    "coach": ("foodcoach-demo", "food-coach-ai", "api: /^api\\//"),
    "copilot": ("copilot-api", "eu-compliance-copilot",
                'api: /^api\\//, post: (path, b) => path === "api/ask" ? `api/ask/${b.lang}/${b.question.trim().slice(0, 90)}` : null'),
}
CSS = {
    "alerts": 'a[href$="/search"] { display: none; }',  # a search of the techniques needs the server
    "coach": "#go, #left, #out details:has(.flag) { display: none; }",  # a new review and a flag need the server
    "copilot": ("#app, .chat, .law { height: calc(100dvh - 44px) !important; } .follow { display: none !important; }"
                " @media (max-width: 520px) { #app, .chat, .law { height: calc(100dvh - 56px) !important; } }"),
}

app, interface, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
container, repo, rules = APPS[app]
live, base = HOST.format(container), f"/{repo}/"
http = httpx.Client(base_url=sys.argv[4] if len(sys.argv) > 4 else live, timeout=180)


def save(name: str, body: object, lang: str = "") -> None:
    path = out / "saved" / (re.sub(r"[^\w./-]", "_", name, flags=re.ASCII) + lang + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def get(path: str, **kw) -> object:
    r = http.get(path, **kw)
    r.raise_for_status()
    return r.json()


def tenders() -> list[str]:
    for lang in ("en", "fr"):
        head, end = {"Accept-Language": lang}, ".fr" if lang == "fr" else ""
        listed = get("api/tenders", headers=head) | {"live_runs_left": 0}
        save("api/tenders", listed, end)
        for t in listed["tenders"]:
            i = t["id"]
            save(f"api/tenders/{i}/specification", get(f"api/tenders/{i}/specification"), end)
            bid = http.post("api/bids", json={"tender_id": i, "live": False}, headers=head).raise_for_status().json()
            if bid["draft"] and not end:
                word = http.get(f"api/bids/{bid['id']}/export.docx").raise_for_status().content
                (out / f"api/bids/{i}").mkdir(parents=True, exist_ok=True)
                (out / f"api/bids/{i}/export.docx").write_bytes(word)
            save(f"api/bids/{i}", bid | {"id": i}, end)
    return [f"bids/{t['id']}" for t in listed["tenders"]]


def alerts() -> list[str]:
    save("health", get("health"))
    save("me", get("me"))
    listed = get("scenarios")
    save("scenarios", listed)
    for s in listed:
        i = s["scenario_id"]
        save(f"scenarios/{i}", get(f"scenarios/{i}"))
        for limit in {m for m in re.findall(r"EVENT_LIMIT = (\d+)", (interface.parent / "src/features/CasePage.tsx").read_text("utf-8"))}:
            save(f"scenarios/{i}/events~limit={limit}", get(f"scenarios/{i}/events", params={"limit": limit}))
    # Only the runs recorded in the repository: what visitors ran stays theirs.
    recorded = {r["id"] for r in json.loads((interface.parents[1] / "datasets/demo/recorded_runs.json").read_text("utf-8"))}
    runs = [r for r in get("investigations", params={"limit": 50}) if r["id"] in recorded]
    save("investigations~limit=50", runs)
    for r in runs:
        save(f"investigations/{r['id']}", r)
        for e in set(re.findall(r'"([a-z]+[-_:][^"\s]*|T\d{4}(?:\.\d{3})?)"', json.dumps(r["result"]))):
            found = http.get(f"investigations/{r['id']}/evidence/{e}")
            if found.status_code == 200 and "json" in found.headers["content-type"]:
                save(f"investigations/{r['id']}/evidence/{e}", found.json())
    return [f"cases/{s['scenario_id']}" for s in listed]


def coach() -> list[str]:
    weeks = get("api/weeks") | {"live_left": 0}
    save("api/weeks", weeks)
    for w in weeks["weeks"]:
        save(f"api/weeks/{w['id']}", get(f"api/weeks/{w['id']}"))
        save(f"api/weeks/{w['id']}/review", get(f"api/weeks/{w['id']}/review"))
    (out / "archivo.woff2").write_bytes(http.get("archivo.woff2").raise_for_status().content)
    return []


def copilot() -> list[str]:
    global html
    save("api/health", get("api/health"))
    page = interface.read_text("utf-8")
    passages = set()
    for lang, block in zip(("fr", "en"), re.findall(r"suggestions: (\[.*?\]),\s*followTitle", page, re.S), strict=True):
        answered = []
        for question in json.loads(re.sub(r"\s*\n\s*", " ", block)):
            kept = out / "saved" / (re.sub(r"[^\w./-]", "_", f"api/ask/{lang}/{question.strip()[:90]}", flags=re.ASCII) + ".json")
            if kept.exists():  # asked before: a question costs money
                answered.append(question)
                continue
            while (r := http.post("api/ask", json={"question": question, "lang": lang, "history": []})).status_code == 429:
                time.sleep(int(r.headers.get("retry-after", 30)))
            a = r.raise_for_status().json()
            print(lang, a["status"], len(a["citations"]), question)
            if a["status"] != "verified":  # the app held its answer back: not an example to offer
                continue
            answered.append(question)
            save(f"api/ask/{lang}/{question.strip()[:90]}", a)
            passages |= {c["chunk_id"] for c in a["citations"]} | {s["chunk_id"] for s in a.get("sources", []) if "chunk_id" in s}
        html = html.replace(block, json.dumps(answered, ensure_ascii=False))
    for p in passages:
        save(f"api/provision/{p}", get(f"api/provision/{p}"))
    shutil.copytree(interface.parent / "fonts", out / "fonts", dirs_exist_ok=True)
    return []


out.mkdir(parents=True, exist_ok=True)
if interface.is_dir():
    shutil.copytree(interface, out, dirs_exist_ok=True)
    html = (interface / "index.html").read_text("utf-8")
else:
    html = (interface.read_text("utf-8") if interface.exists() else http.get("").text).replace('"/fonts/', f'"{base}fonts/').replace("(/fonts/", f"({base}fonts/")
html = html.replace("Generate a new live review to call the model now.", "Open the live app to generate a new one.")
routes = globals()[app]()
head = (f'<script>window.SAVED = {{ base: "{base}", live: "{live}", {rules} }};</script>'
        f'<script src="{base}saved.js"></script><link rel="stylesheet" href="{base}saved.css">')
html = re.sub(r"(<head[^>]*>\s*(?:<meta charset[^>]*>)?)", lambda m: m[1] + head, html, count=1, flags=re.I)
assert head in html
for page in ["index.html", "404.html", *(f"{r}/index.html" for r in routes)]:  # a page per address, so links can be shared
    (out / page).parent.mkdir(parents=True, exist_ok=True)
    (out / page).write_text(html, encoding="utf-8", newline="\n")
shutil.copy(HERE / "saved.js", out)
(out / "saved.css").write_text((HERE / "saved.css").read_text("utf-8") + CSS.get(app, "") + "\n", encoding="utf-8", newline="\n")
(out / ".nojekyll").write_text("")
files = [f for f in out.rglob("*") if f.is_file() and ".git" not in f.parts]
print(app, len(files), "files", round(sum(f.stat().st_size for f in files) / 1e6, 1), "MB")
