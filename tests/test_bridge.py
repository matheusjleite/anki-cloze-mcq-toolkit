"""Integration checks using a synthetic Anki collection, without private decks."""

import importlib.util
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("apkg_bridge", ROOT / "scripts" / "apkg_bridge.py")
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


def synthetic_package(path):
    dbpath = path.parent / "collection.anki2"
    db = sqlite3.connect(dbpath)
    db.execute("create table col (models text, decks text, mod integer, scm integer)")
    db.execute("create table notes (id integer, guid text, mid integer, mod integer, usn integer, tags text, flds text, sfld text, csum integer, flags integer, data text)")
    db.execute("create table cards (id integer, nid integer, did integer, ord integer, mod integer, usn integer, type integer, queue integer, due integer, ivl integer, factor integer, reps integer, lapses integer, left integer, odue integer, odid integer, flags integer, data text)")
    db.execute("create table revlog (id integer)")
    db.execute("create table graves (oid integer)")
    fields = ["Text", "Imagem", "Extra", "Glosario", "Archivo", "Pagina", "Fecha", "Creator"]
    models = {"10": {"id": 10, "type": 1, "flds": [{"name": name} for name in fields]}}
    decks = {"1": {"id": 1, "name": "Synthetic", "mod": 0, "usn": -1}}
    db.execute("insert into col values (?,?,0,0)", (json.dumps(models), json.dumps(decks)))
    values = ["The {{c1::mitochondrion}} produces ATP.", '<img src="diagram.png">', "", "", "", "", "", ""]
    db.execute("insert into notes values (?,?,?,?,?,?,?,?,?,?,?)", (100, "synthetic", 10, 0, -1, " biology ", "\x1f".join(values), "", 0, 0, ""))
    db.execute("insert into cards values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (200, 100, 1, 0, 0, -1, 0, -1, 1, 0, 0, 0, 0, 0, 0, 0, 1, ""))
    db.commit()
    db.close()
    with zipfile.ZipFile(path, "w") as package:
        package.write(dbpath, "collection.anki2")
        package.writestr("media", json.dumps({"0": "diagram.png"}))
        package.writestr("0", b"synthetic-image")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "source.apkg"
        synthetic_package(self.source)
        self.manifest = bridge.inspect(self.source)
        self.mcq = {
            "source_nid": 100, "source_ord": 0, "segment_index": 0,
            "question": "Which organelle produces ATP?",
            "options": ["Mitochondrion", "Golgi apparatus", "Lysosome", "Nucleolus"],
            "correct": "A", "back_extra": "Oxidative phosphorylation produces ATP.",
        }

    def test_inspect_cloze_and_source_card(self):
        self.assertEqual(self.manifest["cloze_segments"], 1)
        self.assertEqual(self.manifest["warnings"], [])
        note = self.manifest["notes"][0]
        self.assertEqual(note["segments"][0]["answer"], "mitochondrion")
        self.assertEqual(note["cards"]["0"], {"suspended": True, "flags": 1, "deck": "Synthetic"})

    def test_build_preserves_media_flag_suspension_and_deck(self):
        target = self.root / "converted.apkg"
        report = bridge.build(self.source, self.manifest, [self.mcq], target)
        self.assertEqual(report["mcq_count"], 1)
        self.assertEqual(report["suspended"], 1)
        self.assertEqual(report["red_flags"], 1)
        self.assertEqual(report["subdecks"], ["Synthetic::MCQ"])
        with zipfile.ZipFile(target) as package:
            self.assertIsNone(package.testzip())
            self.assertEqual(package.read("0"), b"synthetic-image")
            dbpath = self.root / "converted.sqlite"
            dbpath.write_bytes(package.read("collection.anki2"))
        db = sqlite3.connect(dbpath)
        try:
            self.assertEqual(db.execute("pragma integrity_check").fetchone()[0], "ok")
            fields = db.execute("select flds from notes").fetchone()[0].split("\x1f")
            self.assertTrue(fields[6].startswith('<img src="diagram.png"><br><br>'))
            self.assertEqual(db.execute("select queue,flags from cards").fetchone(), (-1, 1))
            self.assertEqual(db.execute("select count(*) from revlog").fetchone()[0], 0)
        finally:
            db.close()

    def test_missing_or_duplicate_options_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Faltam"):
            bridge.build(self.source, self.manifest, [], self.root / "missing.apkg")
        duplicate = {**self.mcq, "options": ["Same", "same", "Lysosome", "Nucleolus"]}
        with self.assertRaisesRegex(ValueError, "inválidas"):
            bridge.build(self.source, self.manifest, [duplicate], self.root / "invalid.apkg")

    def test_input_cannot_be_overwritten(self):
        with self.assertRaisesRegex(ValueError, "diferente"):
            bridge.build(self.source, self.manifest, [self.mcq], self.source)


if __name__ == "__main__":
    unittest.main()
