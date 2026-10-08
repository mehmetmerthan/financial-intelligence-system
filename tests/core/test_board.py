"""The board: registration checks, transactional publishing, delivery order."""
from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy.exc import IntegrityError

from company.core.board import Board
from company.core.clock import NY, FakeClock, load_calendar
from company.core.contracts import Contract
from company.core.department import Department, RunContext
from company.core.message import Message, message_type
from company.services.database.engine import Database
from company.services.database.repositories import Blobs, Runs
from company.services.database.tables import BlobRow
from company.services.finviz.catalog import find_root

T0 = dt.datetime(2026, 10, 5, 8, 5, tzinfo=NY)


@message_type("test.ping")
class Ping(Contract):
    n: int


@message_type("test.pong")
class Pong(Contract):
    n: int


class Echo(Department):
    name = "echo"
    subscribes_to = ("test.ping",)
    publishes = ("test.pong",)

    def __init__(self, log):
        self.log = log

    def handle(self, message, ctx):
        n = message.parsed().n
        self.log.append((self.name, n))
        with ctx.transaction(self.name) as tx:
            Blobs.put(tx.session, f"pong {n}")
            tx.publish(Pong(n=n), subject=str(n))


class Listener(Echo):
    name = "listener"
    publishes = ()

    def handle(self, message, ctx):
        self.log.append((self.name, message.parsed().n))


@pytest.fixture
def ctx(tmp_path):
    db = Database.for_file(tmp_path / "company.db")
    db.create_schema()
    with db.session() as s:
        Runs.create(s, id="r1", kind="daily", trading_date=dt.date(2026, 10, 5), slot=True, started_at=T0)
    yield RunContext(run_id="r1", clock=FakeClock(T0), calendar=load_calendar(find_root()), db=db, board=Board(db))
    db.dispose()


def test_delivery_is_synchronous_in_registration_order_and_persisted(ctx):
    log = []
    ctx.board.register(Echo(log))
    ctx.board.register(Listener(log))
    ping = Message.new(Ping(n=1), author="runtime", run_id="r1", created_at=T0)
    with ctx.transaction("runtime") as tx:
        ctx.board.publish(tx.session, ping)
    assert ctx.board.deliver(ping, ctx) == 2
    assert log == [("echo", 1), ("listener", 1)]
    assert [m.type for m in ctx.board.messages("r1")] == ["test.ping", "test.pong"]
    assert ctx.board.latest("r1", "test.pong").parsed() == Pong(n=1)


def test_a_failed_publish_rolls_back_the_domain_rows_too(ctx):
    log = []
    ctx.board.register(Echo(log))
    ping = Message.new(Ping(n=7), author="runtime", run_id="r1", created_at=T0)
    ctx.board.deliver(ping, ctx)
    with pytest.raises(IntegrityError):                   # second pong with the same (run, type, subject)
        with ctx.transaction("echo") as tx:
            Blobs.put(tx.session, "written in the failed transaction")
            tx.publish(Pong(n=7), subject="7")
    with ctx.db.session() as s:
        assert [r.text for r in s.query(BlobRow)] == ["pong 7"]


def test_registration_and_publishing_rules(ctx):
    log = []
    ctx.board.register(Echo(log))
    with pytest.raises(ValueError, match="registered twice"):
        ctx.board.register(Echo(log))

    class Unknown(Echo):
        name = "unknown"
        subscribes_to = ("test.never_registered",)

    with pytest.raises(ValueError, match="unknown message type"):
        ctx.board.register(Unknown(log))
    with pytest.raises(ValueError, match="does not publish"):
        with ctx.transaction("echo") as tx:
            tx.publish(Ping(n=1))
    with pytest.raises(ValueError, match="unknown author"):
        with ctx.transaction("stranger") as tx:
            tx.publish(Pong(n=1))
    with pytest.raises(ValueError, match="not a registered message payload"):
        Message.new(Contract(), author="runtime", run_id="r1", created_at=T0)
