"""Database resilience: B-08 migration race, B-09 doctor must not repair, B-10
recovery keeps the -wal."""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

import anime_sh.infra.db.database as mod
from anime_sh.infra.db.database import Database, DatabaseCorrupt


@pytest.fixture
def migrations(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(mod, "_MIGRATIONS_ROOT", tmp_path)
    d = tmp_path / "migs"
    d.mkdir()
    (d / "0001_initial.sql").write_text(
        "CREATE TABLE anime (id INTEGER PRIMARY KEY);\n", encoding="utf-8"
    )
    (d / "0002_col.sql").write_text(
        "ALTER TABLE anime ADD COLUMN next_airing_episode INTEGER;\n", encoding="utf-8"
    )
    return d


def _make_corrupt(path: Path) -> None:
    """A database whose pages are garbage past the header, plus a live -wal."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE t (a INTEGER PRIMARY KEY, b TEXT)")
    con.executemany("INSERT INTO t (b) VALUES (?)", [("x" * 200,)] * 200)
    con.commit()
    con.close()
    raw = bytearray(path.read_bytes())
    for i in range(4096, len(raw), 7):
        raw[i] = 0xAB
    path.write_bytes(bytes(raw))


# --- B-08 -------------------------------------------------------------------
async def test_a_second_process_that_lost_the_race_skips_the_migration(
    migrations, tmp_path, monkeypatch
):
    """Both processes read "0002 pending"; one commits; the other must not rerun.

    Simulated by making the loser's pre-transaction snapshot stale: the version
    row is already there when it reaches ``BEGIN IMMEDIATE``, exactly as if the
    winner had committed between the loser's snapshot and its first ALTER.
    """
    path = tmp_path / "anime.db"
    winner = Database(path, migrations_dir="migs")
    await winner.connect()
    await winner.close()

    loser = Database(path, migrations_dir="migs")
    real = Database._applied
    calls = {"n": 0}

    async def stale_first(self, conn):
        calls["n"] += 1
        if calls["n"] == 1:
            return {1}  # the loser's snapshot predates the winner's commit
        return await real(self, conn)

    monkeypatch.setattr(Database, "_applied", stale_first)

    await loser.connect()  # would raise "duplicate column name" without the re-check
    try:
        assert await loser.schema_version() == 2
    finally:
        await loser.close()


async def test_concurrent_first_opens_from_two_databases_both_succeed(
    migrations, tmp_path
):
    path = tmp_path / "anime.db"
    dbs = [Database(path, migrations_dir="migs") for _ in range(4)]
    try:
        await asyncio.gather(*(d.connect() for d in dbs))
        assert {await d.schema_version() for d in dbs} == {2}
    finally:
        for d in dbs:
            await d.close()


# --- B-09 -------------------------------------------------------------------
async def test_doctor_style_open_reports_corruption_and_leaves_the_file(
    migrations, tmp_path
):
    path = tmp_path / "anime.db"
    _make_corrupt(path)
    before = path.read_bytes()

    db = Database(path, migrations_dir="migs", recover=False)
    with pytest.raises(DatabaseCorrupt):
        await db.connect()
    await db.close()

    assert path.read_bytes() == before, "diagnostics must not rewrite the file"
    assert [p.name for p in tmp_path.glob("*.corrupt*")] == []


async def test_doctor_database_check_is_not_ok_for_a_corrupt_file(
    migrations, tmp_path, monkeypatch
):
    from anime_sh.cli import doctor

    user = tmp_path / "anime.db"
    _make_corrupt(user)
    monkeypatch.setattr(doctor, "user_db_path", lambda: user, raising=False)
    monkeypatch.setattr(
        doctor, "cache_db_path", lambda: tmp_path / "cache.db", raising=False
    )

    check = await doctor._check_databases()

    assert not check.ok
    assert "corrupt" in check.detail


# --- B-10 -------------------------------------------------------------------
def test_set_aside_moves_the_wal_next_to_the_backup(tmp_path):
    db = tmp_path / "anime.db"
    db.write_bytes(b"garbage")
    Path(str(db) + "-wal").write_bytes(b"newest watch progress")
    Path(str(db) + "-shm").write_bytes(b"index")

    mod._set_aside_corrupt(db)

    # glob order is filesystem order (alphabetical on NTFS, arbitrary on ext4/APFS),
    # and "anime.db.corrupt-*" also matches the -wal/-journal side files.
    (kept,) = [
        p
        for p in tmp_path.glob("anime.db.corrupt-*")
        if not p.name.endswith(("-wal", "-journal", "-shm"))
    ]
    kept_wal = Path(str(kept) + "-wal")
    assert kept_wal.read_bytes() == b"newest watch progress"
    assert not Path(str(db) + "-wal").exists()
    assert not Path(str(db) + "-shm").exists()


async def test_recovering_a_corrupt_database_keeps_its_wal(migrations, tmp_path):
    path = tmp_path / "anime.db"
    _make_corrupt(path)
    wal = Path(str(path) + "-wal")
    wal.write_bytes(b"unflushed rows")

    db = Database(path, migrations_dir="migs")
    await db.connect()
    await db.close()

    kept = [
        p for p in tmp_path.glob("anime.db.corrupt-*") if not p.name.endswith("-wal")
    ]
    assert len(kept) == 1
    assert Path(str(kept[0]) + "-wal").read_bytes() == b"unflushed rows"
