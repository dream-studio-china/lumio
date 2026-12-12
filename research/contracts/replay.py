"""TEST-49: offline catalog replay against synthetic authoritative snapshots."""
import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker

SCHEMA = Path(__file__).resolve().parents[2] / "docs/04-design/contracts/events.schema.json"
VALIDATOR = Draft202012Validator(json.loads(SCHEMA.read_text()), format_checker=FormatChecker())


class CatalogReplay(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "probe.db"
        self.open_db()
        self.db.executescript("""
            CREATE TABLE authority(video TEXT PRIMARY KEY, generation INTEGER, live INTEGER);
            CREATE TABLE outbox(id TEXT PRIMARY KEY, body TEXT);
            CREATE TABLE inbox(consumer TEXT, id TEXT, PRIMARY KEY(consumer, id));
            CREATE TABLE projection(video TEXT PRIMARY KEY, generation INTEGER, live INTEGER);
            CREATE TABLE quarantine(reason TEXT);
        """)
        self.video = str(uuid4())

    def open_db(self):
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)

    def commit(self, generation, sequence, live):
        payload = {"generation": generation}
        if live:
            payload.update(revision_id=str(uuid4()), release_id=str(uuid4()))
        event = dict(event_id=str(uuid4()), aggregate_id=self.video, aggregate_kind="video",
                     event_type="VideoPublished" if live else "VideoWithdrawn",
                     schema_version=1, occurred_at="2026-12-12T00:00:00Z",
                     correlation_id=str(uuid4()), aggregate_version=generation + 10,
                     sequence=sequence, payload=payload)
        VALIDATOR.validate(event)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO authority VALUES (?,?,?)",
                            (self.video, generation, live))
            self.db.execute("INSERT INTO outbox VALUES (?,?)",
                            (event["event_id"], json.dumps(event)))
        return event

    def deliver(self, event, interrupt=False):
        with self.db:
            if not VALIDATOR.is_valid(event) or event.get("aggregate_kind") != "video":
                self.db.execute("INSERT INTO quarantine VALUES ('invalid catalog event')")
                return "quarantine"
            identity = ("catalog", event["event_id"])
            if not self.db.execute("INSERT OR IGNORE INTO inbox VALUES (?,?)", identity).rowcount:
                return "duplicate"
            # Reload even on contiguous delivery. A filtered stream may omit
            # events and the authoritative generation may already be newer.
            video = event["aggregate_id"]
            current = self.db.execute("SELECT generation,live FROM authority WHERE video=?",
                                      (video,)).fetchone()
            if current is None or current[0] < event["payload"]["generation"]:
                raise LookupError("authority unavailable or behind")
            self.db.execute("""
                INSERT INTO projection VALUES (?,?,?)
                ON CONFLICT(video) DO UPDATE SET generation=excluded.generation, live=excluded.live
                WHERE excluded.generation > projection.generation
            """, (video, *current))
            if interrupt:
                raise RuntimeError("simulated failure before commit")
            return "reconciled"

    def state(self, expected, count):
        self.assertEqual(self.db.execute("SELECT generation,live FROM projection").fetchall(), expected)
        self.assertEqual(self.db.execute("SELECT count(*) FROM inbox").fetchone(), (count,))

    def test_gap_and_late_publication(self):
        first = self.commit(1, 1, True)
        self.assertEqual(self.deliver(first), "reconciled")
        self.state([(1, 1)], 1)
        late = self.commit(2, 2, True)
        withdrawn = self.commit(3, 3, False)
        self.assertEqual(self.deliver(withdrawn), "reconciled")
        self.state([(3, 0)], 2)
        self.assertEqual(self.deliver(late), "reconciled")
        self.assertEqual(self.deliver(withdrawn), "duplicate")
        self.state([(3, 0)], 3)

    def test_withdrawal_precedes_notification(self):
        late = self.commit(1, 1, True)
        self.commit(2, 2, False)
        self.assertEqual(self.deliver(late), "reconciled")
        self.state([(2, 0)], 1)

    def test_retry_after_reopen(self):
        event = self.commit(1, 1, True)
        with self.assertRaises(RuntimeError):
            self.deliver(event, interrupt=True)
        self.db.close()
        self.open_db()
        self.state([], 0)
        saved = json.loads(self.db.execute("SELECT body FROM outbox").fetchone()[0])
        self.assertEqual(self.deliver(saved), "reconciled")
        self.assertEqual(self.deliver(saved), "duplicate")
        self.state([(1, 1)], 1)

    def test_unknown_version_and_invalid_payload(self):
        valid = self.commit(1, 1, True)
        for invalid in (dict(valid, schema_version=2), dict(valid, payload={})):
            self.assertEqual(self.deliver(invalid), "quarantine")
        self.assertEqual(self.db.execute("SELECT count(*) FROM quarantine").fetchone(), (2,))
        self.state([], 0)
        self.assertEqual(self.deliver(valid), "reconciled")
        self.state([(1, 1)], 1)

    def test_authority_behind(self):
        event = self.commit(1, 1, True)
        with self.assertRaises(LookupError):
            self.deliver(dict(event, payload=dict(event["payload"], generation=2)))
        self.state([], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
