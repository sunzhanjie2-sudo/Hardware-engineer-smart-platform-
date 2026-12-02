"""Distribute the Windows applications and the exact human/machine power workflow."""
from pathlib import Path
import sys
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import power_workflow as workflow
from product_engine import read


def build(dist, *, public_windows=False):
    here=Path(__file__).resolve().parent
    guide=read(workflow.GUIDE)
    name="Hardware-Engineer-Smart-Platform-Windows-x64.zip" if public_windows else "硬件工程师智能平台-便携版.zip"
    target=dist/name
    tmp=dist/(name+"."+uuid4().hex+".tmp")
    try:
        with ZipFile(tmp,"w",ZIP_DEFLATED,compresslevel=4) as z:
            desktop="硬件工程师智能平台"
            z.write(dist/"hwflow.exe","hwflow.exe")
            if public_windows:
                desktop_dir=dist/desktop
                z.write(desktop_dir/(desktop+".exe"),desktop+".exe")
                for file in sorted(desktop_dir.joinpath("_runtime").rglob("*")):
                    if file.is_file():
                        z.write(file,file.relative_to(desktop_dir).as_posix())
                from distribution_notices import add_notices
                add_notices(z,here)
            else:
                z.write(dist/(desktop+".exe"),desktop+".exe")
            z.write(here/"AGENTS.md","AGENTS.md")
            z.write(workflow.GUIDE.parent/"便携版说明.md","README.md")
            z.write(workflow.GUIDE,workflow.SNAPSHOT)
            z.write(workflow.specification(guide),workflow.SPEC)
            z.write(workflow.GUIDE.parent/"report.css",workflow.CSS)
            from power_report import NAVIGATION
            z.write(workflow.GUIDE.parent/NAVIGATION,"workflow/"+NAVIGATION)
            for fmt,path in (("markdown",workflow.BRIEF),("html",workflow.TEMPLATE),("input",workflow.DATA),("schema",workflow.SCHEMA)):
                z.writestr(path,workflow.format_guide(guide,fmt).encode("utf-8"))
            z.write(here/"power_board_figures.py","workflow/绘图/power_board_figures.py")
            z.write(workflow.GUIDE.parent/"kicad_board_view.py","workflow/绘图/kicad_board_view.py")
            z.write(workflow.GUIDE.parent/"export_stackup.py","workflow/绘图/export_stackup.py")
            z.write(workflow.GUIDE.parent/"stackup-view-v1.js","workflow/stackup-view-v1.js")
        with ZipFile(tmp) as z:
            if bad:=z.testzip():raise ValueError("便携包校验失败　"+bad)
        tmp.replace(target)
    finally:tmp.unlink(missing_ok=True)
    return target


if __name__=="__main__":
    print(build(Path(sys.argv[1]).resolve(),public_windows="--public-windows" in sys.argv[2:]))
