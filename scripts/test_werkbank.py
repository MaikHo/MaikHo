import base64
import io
import sys
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone
from pathlib import Path
import unittest
from xml.etree import ElementTree

import werkbank as w


JETZT = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
ENV = {"GITHUB_REPOSITORY": w.REPO, "GITHUB_REF": "refs/heads/main",
       "GITHUB_EVENT_NAME": "schedule", "GH_TOKEN": "synthetisch"}


def event(id_, tage=0, public=True):
    return {"id": str(id_), "created_at": (JETZT - timedelta(days=tage)).isoformat(),
            "public": public, "type": "PushEvent"}


def fixture(seiten):
    def abrufen(path):
        if "/events/public?" in path:
            return seiten[int(path.rsplit("=", 1)[1]) - 1]
        if path == f"/users/{w.LOGIN}":
            return {"login": w.LOGIN, "public_repos": 17, "followers": 4}
        return {"private": False, "full_name": path.removeprefix("/repos/"), "stargazers_count": 8}
    return abrufen


class Werkbank(unittest.TestCase):
    def test_zeitfenster_und_dupletten(self):
        seiten = [[event(1), event(1), event(2, 30), event(3, 31), event(4, -1)]]
        zahlen, anzahl, begrenzt, sterne, repos, follower = w.sammeln(fixture(seiten), JETZT)
        self.assertEqual((anzahl, zahlen["PushEvent"], begrenzt, repos, follower), (2, 2, False, 17, 4))
        self.assertEqual(set(sterne.values()), {8})

    def test_limit_wird_sichtbar(self):
        seiten = [[event(100 * i + j) for j in range(100)] for i in range(3)]
        daten = w.sammeln(fixture(seiten), JETZT)
        self.assertEqual(daten[1:3], (300, True))
        grafik = w.svg(daten, JETZT)
        self.assertIn("max. 300", grafik)
        self.assertIn("05.12.2026", grafik)
        ElementTree.fromstring(grafik)

    def test_leeres_fenster_ist_gueltig(self):
        daten = w.sammeln(fixture([[]]), JETZT)
        self.assertEqual(daten[1], 0)
        self.assertIn("0 EREIGNISSE", w.svg(daten, JETZT))

    def test_nicht_oeffentliche_ereignisse_stoppen_abruf(self):
        with self.assertRaises(ValueError):
            w.sammeln(fixture([[event(1, public=False)]]), JETZT)

    def test_keine_publikation_aus_pr_oder_fremdem_repo(self):
        for env in ({**ENV, "GITHUB_EVENT_NAME": "pull_request"},
                    {**ENV, "GITHUB_REF": "refs/heads/dot/profil-modernisierung"},
                    {**ENV, "GITHUB_REPOSITORY": "Fremd/Repo"}):
            with self.assertRaises(ValueError):
                w.publizieren(b"neu", lambda *a, **k: self.fail("Kein API-Aufruf erlaubt"), env)

    def test_zeitplan_erkennt_aktuellen_utc_stand(self):
        grafik = w.svg(w.sammeln(fixture([[]]), JETZT), JETZT)
        pfad = Mock(spec=Path)
        pfad.read_bytes.side_effect = FileNotFoundError
        self.assertFalse(w.ist_aktuell(pfad, JETZT))
        pfad.read_bytes.side_effect = None
        pfad.read_bytes.return_value = grafik.encode()
        self.assertTrue(w.ist_aktuell(pfad, JETZT))
        self.assertFalse(w.ist_aktuell(pfad, JETZT + timedelta(days=1)))
        pfad.read_bytes.return_value = "unvollständig".encode()
        self.assertFalse(w.ist_aktuell(pfad, JETZT))

    def test_vier_kuratierte_projekte_einschliesslich_b_studio(self):
        daten = w.sammeln(fixture([[]]), JETZT)
        self.assertIn("Maiks B-Studio", daten[3])
        grafik = w.svg(daten, JETZT)
        self.assertIn("STERNE · 4 PROJEKTE", grafik)
        self.assertIn("Maiks B-Studio", grafik)
        ElementTree.fromstring(grafik)

    def test_aktualisierung_nur_der_karte_mit_datei_sha(self):
        alt = w.svg(w.sammeln(fixture([[]]), JETZT), JETZT).encode()
        neu = w.svg(w.sammeln(fixture([[event(1)]]), JETZT), JETZT).encode()
        calls = []

        def abrufen(path, token=None, aenderung=None):
            calls.append((path, token, aenderung))
            return {"path": w.ZIEL, "encoding": "base64", "type": "file",
                    "content": base64.b64encode(alt).decode(), "sha": "alte-datei"}

        self.assertEqual(w.publizieren(alt, abrufen, ENV), "Karte unverändert.")
        self.assertEqual(len(calls), 1)
        w.publizieren(neu, abrufen, {**ENV, "GITHUB_EVENT_NAME": "push"})
        path, token, aenderung = calls[-1]
        self.assertEqual(path, f"/repos/{w.REPO}/contents/{w.ZIEL}")
        self.assertEqual(aenderung["branch"], "main")
        self.assertEqual(aenderung["sha"], "alte-datei")
        self.assertEqual(base64.b64decode(aenderung["content"]), neu)
        self.assertEqual(token, "synthetisch")



    def test_schedule_doppelstart_gewinnt_keine_zweite_publikation(self):
        alt = w.svg(w.sammeln(fixture([[]]), JETZT), JETZT).encode()
        kandidat = w.svg(w.sammeln(fixture([[event(1)]]), JETZT), JETZT).encode()
        def abrufen(path, token=None, aenderung=None):
            self.assertIsNone(aenderung)
            return {"path": w.ZIEL, "encoding": "base64", "type": "file",
                    "content": base64.b64encode(alt).decode(), "sha": "remote"}
        self.assertIn("bereits", w.publizieren(kandidat, abrufen, ENV))
        self.assertIn("bereits", w.publizieren(
            w.svg(w.sammeln(fixture([[]]), JETZT), JETZT - timedelta(days=1)).encode(),
            abrufen, {**ENV, "GITHUB_EVENT_NAME": "workflow_dispatch"}))

    def test_ungueltige_svg_stoppt_vor_zugriff(self):
        grafik = w.svg(w.sammeln(fixture([[]]), JETZT), JETZT)
        for inhalt in (b"<svg/>", grafik.replace("</svg>", "<script /></svg>").encode(),
                       grafik.replace('class="label"', 'onclick="aktiv()"', 1).encode(),
                       b'<!DOCTYPE svg>' + grafik.encode()):
            with self.assertRaises((ValueError, ElementTree.ParseError)):
                w.publizieren(inhalt, lambda *a, **k: self.fail("Kein API-Aufruf erlaubt"), ENV)

    def test_get_retry_nur_bei_voruebergehendem_fehler(self):
        antwort = io.BytesIO(b'{"ok": true}')
        with patch.object(w, "build_opener") as factory:
            opener = factory.return_value
            opener.open.side_effect = [URLError("synthetisch"), HTTPError("", 503, "", {}, None), antwort]
            pausen = []
            self.assertEqual(w.github("/beispiel", warten=pausen.append), {"ok": True})
            self.assertEqual(pausen, [2, 5])
            self.assertEqual(opener.open.call_count, 3)

    def test_rate_limit_respektiert_reset_und_warteobergrenze(self):
        limit = HTTPError("", 403, "rate limit exceeded",
                          {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "103"}, None)
        self.assertEqual(w.wartezeit(limit, 2, lambda: 100), 4)
        self.assertIsNone(w.wartezeit(limit, 2, lambda: 80))
        self.assertIsNone(w.wartezeit(HTTPError("", 403, "Forbidden", {}, None), 2, lambda: 0))
        self.assertEqual(w.wartezeit(HTTPError("", 429, "", {"Retry-After": "9"}, None), 2, lambda: 0), 9)

    def test_generator_verwendet_nur_zugewiesenes_lesetoken(self):
        with (patch.object(sys, "argv", ["werkbank.py"]),
              patch.dict(w.os.environ, {"WERKBANK_LESEN_TOKEN": "nur-lesen", "GH_TOKEN": "nur-schreiben"})):
            with patch.object(w, "github") as fake, patch.object(w, "sammeln") as sammeln:
                sammeln.side_effect = lambda abrufen, _: abrufen(f"/users/{w.LOGIN}")
                with patch.object(w, "svg", side_effect=ValueError("Stopp vor lokaler Ausgabe")):
                    with self.assertRaisesRegex(ValueError, "Stopp vor lokaler Ausgabe"):
                        w.main()
                fake.assert_called_once_with(f"/users/{w.LOGIN}", token="nur-lesen")

    def test_schreibfehler_wird_nicht_wiederholt(self):
        with patch.object(w, "build_opener") as factory:
            factory.return_value.open.side_effect = URLError("synthetisch")
            with self.assertRaises(URLError):
                w.github("/beispiel", token="synthetisch", aenderung={},
                         warten=lambda _: self.fail("Kein PUT-Retry erlaubt"))
            self.assertEqual(factory.return_value.open.call_count, 1)

    def test_berlin_zeitplan_bleibt_auch_an_den_zeitwechseln_im_utc_tag(self):
        zone = ZoneInfo("Europe/Berlin")
        for (monat, tag), stunde in (((3, 29), 1), ((10, 25), 2), ((12, 17), 2)):
            lokal = datetime(2026, monat, tag, 3, 7, tzinfo=zone)
            utc = lokal.astimezone(timezone.utc)
            self.assertEqual((utc.date(), utc.hour, utc.minute), (lokal.date(), stunde, 7))

if __name__ == "__main__":
    unittest.main()
