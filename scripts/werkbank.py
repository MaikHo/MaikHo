"""Erzeugt Maiks Profilkarte aus öffentlichen GitHub-Daten (nur Python-Standardbibliothek)."""
import argparse
import base64
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import partial
from html import escape
import json
import os
from pathlib import Path
import tempfile
import time
from xml.etree import ElementTree
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://api.github.com"
LOGIN = "MaikHo"
REPO = "MaikHo/MaikHo"
ZIEL = "assets/github-zahlen.svg"
MAX_WARTESEKUNDEN = 12
PROJEKTE = (
    ("Agentic-AI-Handbuch", "Agentic-AI-Engineering-Technisches-Handbuch"),
    ("AI-KnowledgeBase", "AI-KnowledgeBase"),
    ("OpenCodeBuch", "OpenCodeBuch"),
    ("Maiks B-Studio", "MaiksB-Studio"),
)
BALKEN = (
    ("Push-Ereignisse", "PushEvent"),
    ("Issue-Kommentare", "IssueCommentEvent"),
    ("Issue-Ereignisse", "IssuesEvent"),
    ("Pull-Request-Ereignisse", "PullRequestEvent"),
)


class KeineUmleitung(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def wartezeit(fehler, pause, uhr):
    try:
        retry_after = int(fehler.headers.get("Retry-After", ""))
    except ValueError:
        retry_after = None
    if fehler.code in {403, 429}:
        limit = (fehler.code == 429 or retry_after is not None or
                 fehler.headers.get("X-RateLimit-Remaining") == "0" or
                 "rate limit" in str(fehler.reason).lower())
        if not limit:
            return None
        if retry_after is None and fehler.headers.get("X-RateLimit-Remaining") == "0":
            try:
                retry_after = int(fehler.headers["X-RateLimit-Reset"]) - int(uhr()) + 1
            except (TypeError, ValueError):
                return None
        # Ohne konkreten kleinen Wartewert dem späteren GitHub-Ersatztermin überlassen.
        if retry_after is None or retry_after > MAX_WARTESEKUNDEN:
            return None
        return max(1, retry_after)
    if fehler.code not in {408, 500, 502, 503, 504}:
        return None
    if retry_after is not None and retry_after > MAX_WARTESEKUNDEN:
        return None
    return max(1, retry_after) if retry_after is not None else pause


def github(path, token=None, aenderung=None, *, warten=time.sleep, uhr=time.time):
    header = {"Accept": "application/vnd.github+json",
              "User-Agent": "MaikHo-Profil-Werkbank"}
    if token:
        header["Authorization"] = f"Bearer {token}"
    data = None
    if aenderung is not None:
        header["Content-Type"] = "application/json"
        data = json.dumps(aenderung).encode()
    opener = build_opener(KeineUmleitung()) if token else build_opener()
    request = Request(API + path, data=data, headers=header,
                      method="PUT" if data is not None else "GET")
    # Nur GET wiederholen. Nach einem unklaren PUT-Ausgang entscheidet ein neuer Lauf
    # anhand der tatsächlich gespeicherten Karte; kein blindes Wiederholen des Schreibens.
    for versuch, pause in enumerate((2, 5, None), 1):
        try:
            with opener.open(request, timeout=8) as result:
                return json.load(result)
        except HTTPError as fehler:
            if data is not None or pause is None:
                raise
            delay = wartezeit(fehler, pause, uhr)
            if delay is None:
                raise
            print(f"GitHub GET: HTTP {fehler.code}, Versuch {versuch}; erneut in {delay}s.", flush=True)
        except (URLError, TimeoutError):
            if data is not None or pause is None:
                raise
            delay = pause
            print(f"GitHub GET: Transportfehler, Versuch {versuch}; erneut in {delay}s.", flush=True)
        warten(delay)

def zahl(obj, name):
    wert = obj[name]
    if type(wert) is not int or wert < 0:
        raise ValueError(f"GitHub-Feld {name} ist keine gültige Zahl.")
    return wert


def sammeln(abrufen, jetzt):
    """Liest höchstens drei Seiten öffentlicher Ereignisse und dedupliziert IDs."""
    typzahlen = Counter()
    gesehen = set()
    gesamt = 0
    start = jetzt - timedelta(days=30)
    for seite in (1, 2, 3):
        ereignisse = abrufen(f"/users/{LOGIN}/events/public?per_page=100&page={seite}")
        if not isinstance(ereignisse, list) or len(ereignisse) > 100:
            raise ValueError("Unerwartetes GitHub-Ereignisformat.")
        gesamt += len(ereignisse)
        for event in ereignisse:
            if event["public"] is not True:
                raise ValueError("Unerwartet nicht öffentliches GitHub-Ereignis.")
            zeit = datetime.fromisoformat(event["created_at"].replace("Z", "+00:00"))
            eid = event["id"]
            if start <= zeit <= jetzt and eid not in gesehen:
                gesehen.add(eid)
                typzahlen[event["type"]] += 1
        if len(ereignisse) < 100:
            break

    profil = abrufen(f"/users/{LOGIN}")
    if profil.get("login", "").casefold() != LOGIN.casefold():
        raise ValueError("Unerwartetes GitHub-Profil.")
    sterne = {}
    for anzeige, name in PROJEKTE:
        repo = abrufen(f"/repos/{LOGIN}/{name}")
        if repo["private"] is not False or repo["full_name"].casefold() != f"{LOGIN}/{name}".casefold():
            raise ValueError("Unerwartetes oder nicht öffentliches Repository.")
        sterne[anzeige] = zahl(repo, "stargazers_count")
    return typzahlen, len(gesehen), gesamt == 300, sterne, zahl(profil, "public_repos"), zahl(profil, "followers")


def svg(daten, jetzt):
    typzahlen, anzahl, begrenzt, sterne, repos, follower = daten
    rang = max(1, *(typzahlen[k] for _, k in BALKEN))
    links, rechts = [], []
    for i, (label, key) in enumerate(BALKEN):
        y = 104 + i * 31
        n = typzahlen[key]
        links.extend([
            f'<text x="25" y="{y}" class="label">{escape(label)}</text>',
            f'<text x="267" y="{y}" text-anchor="end" class="number">{n}</text>',
            f'<rect x="25" y="{y+7}" width="242" height="3" rx="1.5" fill="#332b49"/>',
            f'<rect x="25" y="{y+7}" width="{242*n/rang:.1f}" height="3" rx="1.5" fill="#aa8af4"/>',
        ])
    for i, (label, _) in enumerate(PROJEKTE):
        y = 108 + i * 32
        rechts.extend([
            f'<text x="312" y="{y}" class="label">{escape(label)}</text>',
            f'<text x="535" y="{y}" class="number" text-anchor="end">★ {sterne[label]}</text>',
        ])
    stand = jetzt.strftime("%d.%m.%Y")
    hinweis = "GitHub Public Events · max. 300 · Push-Ereignisse sind keine Commits" if begrenzt else (
        "GitHub Public Events · Balken sind eine Auswahl · Pushes sind keine Commits")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="560" height="280" viewBox="0 0 560 280" role="img" aria-labelledby="titel beschreibung" data-stand-utc="{jetzt.date().isoformat()}">
<title id="titel">Maiks Werkbank</title>
<desc id="beschreibung">{anzahl} sichtbare öffentliche Ereignisse in 30 Tagen. Stand {stand}.</desc>
<style>text{{font-family:DejaVu Sans,sans-serif}}.headline{{font-size:23px;font-weight:700;fill:#f4eeff}} .sub{{font-size:12px;fill:#cbc0e6}} .section{{font-size:11px;font-weight:700;fill:#cdb6ff;letter-spacing:1px}} .label{{font-size:12px;fill:#f3eefb}} .number{{font-size:13px;font-weight:700;fill:#e2d3ff}}</style>
<rect x=".5" y=".5" width="559" height="279" rx="15" fill="#171526" stroke="#887dc2"/>
<text x="25" y="34" class="headline">Maiks Werkbank</text>
<text x="25" y="54" class="sub">Was sich auf GitHub gerade bewegt</text>
<rect x="417" y="19" width="118" height="27" rx="7" fill="#372b51"/>
<text x="476" y="37" text-anchor="middle" class="section">LETZTE 30 TAGE</text>
<path d="M25 67h510 M290 77v143 M25 228h510" stroke="#4b426a"/>
<text x="25" y="84" class="section">AKTIVITÄT · {anzahl} EREIGNISSE</text>
<text x="312" y="84" class="section">STERNE · {len(PROJEKTE)} PROJEKTE</text>
{''.join(links)}
{''.join(rechts)}
<text x="25" y="251" class="label">{repos} öffentliche Repos</text>
<text x="226" y="251" class="label">{follower} Follower</text>
<text x="535" y="251" text-anchor="end" class="sub">Abruf: {stand}</text>
<text x="25" y="269" class="sub">{hinweis}</text>
</svg>
'''


def pruefe_svg(inhalt):
    """Prüft die auf die Werkbank beschränkte SVG und liefert den UTC-Stand."""
    if len(inhalt) > 24_000 or b"<!DOCTYPE" in inhalt.upper() or b"<!ENTITY" in inhalt.upper():
        raise ValueError("Unzulässige Werkbank-SVG.")
    wurzel = ElementTree.fromstring(inhalt)
    ns = "{http://www.w3.org/2000/svg}"
    if (wurzel.tag != ns + "svg" or wurzel.get("viewBox") != "0 0 560 280"
            or wurzel.get("role") != "img" or wurzel.get("aria-labelledby") != "titel beschreibung"
            or wurzel.findtext(ns + "title") != "Maiks Werkbank"
            or not wurzel.findtext(ns + "desc")):
        raise ValueError("Ungültige Werkbank-SVG.")
    erlaubt = {"svg", "title", "desc", "style", "text", "rect", "path"}
    for element in wurzel.iter():
        if element.tag not in {ns + name for name in erlaubt}:
            raise ValueError("Unerwartetes SVG-Element.")
        if any(":" in name or "{" in name or name.lower().startswith("on")
               or name.lower() in {"href", "style", "src"} or "url(" in wert.lower()
               for name, wert in element.attrib.items()):
            raise ValueError("Unzulässiges SVG-Attribut.")
        if element.tag == ns + "style" and any(marker in (element.text or "").lower()
                for marker in ("url", "@", "\\")):
            raise ValueError("Unzulässiger SVG-Style.")
    return date.fromisoformat(wurzel.attrib["data-stand-utc"])


def publizieren(inhalt, abrufen=github, env=os.environ):
    if (env.get("GITHUB_REPOSITORY") != REPO or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch", "push"}):
        raise ValueError("Nur im Profil-Repository auf main und nicht aus einem Pull Request veröffentlichen.")
    stand = pruefe_svg(inhalt)
    token = env["GH_TOKEN"]
    if not token:
        raise ValueError("GitHub-Workflow-Token fehlt.")
    path = f"/repos/{REPO}/contents/{ZIEL}"
    vorher = abrufen(path + "?ref=main", token=token)
    if vorher["path"] != ZIEL or vorher["encoding"] != "base64" or vorher["type"] != "file":
        raise ValueError("Unerwartetes Ziel für die Statistik-Karte.")
    alt = base64.b64decode(vorher["content"])
    if alt == inhalt:
        return "Karte unverändert."
    try:
        alter_stand = pruefe_svg(alt)
    except (ValueError, KeyError, ElementTree.ParseError):
        alter_stand = None
    if alter_stand is not None and (alter_stand > stand or
            (alter_stand == stand and env["GITHUB_EVENT_NAME"] == "schedule")):
        return "Karte ist auf main bereits mindestens so aktuell."
    abrufen(path, token=token, aenderung={
        "message": "chore: öffentliche Werkbank-Statistik aktualisieren",
        "branch": "main",
        "sha": vorher["sha"],
        "content": base64.b64encode(inhalt).decode("ascii"),
    })
    return "Werkbank-Karte aktualisiert."


def ist_aktuell(pfad, jetzt):
    """Nur eine gültige Karte mit heutigem UTC-Stand überspringen."""
    try:
        return pruefe_svg(pfad.read_bytes()) >= jetzt.date()
    except (FileNotFoundError, ValueError, KeyError, ElementTree.ParseError):
        return False

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ausgabe", type=Path, default=Path(ZIEL))
    parser.add_argument("--publizieren", action="store_true", help="Vorher erzeugte Karte im Workflow schreiben.")
    parser.add_argument("--nur-wenn-veraltet", action="store_true",
                        help="Beim Zeitplan eine bereits aktuelle Karte nicht erneut erzeugen.")
    args = parser.parse_args()
    if args.publizieren:
        print(publizieren(args.ausgabe.read_bytes()))
        return
    jetzt = datetime.now(timezone.utc)
    if args.nur_wenn_veraltet and ist_aktuell(Path(ZIEL), jetzt):
        print("Werkbank-Karte hat bereits den heutigen UTC-Abrufstand.")
        return
    # Der separate CI-Job verwendet ausschließlich sein lesendes Standardtoken.
    abrufen = partial(github, token=os.environ.get("WERKBANK_LESEN_TOKEN"))
    inhalt = svg(sammeln(abrufen, jetzt), jetzt)
    pruefe_svg(inhalt.encode("utf-8"))
    print(f"Öffentliche GitHub-Daten vollständig gelesen; SVG für {jetzt.date().isoformat()} validiert.")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.ausgabe.parent,
                                     delete=False) as tmp:
        tmp.write(inhalt)
    Path(tmp.name).replace(args.ausgabe)


if __name__ == "__main__":
    main()
