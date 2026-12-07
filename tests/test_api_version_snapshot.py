"""Version snapshots preserve complete API rows and never replace older tables."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import api_version_snapshot as snapshot


class VersionSnapshotTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = self.root / 'api-support.sqlite3'
        self.version = self.root / 'version.txt'
        self.state = self.root / 'api-version-state.json'
        self.version.write_text('2.16.0a0\n', encoding='utf-8')
        self.rows = [('old', '2.9', '支持', None), ('alias', '2.14', '支持', 'old'),
                     ('deleted', '2.15', 'API删除，待下线', None),
                     ('current', '2.16', None, None), ('next', '2.17', '未提供', None)]
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute('CREATE TABLE "API支持数据" ("API名称" TEXT NOT NULL PRIMARY KEY,'
                         '"api首次出现版本" TEXT,"是否支持" TEXT,"API真正名字" TEXT CHECK("API真正名字" IS NULL OR length("API真正名字")>0))')
            conn.executemany('INSERT INTO "API支持数据" VALUES (?,?,?,?)', self.rows)

    def check(self, **kwargs):
        return snapshot.check_version(self.database, self.version, **kwargs)

    def table_rows(self, table):
        with closing(sqlite3.connect(self.database)) as conn, conn:
            return conn.execute(f'SELECT * FROM "{table}" ORDER BY "API名称"').fetchall()

    def test_first_observation_and_unchanged_version_do_not_create_tables(self):
        self.assertIsNone(self.check()['table'])
        original = self.state.read_bytes()
        self.assertFalse(self.check()['version_changed'])
        self.assertEqual(self.state.read_bytes(), original)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], 1)

    def test_switch_copies_inclusive_numeric_cutoff_and_all_values(self):
        self.check()
        self.version.write_text('2.17.0a0\n', encoding='utf-8')
        result = self.check()
        self.assertEqual((result['table'], result['rows'], result['created']), ('API支持数据_2.16', 4, True))
        self.assertEqual(self.table_rows(result['table']), sorted(self.rows[:4]))
        self.assertEqual(self.table_rows('API支持数据'), sorted(self.rows))
        self.assertEqual(json.loads(self.state.read_text(encoding='utf-8'))['version'], '2.17.0a0')
        self.assertIsNone(self.check()['table'])

    def test_backfill_is_idempotent_and_existing_table_is_not_overwritten(self):
        self.version.write_text('2.17.0a0', encoding='utf-8')
        self.assertEqual(self.check(snapshot_version='2.16')['rows'], 4)
        with closing(sqlite3.connect(self.database)) as conn, conn:
            conn.execute('UPDATE "API支持数据" SET "是否支持"=\'不支持\'')
        self.assertFalse(self.check(snapshot_version='2.16')['created'])
        self.assertEqual(self.table_rows('API支持数据_2.16'), sorted(self.rows[:4]))

    def test_schema_constraints_and_primary_key_are_preserved(self):
        self.check(snapshot_version='2.16')
        with closing(sqlite3.connect(self.database)) as conn, conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute('INSERT INTO "API支持数据_2.16" VALUES (?,?,?,?)', self.rows[0])
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute('INSERT INTO "API支持数据_2.16" VALUES (?,?,?,?)', ('invalid', '2.16', None, ''))

    def test_same_release_version_change_updates_baseline_only(self):
        self.check()
        self.version.write_text('2.16.0a1', encoding='utf-8')
        result = self.check()
        self.assertTrue(result['version_changed'])
        self.assertIsNone(result['table'])

    def test_missing_or_invalid_first_seen_does_not_drop_rows_or_advance_state(self):
        self.check()
        before = self.state.read_bytes()
        self.version.write_text('2.17.0a0', encoding='utf-8')
        for bad in [None, '', 'unknown']:
            with self.subTest(version=bad):
                with closing(sqlite3.connect(self.database)) as conn, conn:
                    conn.execute('UPDATE "API支持数据" SET "api首次出现版本"=? WHERE "API名称"=\'old\'', (bad,))
                with self.assertRaises(ValueError):
                    self.check()
                self.assertEqual(self.state.read_bytes(), before)
                with closing(sqlite3.connect(self.database)) as conn, conn:
                    self.assertIsNone(conn.execute("SELECT name FROM sqlite_master WHERE name='API支持数据_2.16'").fetchone())

    def test_database_commit_precedes_state_update_and_failed_write_can_retry(self):
        self.check()
        self.version.write_text('2.17.0a0', encoding='utf-8')
        with patch.object(snapshot.os, 'replace', side_effect=OSError('state write failed')):
            with self.assertRaisesRegex(OSError, 'state write failed'):
                self.check()
        self.assertEqual(len(self.table_rows('API支持数据_2.16')), 4)
        result = self.check()
        self.assertFalse(result['created'])
        self.assertEqual(result['current_version'], '2.17.0a0')

    def test_missing_or_invalid_source_and_future_backfill_leave_database_intact(self):
        before = self.database.read_bytes()
        for value in ['', 'main', '2.17; DROP TABLE']:
            self.version.write_text(value, encoding='utf-8')
            with self.assertRaises(ValueError):
                self.check()
        self.version.unlink()
        with self.assertRaises(FileNotFoundError):
            self.check()
        self.version.write_text('2.16.0a0', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.check(snapshot_version='2.17')
        self.assertEqual(self.database.read_bytes(), before)
        self.assertFalse(self.state.exists())


if __name__ == '__main__':
    unittest.main()
