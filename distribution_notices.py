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
    for name in ("PySide6-Essentials", "shiboken6", "Pillow", "fastjsonschema", "openpyxl", "et-xmlfile", "PyInstaller"):
        package = distribution(name)
        versions.append(f"{package.version} {name}")
        for notice in package.files or ():
            if "licenses" in notice.parts and "LicenseRef-Qt-Commercial" not in str(notice):
                bundle.write(notice.locate(), f"licenses/{name}/{notice.name}")
    bundle.writestr("licenses/versions.txt", "\n".join(versions) + "\n")
