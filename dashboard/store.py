"""SQLite samples, device observations and monitoring events."""

import json
import math
import sqlite3
import threading
from pathlib import Path
from .events import observation_details


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2):
            raise ValueError("Unsupported dashboard database version")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS samples (
                id INTEGER PRIMARY KEY, router TEXT NOT NULL, time REAL NOT NULL,
                payload TEXT NOT NULL, up REAL, down REAL, wan_up REAL, wan_down REAL,
                cpu REAL, memory REAL, devices_ok INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sample_time ON samples(router, time);
            CREATE TABLE IF NOT EXISTS devices (
                router TEXT NOT NULL, mac TEXT NOT NULL, first_seen REAL NOT NULL,
                last_seen REAL NOT NULL, payload TEXT NOT NULL,
                PRIMARY KEY(router, mac)
            );
            CREATE TABLE IF NOT EXISTS observations (
                sample_id INTEGER NOT NULL REFERENCES samples(id) ON DELETE CASCADE,
                router TEXT NOT NULL, mac TEXT NOT NULL, time REAL NOT NULL,
                up REAL, down REAL, signal REAL, active INTEGER,
                PRIMARY KEY(sample_id, mac)
            );
            CREATE INDEX IF NOT EXISTS observation_time ON observations(router, mac, time);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, router TEXT NOT NULL, time REAL NOT NULL,
                kind TEXT NOT NULL, message TEXT NOT NULL, mac TEXT, details TEXT
            );
            CREATE INDEX IF NOT EXISTS event_time ON events(router, time);
            CREATE TABLE IF NOT EXISTS monitor_preferences (
                id INTEGER PRIMARY KEY CHECK(id=1), interval REAL NOT NULL,
                retention_days INTEGER
            );
        """)
        if "details" not in {row["name"] for row in self.db.execute("PRAGMA table_info(events)")}:
            self.db.execute("ALTER TABLE events ADD COLUMN details TEXT")
        self.db.execute("PRAGMA user_version=2")
        self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    def preferences(self):
        with self.lock:
            row = self.db.execute(
                "SELECT interval,retention_days FROM monitor_preferences"
            ).fetchone()
            return dict(row) if row else {}

    def save_preferences(self, interval, retention_days):
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO monitor_preferences VALUES(1,?,?) ON CONFLICT(id) DO UPDATE "
                "SET interval=excluded.interval,retention_days=excluded.retention_days",
                (interval, retention_days),
            )

    def latest(self, router):
        with self.lock:
            row = self.db.execute(
                "SELECT payload FROM samples WHERE router=? ORDER BY time DESC, id DESC LIMIT 1",
                (router,),
            ).fetchone()
            return json.loads(row[0]) if row else None

    def record(self, router, snapshot, metrics, events):
        now = snapshot["time"]
        with self.lock, self.db:
            cursor = self.db.execute(
                "INSERT INTO samples(router,time,payload,up,down,wan_up,wan_down,cpu,memory,"
                "devices_ok) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    router,
                    now,
                    json.dumps(snapshot),
                    metrics.get("up"),
                    metrics.get("down"),
                    metrics.get("wan_up"),
                    metrics.get("wan_down"),
                    metrics.get("cpu"),
                    metrics.get("memory"),
                    int(snapshot["errors"].get("devices") is None),
                ),
            )
            if not snapshot["errors"].get("devices"):
                for device in snapshot["devices"]:
                    mac = device["mac"]
                    if mac == "unknown":
                        continue
                    self.db.execute(
                        "INSERT INTO devices VALUES(?,?,?,?,?) ON CONFLICT(router,mac) "
                        "DO UPDATE SET last_seen=excluded.last_seen,payload=excluded.payload",
                        (router, mac, now, now, json.dumps(device)),
                    )
                    self.db.execute(
                        "INSERT INTO observations VALUES(?,?,?,?,?,?,?,?)",
                        (
                            cursor.lastrowid,
                            router,
                            mac,
                            now,
                            device["up"],
                            device["down"],
                            device["signal"],
                            device["active"],
                        ),
                    )
            self.db.executemany(
                "INSERT INTO events(router,time,kind,message,mac,details) VALUES(?,?,?,?,?,?)",
                [
                    (
                        router,
                        now,
                        item["kind"],
                        item["message"],
                        item.get("mac"),
                        json.dumps(item.get("details", {})),
                    )
                    for item in events
                ],
            )

    def prune(self, before):
        with self.lock, self.db:
            self.db.execute("DELETE FROM samples WHERE time<?", (before,))
            self.db.execute("DELETE FROM events WHERE time<?", (before,))
            self.db.execute("DELETE FROM devices WHERE last_seen<?", (before,))

    def action_event(self, router, now, operation, mac, *, demo=False):
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO events(router,time,kind,message,mac,details) VALUES(?,?,?,?,?,?)",
                (
                    router,
                    now,
                    "action",
                    "Submitted router operation: " + operation,
                    mac,
                    json.dumps(
                        {"operation": operation, "result": "simulated" if demo else "acknowledged"}
                    ),
                ),
            )

    def inventory(self, router, start, end):
        with self.lock:
            latest = self.latest(router)
            current = {d["mac"] for d in latest["devices"]} if latest else set()
            rows = self.db.execute(
                "SELECT d.*, AVG(o.up) avg_up, AVG(o.down) avg_down, MAX(o.up) peak_up, "
                "MAX(o.down) peak_down, COUNT(o.sample_id) observations "
                "FROM devices d LEFT JOIN observations o ON o.router=d.router AND o.mac=d.mac "
                "AND o.time>=? AND o.time<=? WHERE d.router=? "
                "GROUP BY d.router,d.mac ORDER BY d.last_seen DESC",
                (start, end, router),
            ).fetchall()
            return [
                dict(
                    **json.loads(row["payload"]),
                    first_seen=row["first_seen"],
                    last_seen=row["last_seen"],
                    present=(
                        (row["mac"] in current)
                        if latest and not latest["errors"].get("devices")
                        else None
                    ),
                    avg_up=row["avg_up"],
                    avg_down=row["avg_down"],
                    peak_up=row["peak_up"],
                    peak_down=row["peak_down"],
                    observations=row["observations"],
                )
                for row in rows
            ]

    def history(self, router, start, end, mac=None, points=500):
        # Invalid samples poison their bucket so aggregation cannot hide an outage.
        width = max(1, math.ceil((end - start) / points))
        with self.lock:
            if mac:
                columns = "o.up up,o.down down,NULL wan_up,NULL wan_down,NULL cpu,NULL memory,o.signal signal"
                join = "LEFT JOIN observations o ON o.sample_id=s.id AND o.mac=?"
                params = [mac, router, start, end]
            else:
                columns = "s.up,s.down,s.wan_up,s.wan_down,s.cpu,s.memory,NULL signal"
                join = ""
                params = [router, start, end]
            fields = ("up", "down", "wan_up", "wan_down", "cpu", "memory", "signal")
            aggregates = ",".join(
                f"CASE WHEN COUNT({field})=COUNT(*) THEN AVG({field}) END AS {field}"
                for field in fields
            )
            rows = self.db.execute(
                f"WITH raw AS (SELECT s.time,{columns} FROM samples s {join} "
                "WHERE s.router=? AND s.time>=? AND s.time<=?) "
                f"SELECT CAST((time-?)/? AS INTEGER) bucket,MAX(time) time,COUNT(*) samples,{aggregates} "
                "FROM raw GROUP BY bucket ORDER BY bucket",
                [*params, start, width],
            ).fetchall()
        series = []
        previous = None
        for row in rows:
            key = row["bucket"]
            if previous is not None and key > previous + 1:
                series.append(
                    dict(
                        time=start + (previous + 1) * width,
                        up=None,
                        down=None,
                        wan_up=None,
                        wan_down=None,
                        cpu=None,
                        memory=None,
                        signal=None,
                        samples=0,
                    )
                )
            point = dict(row)
            del point["bucket"]
            series.append(point)
            previous = key
        return {"points": series, "bucket_seconds": width, "start": start, "end": end, "mac": mac}

    def events(self, router, start, end, mac=None):
        query = "SELECT id,time,kind,message,mac,details FROM events WHERE router=? AND time>=? AND time<=?"
        params = [router, start, end]
        if mac:
            query += " AND (mac=? OR mac IS NULL)"
            params.append(mac)
        with self.lock:
            result = []
            for row in self.db.execute(query + " ORDER BY time DESC,id DESC LIMIT 200", params):
                event = dict(row)
                event["details"] = json.loads(event["details"]) if event["details"] else {}
                result.append(event)
            return result

    def event(self, router, event_id):
        """Read event context, recovering older observations from their saved sample."""
        with self.lock:
            row = self.db.execute(
                "SELECT id,time,kind,message,mac,details FROM events WHERE router=? AND id=?",
                (router, event_id),
            ).fetchone()
            if row is None:
                return None
            event = dict(row)
            event["details"] = json.loads(event["details"]) if event["details"] else {}
            if event["details"]:
                return event
            sample = self.db.execute(
                "SELECT payload FROM samples WHERE router=? AND time=? ORDER BY id DESC LIMIT 1",
                (router, event["time"]),
            ).fetchone()
            if sample:
                previous = self.db.execute(
                    "SELECT payload FROM samples WHERE router=? AND time<? ORDER BY time DESC,id DESC LIMIT 1",
                    (router, event["time"]),
                ).fetchone()
                event["details"] = observation_details(
                    event, json.loads(sample[0]), json.loads(previous[0]) if previous else {}, None
                )
            return event

    def summary(self, router, start, end):
        with self.lock:
            row = self.db.execute(
                "SELECT COUNT(*) samples,SUM(devices_ok) successful_samples,MIN(time) first_sample,"
                "MAX(time) last_sample,MAX(up) peak_up,MAX(down) peak_down,"
                "AVG(up) avg_up,AVG(down) avg_down FROM samples "
                "WHERE router=? AND time>=? AND time<=?",
                (router, start, end),
            ).fetchone()
            return dict(row)
