import asyncio
from datetime import date, datetime, time, timedelta, timezone
import json
import logging

PKT = timezone(timedelta(hours=5))


def install(c):
    if "completed_at" not in {r[1] for r in c.execute("PRAGMA table_info(orders)")}:
        c.execute("ALTER TABLE orders ADD COLUMN completed_at REAL")
    c.executescript("""
        CREATE TABLE IF NOT EXISTS report_schedule(owner INTEGER PRIMARY KEY REFERENCES owners, next_day TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS daily_reports(id INTEGER PRIMARY KEY, owner INTEGER REFERENCES owners,
            day TEXT NOT NULL, summary TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0, UNIQUE(owner,day));
        CREATE TRIGGER IF NOT EXISTS schedule_new_profile AFTER INSERT ON profiles BEGIN
            INSERT OR IGNORE INTO report_schedule VALUES(NEW.owner_id,date('now','+5 hours'));
        END;
        INSERT OR IGNORE INTO report_schedule
            SELECT p.owner_id,COALESCE(date(min(o.created),'unixepoch','+5 hours'),date('now','+5 hours'))
            FROM profiles p LEFT JOIN orders o ON o.owner=p.owner_id GROUP BY p.owner_id;
    """)


def generate(database, today=None):
    today = today or datetime.now(PKT).date()
    with database() as c:
        c.execute("BEGIN IMMEDIATE")
        for schedule in c.execute("SELECT * FROM report_schedule WHERE next_day<?",(today.isoformat(),)).fetchall():
            shop = schedule["owner"]
            day = date.fromisoformat(schedule["next_day"])
            while day < today:
                start = datetime.combine(day,time.min,PKT).timestamp()
                stop = start + 86400
                entries = []
                for order in c.execute("SELECT id,ticket FROM orders WHERE owner=? AND created>=? AND created<? ORDER BY id",(shop,start,stop)):
                    ticket = json.loads(order["ticket"])
                    entries.append(dict(id=order["id"],customer=ticket["name"],total=ticket["total"]))
                completed = c.execute("SELECT count(*) FROM orders WHERE owner=? AND completed_at>=? AND completed_at<?",(shop,start,stop)).fetchone()[0]
                summary = dict(orders=entries,total=sum(e["total"] for e in entries),completed=completed)
                c.execute("INSERT OR IGNORE INTO daily_reports(owner,day,summary) VALUES(?,?,?)",(shop,day.isoformat(),json.dumps(summary)))
                day += timedelta(days=1)
            c.execute("UPDATE report_schedule SET next_day=? WHERE owner=?",(today.isoformat(),shop))


async def worker(database):
    while True:
        try:
            await asyncio.to_thread(generate,database)
        except Exception:
            logging.exception("Daily report generation failed")
        await asyncio.sleep(30)
