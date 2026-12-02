"""Local software catalogue, project file references and Windows launch behaviour."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

GROUPS = ("电源设计", "采样调理", "波形测量", "仿真与制板", "其他工具")
FILE_GROUPS = ("电源设计", "采样调理", "波形测量", "其他资料")
REPORT_GROUP = "校核记录"
LAUNCH_TYPES = (".exe", ".lnk", ".cmd", ".bat", ".py", ".pyw", ".html", ".htm")
ARG_TYPES = (".exe", ".py", ".pyw")


def app_folder() -> Path:
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def full_path(value: str | Path) -> Path:
    text = str(value).strip().strip('"')
    if not text:
        raise ValueError("请选择文件或文件夹。")
    path = Path(os.path.expandvars(text)).expanduser()
    if not path.is_absolute():
        raise ValueError("请输入完整路径，或使用浏览按钮。")
    return path.resolve()


def known_tools(code_root: Path):
    releases = code_root / "power supply converter control loop" / "releases" / "Windows-x64"
    builds = list(releases.glob("*/PowerDesignDesktop/SwitchingPowerSupplyDesign_V0.exe"))
    if builds:
        yield "开关电源设计", GROUPS[0], max(builds, key=lambda p: (p.stat().st_mtime_ns, str(p)))
    for name, group, path in (
        ("采样调理设计", GROUPS[1], code_root / "采样调理" / "主功率和采样保护计算器.exe"),
        ("示波器上位机", GROUPS[2], code_root / "scope" / "release" / "ScopeHost" / "ScopeHost.exe"),
    ):
        if path.is_file():
            yield name, group, path


def installed_cad_tools():
    program_files = Path(os.environ.get("ProgramFiles", "C:/Program Files"))
    ki_cad = sorted((program_files / "KiCad").glob("*/bin/kicad.exe"), reverse=True)
    blender = sorted((program_files / "Blender Foundation").glob("Blender*/blender.exe"), reverse=True)
    for name, filename, paths, takes_file in (
        ("KiCad", "kicad.exe", (Path("D:/KICAD/bin/kicad.exe"), *ki_cad), True),
        ("Elmer", "ElmerGUI.exe", (Path("D:/ElmerFEM/bin/ElmerGUI.exe"),
                                program_files / "ElmerFEM" / "bin" / "ElmerGUI.exe"), False),
        ("Blender", "blender.exe", (Path("D:/blender/blender.exe"), *blender), True),
        ("LTspice", "LTspice.exe", (Path("D:/LTSPCIE/LTspice.exe"),
                                    program_files / "ADI" / "LTspice" / "LTspice.exe"), True),
    ):
        path = next((item for item in paths if item.is_file()), None)
        if path is None and (on_path := shutil.which(filename)):
            path = Path(on_path)
        if path is not None:
            yield name, GROUPS[3], path.resolve(), takes_file


def autotest_launcher(code_root):
    dist = code_root / "auto test" / "dist"
    candidates = (dist / "workbench-preview" / "AutoTestHost.exe", dist / "AutoTestHost.exe")
    return next((path.resolve() for path in candidates if path.is_file()), None)


def validate_tool(path):
    target = full_path(path)
    if not target.is_file():
        raise ValueError(f"找不到启动文件。请重新选择软件路径。\n{target}")
    if target.suffix.lower() not in LAUNCH_TYPES:
        raise ValueError("请选择 EXE、快捷方式、CMD、BAT、Python 脚本或本地 HTML。")
    return target


def python_for(script: Path) -> str:
    for candidate in (script.parent / ".venv" / "Scripts" / "pythonw.exe",
                      script.parent / ".venv" / "Scripts" / "python.exe"):
        if candidate.is_file():
            return str(candidate)
    if not getattr(sys, "frozen", False):
        return sys.executable
    for name in ("pythonw.exe", "pyw.exe", "python.exe", "py.exe"):
        if found := shutil.which(name):
            return found
    raise ValueError("此 Python 入口需要本机解释器。也可以登记该软件随附的启动脚本。")


@contextmanager
def native_environment():
    """Give other Windows programs their own DLL and Qt plugin search paths."""
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle or sys.platform != "win32":
        yield
        return
    import ctypes
    location = Path(bundle)
    variables = {key: os.environ.get(key) for key in ("PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH")}
    select_dlls = ctypes.WinDLL("kernel32", use_last_error=True).SetDllDirectoryW
    select_dlls.argtypes = [ctypes.c_wchar_p]
    if not select_dlls(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for key, old in variables.items():
            if old is not None:
                keep = [item for item in old.split(os.pathsep) if not Path(item.strip('"')).is_relative_to(location)]
                if keep:
                    os.environ[key] = os.pathsep.join(keep)
                else:
                    os.environ.pop(key, None)
        yield
    finally:
        for key, old in variables.items():
            if old is not None:
                os.environ[key] = old
            else:
                os.environ.pop(key, None)
        select_dlls(str(location))


def system_open(path, cwd=None):
    with native_environment():
        os.startfile(str(path), cwd=str(cwd) if cwd else None)


def launch(tool, document=None):
    path = validate_tool(tool["path"])
    suffix = path.suffix.lower()
    args = []
    if document is not None:
        source = full_path(document)
        if not source.is_file():
            raise ValueError(f"工程文件不存在。\n{source}")
        if not tool["takes_file"] or suffix not in ARG_TYPES:
            raise ValueError("该软件通过自己的打开菜单接收文件。")
        args.append(str(source))
    if suffix in ARG_TYPES:
        command = [str(path)] if suffix == ".exe" else [python_for(path), str(path)]
        with native_environment():
            return subprocess.Popen([*command, *args], cwd=path.parent, shell=False)
    elif suffix == ".lnk":
        system_open(path)
    else:
        system_open(path, cwd=path.parent)


class Library:
    def __init__(self, root: Path, code_root=None):
        if code_root is None:
            folder=app_folder()
            code_root=Path(os.environ["HWFLOW_CODE_ROOT"]) if os.environ.get("HWFLOW_CODE_ROOT") else next(
                (p for p in (folder,*folder.parents) if (p/"power supply converter control loop").is_dir()),folder.parent)
        self.code_root=Path(code_root)
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "平台.sqlite3", timeout=8)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS tools(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,
                path TEXT NOT NULL COLLATE NOCASE UNIQUE, takes_file INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS projects(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL COLLATE NOCASE UNIQUE);
            CREATE TABLE IF NOT EXISTS project_changes(
                id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id),
                identity TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(project, identity));
            CREATE TABLE IF NOT EXISTS files(
                id INTEGER PRIMARY KEY, project INTEGER NOT NULL REFERENCES projects(id),
                kind TEXT NOT NULL, path TEXT NOT NULL COLLATE NOCASE, UNIQUE(project,kind,path));
        """)
        with self.db:
            first = self.db.execute("INSERT OR IGNORE INTO settings VALUES('initialized','1')").rowcount
            if first:
                self.db.executemany("INSERT INTO tools(name,kind,path,takes_file) VALUES(?,?,?,0)",
                                    ((n, k, str(p.resolve())) for n, k, p in known_tools(code_root)))
            migrate = self.db.execute("INSERT OR IGNORE INTO settings VALUES('cad_tools_registered','1')").rowcount
            if migrate:
                existing = {Path(item["path"]).name.casefold() for item in self.tools()}
                self.db.executemany(
                    "INSERT OR IGNORE INTO tools(name,kind,path,takes_file) VALUES(?,?,?,?)",
                    ((name, kind, str(path), takes_file) for name, kind, path, takes_file in installed_cad_tools()
                     if path.name.casefold() not in existing),
                )
            auto_test = autotest_launcher(code_root)
            if auto_test and self.db.execute(
                    "INSERT OR IGNORE INTO settings VALUES('autotest_registered','1')").rowcount:
                if all(Path(tool["path"]).name.casefold() != "autotesthost.exe" for tool in self.tools()):
                    self.db.execute("INSERT OR IGNORE INTO tools(name,kind,path,takes_file) VALUES(?,?,?,0)",
                                    ("AutoTestHost 电源测试", GROUPS[2], str(auto_test)))

    def tools(self):
        return self.db.execute("SELECT * FROM tools ORDER BY id").fetchall()

    def save_tool(self, name, kind, path, takes_file=False, tool_id=None):
        path = validate_tool(path)
        if not name.strip() or kind not in GROUPS:
            raise ValueError("请填写软件名称并选择用途。")
        values = (name.strip(), kind, str(path), bool(takes_file and path.suffix.lower() in ARG_TYPES))
        try:
            with self.db:
                if tool_id is None:
                    return self.db.execute("INSERT INTO tools(name,kind,path,takes_file) VALUES(?,?,?,?)", values).lastrowid
                if not self.db.execute("UPDATE tools SET name=?,kind=?,path=?,takes_file=? WHERE id=?",
                                       (*values, tool_id)).rowcount:
                    raise ValueError("这个软件入口已移除。")
        except sqlite3.IntegrityError as error:
            raise ValueError("这个启动路径已在软件库中。") from error
        return tool_id

    def remove_tool(self, tool_id):
        with self.db:
            self.db.execute("DELETE FROM tools WHERE id=?", (tool_id,))

    def projects(self):
        return self.db.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()

    def add_project(self, name, folder=""):
        name = name.strip()
        if not name:
            raise ValueError("请填写项目名称。")
        created = False
        if folder:
            path = full_path(folder)
            if not path.is_dir():
                raise ValueError("请选择已经存在的项目文件夹。")
            if any(Path(p["path"]).resolve() == path for p in self.projects()):
                raise ValueError("这个项目目录已经登记，可直接从项目列表进入。")
        else:
            if name in (".", "..") or name.endswith((".", " ")) or os.path.isreserved(name) or any(c in name for c in "/\\:"):
                raise ValueError("项目名不能用作 Windows 文件夹名称。请另选已有目录或修改名称。")
            parent = self.root / "工程"
            parent.mkdir(exist_ok=True)
            path = parent / name
            if path.exists():
                raise ValueError("默认目录中已有同名文件夹。可通过「选择已有目录」关联它。")
            path.mkdir()
            created = True
        try:
            with self.db:
                project = self.db.execute("INSERT INTO projects(name,path) VALUES(?,?)",
                                          (name, str(path))).lastrowid
                from current_delivery import catalog
                from project_versions import event, now, refresh
                event(self.db, project, "project-registered", "登记项目", None, name, when=now())
                refresh(self.db, project)
                catalog(self)
        except Exception as error:
            if created:
                try:
                    path.rmdir()  # only the empty directory created by this call
                except OSError:
                    pass
            if isinstance(error, sqlite3.IntegrityError):
                raise ValueError("这个项目目录已经登记，可直接从项目列表进入。") from error
            raise
        return project

    def files(self, project_id):
        return self.db.execute("SELECT * FROM files WHERE project=? ORDER BY id DESC", (project_id,)).fetchall()

    def associate(self, project_id, entries):
        with self.db:
            for kind, path in entries:
                path = full_path(path)
                if not path.is_file():
                    raise ValueError(f"找不到工程文件。\n{path}")
                if kind not in (*FILE_GROUPS, REPORT_GROUP):
                    raise ValueError("请选择文件所属环节。")
                self.db.execute("INSERT OR IGNORE INTO files(project,kind,path) VALUES(?,?,?)",
                                (project_id, kind, str(path)))

    def forget_file(self, project_id, file_id):
        with self.db:
            self.db.execute("DELETE FROM files WHERE project=? AND id=?", (project_id, file_id))
