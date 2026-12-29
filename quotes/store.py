"""SQLite persistence and idempotent ingestion."""
import sqlite3
import json
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone

def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")

class Store:
    def __init__(self,path):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS quotation (
              id INTEGER PRIMARY KEY, digest TEXT UNIQUE NOT NULL, filename TEXT NOT NULL,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL, status TEXT NOT NULL,
              source TEXT NOT NULL, extracted TEXT NOT NULL, evidence TEXT NOT NULL,
              warnings TEXT NOT NULL, data TEXT NOT NULL)""")
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.row_factory=sqlite3.Row
        try:
            with db: yield db
        finally: db.close()
    def find_digest(self,digest):
        with self.connect() as db:
            row=db.execute('SELECT id FROM quotation WHERE digest=?',(digest,)).fetchone()
            return row['id'] if row else None
    def ingest(self,digest,filename,source,extracted,evidence,warnings):
        with self.connect() as db:
            row=db.execute("SELECT id FROM quotation WHERE digest=?",(digest,)).fetchone()
            if row: return row["id"],True
            stamp=now()
            try:
                rec=db.execute("""INSERT INTO quotation(digest,filename,created_at,updated_at,status,source,extracted,evidence,warnings,data)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",(digest,filename,stamp,stamp,"Draft",source,json.dumps(extracted),
                    json.dumps(evidence),json.dumps(warnings),json.dumps(extracted)))
                return rec.lastrowid,False
            except sqlite3.IntegrityError:
                row=db.execute("SELECT id FROM quotation WHERE digest=?",(digest,)).fetchone()
                if not row: raise
                return row["id"],True
    def decode(self,r):
        out=dict(r)
        for k in ("extracted","evidence","warnings","data"): out[k]=json.loads(out[k])
        return out
    def get(self,id):
        with self.connect() as db:
            row=db.execute("SELECT * FROM quotation WHERE id=?",(id,)).fetchone()
            return self.decode(row) if row else None
    def list(self):
        with self.connect() as db:
            return [self.decode(r) for r in db.execute("SELECT * FROM quotation ORDER BY id DESC LIMIT 500")]
    def save(self,id,data,status):
        with self.connect() as db:
            db.execute("UPDATE quotation SET data=?,status=?,updated_at=? WHERE id=?",(json.dumps(data),status,now(),id))
