"""Revision-specific acceptance criteria and immutable evidence records."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import json
import sqlite3

from autotest_report import EvidenceFile
from voltage_check import number


@dataclass(frozen=True)
class CaseSummary:
    status: str
    peak: float | None
    samples: int


def recorded_files(record):
    return {kind: EvidenceFile(**file) for kind, file in json.loads(record["sources"]).items()}


class Acceptance:
    def __init__(self, database):
        self.db = database
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS board_revisions(
                id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id),
                code TEXT NOT NULL COLLATE NOCASE, note TEXT NOT NULL,
                previous INTEGER REFERENCES board_revisions(id),
                UNIQUE(project, code)
            );
            CREATE TABLE IF NOT EXISTS board_requirements(
                revision INTEGER NOT NULL REFERENCES board_revisions(id),
                code TEXT NOT NULL COLLATE NOCASE, title TEXT NOT NULL, point TEXT NOT NULL,
                condition TEXT NOT NULL, unit TEXT NOT NULL, minimum REAL, maximum REAL,
                source TEXT NOT NULL, method TEXT NOT NULL,
                PRIMARY KEY(revision, code)
            );
            CREATE TABLE IF NOT EXISTS startup_criteria(
                id INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES board_revisions(id),
                stage TEXT NOT NULL, output TEXT NOT NULL, vin REAL NOT NULL,
                load REAL NOT NULL, temperature REAL NOT NULL,
                point TEXT NOT NULL, upper_limit REAL NOT NULL, limit_source TEXT NOT NULL,
                inherited INTEGER REFERENCES startup_criteria(id),
                UNIQUE(revision, stage, output, vin, load, temperature)
            );
            CREATE TABLE IF NOT EXISTS startup_results(
                id INTEGER PRIMARY KEY, criterion INTEGER NOT NULL REFERENCES startup_criteria(id),
                sample TEXT NOT NULL, imported_at TEXT NOT NULL, captured_at TEXT NOT NULL,
                peak REAL NOT NULL, peak_time REAL NOT NULL, points INTEGER NOT NULL,
                scope_identity TEXT NOT NULL, report_step INTEGER NOT NULL,
                reported_status TEXT NOT NULL, csv_sha256 TEXT NOT NULL,
                sources TEXT NOT NULL, UNIQUE(criterion, csv_sha256)
            );
        """)

    def revisions(self, project):
        return self.db.execute("SELECT * FROM board_revisions WHERE project=? ORDER BY id DESC", (project,)).fetchall()

    def select_revision(self, project, revision):
        with self.db:
            self._remember_revision(project, revision)

    def _remember_revision(self, project, revision):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)",
                        (f"acceptance_revision:{project}", str(revision)))

    def selected_revision(self, project):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (f"acceptance_revision:{project}",)).fetchone()
        return int(row[0]) if row and row[0].isdigit() else None

    def new_revision(self, project, code, note="", previous=None):
        code = code.strip()
        if not code:
            raise ValueError("请填写板卡版本。")
        if previous is not None and not self.db.execute(
                "SELECT 1 FROM board_revisions WHERE id=? AND project=?", (previous, project)).fetchone():
            raise ValueError("请选择当前项目的一个既有版本。")
        try:
            with self.db:
                revision = self.db.execute(
                    "INSERT INTO board_revisions(project, code, note, previous) VALUES(?,?,?,?)",
                    (project, code, note.strip(), previous)).lastrowid
                if previous is not None:
                    self.db.execute("""
                        INSERT INTO board_requirements
                        SELECT ?,code,title,point,condition,unit,minimum,maximum,source,method
                        FROM board_requirements WHERE revision=?
                    """, (revision, previous))
                    self.db.execute("""
                        INSERT INTO startup_criteria(revision, stage, output, vin, load, temperature, point,
                            upper_limit, limit_source, inherited)
                        SELECT ?, stage, output, vin, load, temperature, point, upper_limit, limit_source, id
                        FROM startup_criteria WHERE revision=?
                    """, (revision, previous))
                self._remember_revision(project, revision)
                from project_versions import event, now
                event(self.db, project, "revision-"+code, "登记板次", code,
                      note.strip() or "新建板次。", when=now())
        except sqlite3.IntegrityError as error:
            raise ValueError("当前项目已使用该板卡版本名称，或项目目录已取消关联。") from error
        from project_versions import refresh
        refresh(self.db, project)
        return revision

    def criteria(self, revision):
        return self.db.execute(
            "SELECT * FROM startup_criteria WHERE revision=? ORDER BY output, vin, load, temperature, id",
            (revision,)).fetchall()

    def results(self, criterion):
        return self.db.execute("SELECT * FROM startup_results WHERE criterion=? ORDER BY id DESC", (criterion,)).fetchall()

    def for_case(self, revision, case):
        return self.db.execute("""
            SELECT * FROM startup_criteria WHERE revision=? AND stage=? AND output=? AND vin=? AND load=? AND temperature=?
        """, (revision, *case.key)).fetchone()

    def summary(self, item, records):
        if not records:
            return CaseSummary("待复测" if item["inherited"] else "待测", None, 0)
        latest = {}
        for row in records:
            latest.setdefault(row["sample"].casefold(), row)
        measurements = list(latest.values())
        peak = max(row["peak"] for row in measurements)
        if any(not file.unchanged() for row in measurements for file in recorded_files(row).values()):
            status = "证据待核"
        else:
            status = "通过" if peak <= item["upper_limit"] else "超限"
        return CaseSummary(status, peak, len(measurements))

    def save(self, revision, data, sample, point, upper_limit, limit_source):
        sample, point, limit_source = sample.strip(), point.strip(), limit_source.strip()
        upper_limit = number(upper_limit, "峰值上限")
        if not sample or not point or not limit_source or upper_limit <= 0:
            raise ValueError("请填写样机编号、测点及参考端、正数峰值上限和限值依据。")
        sources = {"报告": data.report, **data.files}
        if not all(file.unchanged() for file in sources.values()):
            raise ValueError("证据文件已变化或移动。请重新导入。")
        version = self.db.execute("SELECT project FROM board_revisions WHERE id=?", (revision,)).fetchone()
        if not version:
            raise ValueError("请先选择当前板卡版本。")
        payload = json.dumps({kind: asdict(file) for kind, file in sources.items()}, ensure_ascii=False)
        digest = data.files["CSV"].sha256
        with self.db:
            self.db.execute("""
                INSERT OR IGNORE INTO startup_criteria(revision, stage, output, vin, load, temperature, point,
                    upper_limit, limit_source) VALUES(?,?,?,?,?,?,?,?,?)
            """, (revision, *data.case.key, point, upper_limit, limit_source))
            item = self.for_case(revision, data.case)
            if (item["point"], item["upper_limit"], item["limit_source"]) != (point, upper_limit, limit_source):
                raise ValueError("同版同工况已有判据。请沿用既有测点、上限和限值依据导入复测。")
            duplicate = self.db.execute("""
                SELECT result.id, result.criterion, result.sample, result.sources, revision.code
                FROM startup_results AS result
                JOIN startup_criteria AS criteria ON criteria.id=result.criterion
                JOIN board_revisions AS revision ON revision.id=criteria.revision
                WHERE revision.project=? AND result.csv_sha256=?
            """, (version["project"], digest)).fetchone()
            if duplicate:
                if duplicate["criterion"] == item["id"] and duplicate["sample"].casefold() == sample.casefold():
                    original = recorded_files(duplicate)
                    changed = [kind for kind, file in original.items() if not file.unchanged()]
                    if changed:
                        for kind in changed:
                            replacement = sources.get(kind)
                            if replacement is None or replacement.sha256 != original[kind].sha256:
                                raise ValueError(f"原「{kind}」已移动或变更，请用内容一致的原文件重新关联。")
                            original[kind] = replacement
                        self.db.execute("UPDATE startup_results SET sources=? WHERE id=?",
                                        (json.dumps({kind: asdict(file) for kind, file in original.items()},
                                                    ensure_ascii=False), duplicate["id"]))
                        from project_versions import refresh
                        refresh(self.db,version["project"])
                    return item["id"], duplicate["id"]
                raise ValueError(f"这份波形已登记在「{duplicate['code']}」的样机「{duplicate['sample']}」。"
                                 "请使用本版样机的复测记录。")
            record = self.db.execute("""
                INSERT INTO startup_results(criterion, sample, imported_at, captured_at, peak, peak_time, points,
                    scope_identity, report_step, reported_status, csv_sha256, sources) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            """, (item["id"], sample, datetime.now().astimezone().isoformat(timespec="seconds"), data.captured_at,
                  data.wave.maximum, data.wave.peak_time, data.wave.count, data.scope_identity, data.case.step,
                  data.case.reported_status, digest, payload)).lastrowid
        from project_versions import refresh
        refresh(self.db,version["project"])
        return item["id"], record
