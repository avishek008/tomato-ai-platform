"""One fixed, versioned split per experiment. No text or credentials in SQLite."""
from contextlib import closing, contextmanager
from decimal import Decimal
from hashlib import sha256
import math
import sqlite3
from uuid import uuid4

MODELS = {"A": "openai/gpt-oss-20b", "B": "liquid/lfm-3-1.7b:free"}
PROVIDERS = {"A": "groq", "B": "openrouter"}


def assign(experiment, subject):
    raw = (experiment["id"] + "/" + subject).encode("ascii")
    bucket = int.from_bytes(sha256(raw).digest()[:8], "big") % 10000
    return "B" if bucket < 100 * experiment["b_percent"] else "A"


class Store:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS trials(
                  id TEXT PRIMARY KEY,team TEXT NOT NULL,name TEXT NOT NULL,
                  b_percent INTEGER NOT NULL, active INTEGER DEFAULT 1);
                CREATE TABLE IF NOT EXISTS events(
                  id TEXT PRIMARY KEY,trial TEXT NOT NULL,arm TEXT NOT NULL,
                  rid TEXT UNIQUE,code INTEGER,ms INTEGER,provider TEXT,fallback INTEGER);
                CREATE INDEX IF NOT EXISTS event_trial ON events(trial);
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path,timeout=2)) as db, db:
            db.row_factory=sqlite3.Row
            yield db

    def create(self, team, name, b_percent):
        uid=str(uuid4())
        with self.connect() as db:
            db.execute("INSERT INTO trials(id,team,name,b_percent) VALUES(?,?,?,?)",
                       (uid,team,name,b_percent))
        return self.get(uid)

    def get(self, uid):
        with self.connect() as db:
            row=db.execute("SELECT * FROM trials WHERE id=?",(uid,)).fetchone()
            return dict(row) if row else None

    def all(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM trials ORDER BY rowid DESC")]

    def stop(self, uid):
        with self.connect() as db:
            db.execute("UPDATE trials SET active=0 WHERE id=?",(uid,))

    def begin(self, uid, arm):
        eid=str(uuid4())
        with self.connect() as db:
            result=db.execute("""INSERT INTO events(id,trial,arm)
                SELECT ?,id,? FROM trials WHERE id=? AND active=1""",(eid,arm,uid))
            return eid if result.rowcount else None

    def finish(self, eid, rid, code, ms, provider, fallback):
        with self.connect() as db:
            db.execute("""UPDATE events SET rid=?,code=?,ms=?,provider=?,fallback=?
                          WHERE id=? AND code IS NULL""",(rid,code,ms,provider,fallback,eid))

    def rows(self, uid):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM events WHERE trial=?",(uid,))]


def summarize(rows, ledger):
    result={}
    for arm, model in MODELS.items():
        assigned=[r for r in rows if r["arm"]==arm]
        done=[r for r in assigned if r["code"] is not None]
        ok=[r for r in done if 200<=r["code"]<300]
        times=sorted(r["ms"] for r in done)
        accounts=[ledger.get(r["rid"]) for r in done]
        result[arm]=dict(model=model,requests=len(assigned),completed=len(done),
            unfinished=len(assigned)-len(done),successes=len(ok),
            success_pct=round(100*len(ok)/len(done),2) if done else None,
            p50_ms=times[math.ceil(len(times)*.50)-1] if times else None,
            p95_ms=times[math.ceil(len(times)*.95)-1] if times else None,
            fallbacks=sum(bool(r["fallback"]) for r in done),
            served_by={p:sum(r["provider"]==p for r in ok) for p in PROVIDERS.values()},
            on_target=sum(r["provider"]==PROVIDERS[arm] for r in ok),
            settled_inr=format(sum((Decimal(str(x["cost"])) for x in accounts if x),Decimal(0)),"f"),
            settled_tokens=sum(int(x["tokens"]) for x in accounts if x),
            unresolved_attempts=sum(int(x["pending"]) for x in accounts if x),
            missing_ledger=sum(not ledger.get(r["rid"]) for r in ok))
    return result
