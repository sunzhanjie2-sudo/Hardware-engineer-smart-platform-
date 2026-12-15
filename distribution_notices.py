"""Collect the notices accompanying the public Windows runtime."""
from importlib.metadata import distribution
from pathlib import Path
import sys


def add_notices(bundle, root):
    bundle.write(root / "docs/third-party.md", "第三方组件.md")
    for text in sorted((root / "docs/notices").glob("*.txt")):
        bundle.write(text, f"licenses/{text.name}")
    operator = Path(sys.base_prefix) / "LICENSE.txt"
    bundle.write(operator, "licenses/Python-LICENSE.txt")
    versions = [sys.version.split()[0] + " CPython"]
    for name in ("PySide6-Essentials", "shiboken6", "Pillow", "fastjsonschema", "openpyxl", "et-xmlfile", "PyInstaller",
                 "numpy", "matplotlib", "contourpy", "cycler", "fonttools", "kiwisolver", "packaging",
                 "pyparsing", "python-dateutil", "six"):
        package = distribution(name)
        versions.append(f"{package.version} {name}")
        for notice in package.files or ():
            if not any(part.endswith(".dist-info") for part in notice.parts):
                continue
            if "LicenseRef-Qt-Commercial" in str(notice):
                continue
            if "licenses" in notice.parts or notice.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")):
                relative = notice.parts[notice.parts.index("licenses")+1:] if "licenses" in notice.parts else (notice.name,)
                bundle.write(notice.locate(), "/".join(("licenses", name, *relative)))
    bundle.writestr("licenses/versions.txt", "\n".join(versions) + "\n")
