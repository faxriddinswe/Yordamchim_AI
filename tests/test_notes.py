from __future__ import annotations

import logging
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from app.core.clock import FixedClock
from app.core.db import Base, create_engine, create_session_factory
from app.core.errors import DatabaseError, ValidationFailed
from app.core.migrate import alembic_config
from app.core.repositories import UserRepository
from app.core.wipe import WipeRegistry
from app.modules.notes.repository import NotesRepository
from app.modules.notes.service import NotesService
from app.modules.notes.text import (
    build_fts_query,
    extract_note_text,
    extract_tags,
    normalize_tag,
    normalize_text,
    split_query,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

_FTS_DDL = [
    "CREATE VIRTUAL TABLE notes_fts USING fts5(search_text, content='notes', content_rowid='id',"
    " tokenize='unicode61 remove_diacritics 2')",
    "CREATE TRIGGER notes_fts_ai AFTER INSERT ON notes BEGIN INSERT INTO notes_fts(rowid,"
    " search_text) VALUES (new.id, new.search_text); END",
    "CREATE TRIGGER notes_fts_ad AFTER DELETE ON notes BEGIN INSERT INTO notes_fts(notes_fts,"
    " rowid, search_text) VALUES ('delete', old.id, old.search_text); END",
    "CREATE TRIGGER notes_fts_au AFTER UPDATE ON notes BEGIN INSERT INTO notes_fts(notes_fts,"
    " rowid, search_text) VALUES ('delete', old.id, old.search_text); INSERT INTO"
    " notes_fts(rowid, search_text) VALUES (new.id, new.search_text); END",
]


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    """conftest.engine + FTS5 (migratsiyadagi DDL nusxasi; migratsiya testi alohida)."""
    eng = create_engine(f"sqlite+aiosqlite:///{tmp_path}/db/notes.db")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        for ddl in _FTS_DDL:
            await conn.execute(text(ddl))
    yield eng
    await eng.dispose()


@pytest.fixture
async def svc(session_factory: async_sessionmaker[AsyncSession], clock: FixedClock) -> NotesService:
    async with session_factory() as s, s.begin():
        await UserRepository(s, clock).ensure(1, tz="Asia/Tashkent", locale="uz")
        await UserRepository(s, clock).ensure(2, tz="Asia/Tashkent", locale="uz")
    return NotesService(session_factory, clock)


# ---- sof funksiyalar
@pytest.mark.parametrize(
    ("msg", "want"),
    [
        ("Saqla: sut olish", "sut olish"),
        ("  saqla:sut", "sut"),
        ("SAQLA : ko'p qatorli\nmatn", "ko'p qatorli\nmatn"),
        ("Сақла: ўзбекча", "ўзбекча"),
        ("Сохрани: пароль от wifi", "пароль от wifi"),
        ("save: x", "x"),
        ("saqla sut", None),  # ikki nuqta majburiy
        ("saqlab qo'y: x", None),
        ("Saqla:", None),
        ("Saqla:   ", None),
        ("salom", None),
    ],
)
def test_extract_note_text(msg: str, want: str | None) -> None:
    assert extract_note_text(msg) == want


def test_normalize_apostrophes() -> None:
    variants = ["o'zbek", "oʻzbek", "o’zbek", "o‘zbek", "oʼzbek", "o`zbek", "OZBEK"]
    assert {normalize_text(v) for v in variants} == {"ozbek"}


def test_tags() -> None:
    assert extract_tags("bu #Ish va #ish, #Uy# x", ("Extra", "#ish")) == ["ish", "uy", "extra"]
    assert extract_tags("a#b") == []
    assert len(extract_tags(" ".join(f"#t{i}" for i in range(30)))) == 10
    assert normalize_tag("###") is None
    assert normalize_tag("#O'z") == "oz"


def test_split_and_build_query() -> None:
    assert split_query('bor "OR" * NEAR(a b) col:x -y #Ish') == (
        ["bor", "or", "near", "a", "b", "col", "x", "y"],
        ["ish"],
    )
    assert build_fts_query(["a", "b"]) == '"a" "b"*'
    assert build_fts_query([]) == ""
    assert build_fts_query(['x"y']) == '"x""y"*'
    words, _ = split_query(" ".join(["w"] * 30))
    assert len(words) == 8


# ---- servis
async def test_save_and_search_latin_cyrillic_apostrophe(svc: NotesService) -> None:
    n1 = await svc.save(1, "O'zbekiston poytaxti Toshkent #geo")
    await svc.save(1, "Ўзбекистон пойтахти Тошкент")
    await svc.save(1, "Café menu: crème brûlée")
    await svc.save(1, "g‘alla narxi 5000")

    assert [n.id for n in await svc.search(1, "ozbekiston")] == [n1.id]
    assert [n.id for n in await svc.search(1, "O‘zbekiston")] == [n1.id]  # boshqa apostrof
    assert [n.id for n in await svc.search(1, "o'zbek")] == [n1.id]  # prefiks
    assert len(await svc.search(1, "пойтахти")) == 1
    assert len(await svc.search(1, "ТОШКЕНТ")) == 1
    assert len(await svc.search(1, "toshkent")) == 1
    assert len(await svc.search(1, "cafe creme brulee")) == 1  # diakritik
    assert len(await svc.search(1, "galla")) == 1
    assert await svc.search(1, "yo'q-narsa") == []


async def test_search_isolated_per_user_and_tags(svc: NotesService) -> None:
    await svc.save(1, "bozor #uy narx")
    await svc.save(1, "bozor #ish narx")
    await svc.save(2, "bozor boshqa user")
    assert len(await svc.search(1, "bozor")) == 2
    assert len(await svc.search(2, "bozor")) == 1
    assert len(await svc.search(1, "bozor #uy")) == 1
    assert len(await svc.search(1, "bozor", tag="ISH")) == 1
    assert len(await svc.search(1, "#ish")) == 1  # faqat teg
    assert await svc.search(1, "   ") == []
    assert await svc.search(1, "#") == []
    assert await svc.tags(1) == [("ish", 1), ("uy", 1)]


@pytest.mark.parametrize(
    "q",
    [
        '"',
        '""',
        "a OR b",
        "NOT a",
        "a AND",
        "*",
        "a*",
        "NEAR(a b, 2)",
        "body:x",
        "search_text:x",
        "-a",
        "(",
        ")",
        "a b)",
        "^a",
        "{x}",
        "\\",
        "'; DROP TABLE notes; --",
        '" OR 1=1 --',
        "a\x00b",
    ],
)
async def test_fts_injection_is_inert(svc: NotesService, q: str) -> None:
    await svc.save(1, "bor a b narsa")
    await svc.save(2, "x")
    res = await svc.search(1, q)  # xato ko'tarmasligi shart
    assert all(n.body == "bor a b narsa" for n in res)
    assert len(await svc.list_recent(1)) == 1  # jadval butun
    assert len(await svc.list_recent(2)) == 1


async def test_operators_are_literal(svc: NotesService) -> None:
    await svc.save(1, "olma")
    await svc.save(1, "nok")
    # "olma OR nok" operator emas: AND (uchala so'z) -> hech narsa
    assert await svc.search(1, "olma OR nok") == []


async def test_list_get_delete(svc: NotesService, clock: FixedClock) -> None:
    a = await svc.save(1, "bir #x")
    b = await svc.save(1, "ikki")
    assert [n.id for n in await svc.list_recent(1)] == [b.id, a.id]
    assert [n.id for n in await svc.list_recent(1, limit=1, offset=1)] == [a.id]
    assert [n.id for n in await svc.list_recent(1, tag="x")] == [a.id]
    got = await svc.get(1, a.id)
    assert got is not None
    assert got.tags == ("x",)
    assert got.created_at == clock.now_utc()
    assert await svc.get(2, a.id) is None
    assert await svc.delete(2, a.id) is False  # begona user o'chira olmaydi
    assert await svc.delete(1, a.id) is True
    assert await svc.delete(1, a.id) is False
    assert await svc.search(1, "bir") == []  # FTS ham tozalangan
    assert await svc.get(1, a.id) is None


async def test_save_validation_and_from_message(svc: NotesService) -> None:
    with pytest.raises(ValidationFailed):
        await svc.save(1, "   ")
    with pytest.raises(ValidationFailed):
        await svc.save(1, "x" * 4001)
    assert await svc.save_from_message(1, "salom") is None
    n = await svc.save_from_message(1, "Saqla: wifi paroli #uy")
    assert n is not None
    assert n.body == "wifi paroli #uy"
    assert n.tags == ("uy",)
    assert await svc.list_recent(1, limit=0) != []  # limit 1 ga keltiriladi


async def test_delete_all_and_wipe_registry(svc: NotesService) -> None:
    for i in range(3):
        await svc.save(1, f"qayd {i} #t")
    await svc.save(2, "qayd boshqa")
    reg = WipeRegistry()
    svc.register_wipe(reg)
    report = await reg.wipe(1)
    assert report.ok
    assert report.deleted == {"notes": 3}
    assert await svc.search(1, "qayd") == []
    assert await svc.tags(1) == []
    assert len(await svc.search(2, "qayd")) == 1
    assert (await reg.wipe(1, only=["notes"])).deleted == {"notes": 0}  # idempotent


async def test_update_trigger_keeps_fts_in_sync(
    svc: NotesService, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    n = await svc.save(1, "eski matn")
    async with session_factory() as s, s.begin():
        await s.execute(
            text("UPDATE notes SET body='yangi', search_text='yangi' WHERE id=:i"), {"i": n.id}
        )
    assert await svc.search(1, "eski") == []
    assert len(await svc.search(1, "yangi")) == 1


async def test_logs_have_no_note_content(
    svc: NotesService, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    n = await svc.save(1, "MAXFIY-MATN-123 #maxfiyteg")
    await svc.search(1, "MAXFIY-MATN-123")
    await svc.delete(1, n.id)
    await svc.delete_all(1)
    dump = " ".join(r.getMessage() + repr(r.__dict__) for r in caplog.records)
    assert "MAXFIY" not in dump.upper()


async def test_postgres_search_not_supported() -> None:
    class _Bind:
        class dialect:
            name = "postgresql"

    class _S:
        def get_bind(self) -> _Bind:
            return _Bind()

    with pytest.raises(DatabaseError):
        await NotesRepository(_S()).search(1, '"a"', limit=1)  # type: ignore[arg-type]


# ---- wipe registry
async def test_wipe_registry_behaviour() -> None:
    reg = WipeRegistry()
    calls: list[int] = []

    async def good(uid: int) -> int:
        calls.append(uid)
        return 5

    async def bad(uid: int) -> int:
        raise RuntimeError("maxfiy-sabab")

    reg.register("b_good", good)
    reg.register("a_bad", bad)
    assert reg.names == ["a_bad", "b_good"]
    with pytest.raises(ValidationFailed):
        reg.register("b_good", good)
    with pytest.raises(ValidationFailed):
        reg.register("", good)
    with pytest.raises(ValidationFailed):
        await reg.wipe(1, only=["yo'q"])
    rep = await reg.wipe(7)
    assert not rep.ok
    assert rep.deleted == {"b_good": 5}
    assert rep.failed == {"a_bad": "RuntimeError"}  # faqat tur, matn emas
    assert calls == [7]


# ---- migratsiya
def test_migration_fts_objects(tmp_path: Path) -> None:
    db = tmp_path / "n.db"
    cfg = alembic_config(f"sqlite+aiosqlite:///{db}")
    command.upgrade(cfg, "head")
    con = sqlite3.connect(db)
    try:
        names = {r[0] for r in con.execute("select name from sqlite_master")}
        assert {
            "notes",
            "note_tags",
            "notes_fts",
            "notes_fts_ai",
            "notes_fts_ad",
            "notes_fts_au",
        } <= names
    finally:
        con.close()
    command.check(cfg)
    command.downgrade(cfg, "base")
    con = sqlite3.connect(db)
    try:
        left = {r[0] for r in con.execute("select name from sqlite_master")}
    finally:
        con.close()
    assert not {n for n in left if n.startswith("notes")}


async def test_wipe_llm_cache_registration(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession], clock: FixedClock
) -> None:
    from datetime import timedelta

    from app.llm.cache import LLMCacheStore

    store = LLMCacheStore(session_factory, clock, timedelta(days=1))
    await store.put("k" * 64, task="t", prompt_version="v", model="m", response={"a": 1})
    reg = WipeRegistry()

    async def _wipe_cache(_uid: int) -> int:
        return await store.clear()

    reg.register("llm_cache", _wipe_cache)
    assert (await reg.wipe(1)).deleted == {"llm_cache": 1}
    assert await store.get("k" * 64) is None
    assert create_session_factory(engine) is not None


# ---- P2-M1: o'chirilgan qayd matni DB faylida qolmasligi
def _all_db_bytes(path: Path) -> bytes:
    data = b""
    for suffix in ("", "-wal", "-shm"):
        f = Path(f"{path}{suffix}")
        if f.exists():
            data += f.read_bytes()
    return data


async def test_secure_delete_pragma_forced(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        assert (await conn.execute(text("PRAGMA secure_delete"))).scalar() == 1


@pytest.mark.parametrize("mode", ["delete_all", "delete_one"])
async def test_deleted_note_text_not_left_in_db_file(
    svc: NotesService, engine: AsyncEngine, mode: str
) -> None:
    db_path = Path(str(engine.url.database))
    words = [f"zqxjtoken{i:02d}vwk" for i in range(20)]
    ids = [(await svc.save(1, f"{w} qolgan matn")).id for w in words]
    await svc.save(2, "boshqa foydalanuvchi qaydi")
    assert words[0].encode() in _all_db_bytes(db_path)  # sinov mazmunli: avval fayl ichida bor
    if mode == "delete_all":
        assert await svc.delete_all(1) == 20
    else:
        for i in ids:
            assert await svc.delete(1, i)
    assert await svc.search(1, "zqxjtoken00vwk") == []
    blob = _all_db_bytes(db_path)
    left = [w for w in words if w.encode() in blob]
    assert left == []
    assert len(await svc.search(2, "boshqa")) == 1  # boshqa user qaydi butun
