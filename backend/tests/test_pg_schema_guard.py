"""Schema-31 deployment checks using disposable catalog fixtures only."""

import io
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from app import db_adapter, migrate_pg
from app.database import CURRENT_SCHEMA_VERSION

DSN = "postgresql://localhost/fixture"
TABLES = set(migrate_pg.PG_TABLES)
VERSION = CURRENT_SCHEMA_VERSION


def pool_fixture(tables, versions):
    pool = MagicMock()
    conn = pool.connection.return_value.__enter__.return_value

    def execute(sql, *args):
        cursor = MagicMock()
        if "information_schema.tables" in sql:
            cursor.fetchall.return_value = [{"table_name": t} for t in sorted(tables)]
        elif "SELECT version" in sql:
            cursor.fetchall.return_value = [{"version": v} for v in versions]
        elif not sql.lstrip().startswith(("INSERT INTO", "CREATE TABLE")):
            raise AssertionError(sql)
        return cursor

    conn.execute.side_effect = execute
    return pool


class TestPgSchemaGuard(unittest.TestCase):
    def verify(self, tables, versions):
        pool = pool_fixture(tables, versions)
        with patch.object(db_adapter, "PostgresConnectionPool", return_value=pool):
            result = db_adapter.pg_verify_schema(DSN)
        pool.connection.assert_called_once_with(write=False)
        pool.close.assert_called_once()
        return result

    def test_manifest_matches_postgres_ddl(self):
        ddl = Path(db_adapter.__file__).parent / "models" / "postgres_schema.sql"
        names = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", ddl.read_text("utf-8"))
        self.assertEqual(set(names), TABLES)

    def test_complete_schema_and_extra_table(self):
        self.assertTrue(self.verify(TABLES | {"schema_migrations", "extra"}, [VERSION])["ok"])

    def test_tracking_table_is_required(self):
        self.assertFalse(self.verify(TABLES, [])["ok"])

    def test_every_application_table_is_required(self):
        for table in sorted(TABLES):
            with self.subTest(table=table):
                tables = (TABLES - {table}) | {"schema_migrations", "unrelated"}
                self.assertFalse(self.verify(tables, [VERSION])["ok"])

    def test_reject_empty_old_or_newer_ledger(self):
        for versions in ([], [VERSION - 1], [VERSION, VERSION + 1]):
            with self.subTest(versions=versions):
                self.assertFalse(self.verify(TABLES | {"schema_migrations"}, versions)["ok"])

    def test_incomplete_apply_raises_inside_transaction(self):
        tables = (TABLES - {"workspaces"}) | {"schema_migrations"}
        pool = pool_fixture(tables, [VERSION])
        with patch.object(db_adapter, "PostgresConnectionPool", return_value=pool):
            with self.assertRaisesRegex(RuntimeError, "schema"):
                db_adapter.pg_apply_schema(DSN)
        pool.connection.assert_called_once_with(write=True)
        self.assertIs(pool.connection.return_value.__exit__.call_args.args[0], RuntimeError)
        pool.close.assert_called_once()

    def test_successful_apply(self):
        pool = pool_fixture(TABLES | {"schema_migrations"}, [VERSION])
        with patch.object(db_adapter, "PostgresConnectionPool", return_value=pool):
            self.assertTrue(db_adapter.pg_apply_schema(DSN)["ok"])

    def test_conflicting_actions_cannot_write(self):
        with (
            patch.object(migrate_pg, "pg_apply_schema", return_value={"ok": True}) as apply,
            patch.object(migrate_pg, "pg_verify_schema") as verify,
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as err:
                migrate_pg.main(["--target-dsn", DSN, "--apply-schema", "--verify-schema"])
        self.assertEqual(err.exception.code, 2)
        apply.assert_not_called()
        verify.assert_not_called()

    def test_verify_cli_fails_if_ledger_is_missing(self):
        pool = pool_fixture(TABLES, [])
        with (
            patch.object(db_adapter, "PostgresConnectionPool", return_value=pool),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(migrate_pg.main(["--target-dsn", DSN, "--verify-schema"]), 1)
        pool.connection.assert_called_once_with(write=False)
