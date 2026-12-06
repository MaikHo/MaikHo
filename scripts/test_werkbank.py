import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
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
        with TemporaryDirectory() as tmp:
            pfad = Path(tmp) / "karte.svg"
            self.assertFalse(w.ist_aktuell(pfad, JETZT))
            pfad.write_text(grafik, encoding="utf-8")
            self.assertTrue(w.ist_aktuell(pfad, JETZT))
            self.assertFalse(w.ist_aktuell(pfad, JETZT + timedelta(days=1)))
            pfad.write_text("unvollständig", encoding="utf-8")
            self.assertFalse(w.ist_aktuell(pfad, JETZT))

    def test_vier_kuratierte_projekte_einschliesslich_b_studio(self):
        daten = w.sammeln(fixture([[]]), JETZT)
        self.assertIn("Maiks B-Studio", daten[3])
        grafik = w.svg(daten, JETZT)
        self.assertIn("STERNE · 4 PROJEKTE", grafik)
        self.assertIn("Maiks B-Studio", grafik)
        ElementTree.fromstring(grafik)

    def test_aktualisierung_nur_der_karte_mit_datei_sha(self):
        calls = []

        def abrufen(path, token=None, aenderung=None):
            calls.append((path, token, aenderung))
            return {"path": w.ZIEL, "encoding": "base64", "type": "file",
                    "content": base64.b64encode(b"alt").decode(), "sha": "alte-datei"}

        self.assertEqual(w.publizieren(b"alt", abrufen, ENV), "Karte unverändert.")
        self.assertEqual(len(calls), 1)
        w.publizieren(b"neu", abrufen, {**ENV, "GITHUB_EVENT_NAME": "push"})
        path, token, aenderung = calls[-1]
        self.assertEqual(path, f"/repos/{w.REPO}/contents/{w.ZIEL}")
        self.assertEqual(aenderung["branch"], "main")
        self.assertEqual(aenderung["sha"], "alte-datei")
        self.assertEqual(base64.b64decode(aenderung["content"]), b"neu")
        self.assertEqual(token, "synthetisch")


if __name__ == "__main__":
    unittest.main()
