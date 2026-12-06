"""Erzeugt Maiks Profilkarte aus öffentlichen GitHub-Daten (nur Python-Standardbibliothek)."""
import argparse
import base64
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import tempfile
from xml.etree import ElementTree
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = "https://api.github.com"
LOGIN = "MaikHo"
REPO = "MaikHo/MaikHo"
ZIEL = "assets/github-zahlen.svg"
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


def github(path, token=None, aenderung=None):
    header = {"Accept": "application/vnd.github+json",
              "User-Agent": "MaikHo-Profil-Werkbank"}
    if token:
        header["Authorization"] = f"Bearer {token}"
    data = None
    if aenderung is not None:
        header["Content-Type"] = "application/json"
        data = json.dumps(aenderung).encode()
    opener = build_opener(KeineUmleitung()) if token else build_opener()
    with opener.open(Request(API + path, data=data, headers=header,
                             method="PUT" if data is not None else "GET"), timeout=15) as result:
        return json.load(result)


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


def publizieren(inhalt, abrufen=github, env=os.environ):
    if (env.get("GITHUB_REPOSITORY") != REPO or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch", "push"}):
        raise ValueError("Nur im Profil-Repository auf main und nicht aus einem Pull Request veröffentlichen.")
    token = env["GH_TOKEN"]
    if not token:
        raise ValueError("GitHub-Workflow-Token fehlt.")
    path = f"/repos/{REPO}/contents/{ZIEL}"
    vorher = abrufen(path + "?ref=main", token=token)
    if vorher["path"] != ZIEL or vorher["encoding"] != "base64" or vorher["type"] != "file":
        raise ValueError("Unerwartetes Ziel für die Statistik-Karte.")
    if base64.b64decode(vorher["content"]) == inhalt:
        return "Karte unverändert."
    abrufen(path, token=token, aenderung={
        "message": "chore: öffentliche Werkbank-Statistik aktualisieren",
        "branch": "main",
        "sha": vorher["sha"],
        "content": base64.b64encode(inhalt).decode("ascii"),
    })
    return "Werkbank-Karte aktualisiert."


def ist_aktuell(pfad, jetzt):
    """Prüft den UTC-Abrufstand im bereits publizierten Bild."""
    try:
        wurzel = ElementTree.parse(pfad).getroot()
    except (FileNotFoundError, ElementTree.ParseError):
        return False
    return (wurzel.tag == "{http://www.w3.org/2000/svg}svg"
            and wurzel.get("data-stand-utc") == jetzt.date().isoformat())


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
    inhalt = svg(sammeln(github, jetzt), jetzt)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.ausgabe.parent,
                                     delete=False) as tmp:
        tmp.write(inhalt)
    Path(tmp.name).replace(args.ausgabe)


if __name__ == "__main__":
    main()
