import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication,QDialog
from acceptance import Acceptance
from engineering import Engineering
from hub import Library
from product_records import records_snapshot
from product_ui import BenchDialog,ProductDialog


class ProductDesktop(unittest.TestCase):
    def test_workflow_actions_and_capture_form_use_selected_board(self):
        app=QApplication.instance() or QApplication([])
        root=Path(self.enterContext(TemporaryDirectory()))
        lib=Library(root/"data",root/"tools")
        self.addCleanup(lib.db.close)
        ac=Acceptance(lib.db)
        f=Engineering(lib,ac)
        project=lib.add_project("桌面临时验证")
        rev=ac.new_revision(project,"QA")
        dialog=ProductDialog(f,rev,lambda _:None,None)
        self.assertEqual(dialog.table.rowCount(),12)
        dialog.action.setCurrentIndex(dialog.action.findData("generate"))
        dialog.action_selected()
        q=next(x for x in f.requirements(rev) if x["code"]=="OUT-DC")
        cad=Path(f.revision(rev)["root"])/"demo.kicad_pro"
        for ext in (".kicad_pro",".kicad_pcb",".kicad_sch"):cad.with_suffix(ext).write_text("{}")
        f.bind(rev,cad)
        file=root/"scope.csv"
        file.write_text("Time_s,CH1_V\n0,24\n1,24.1\n")
        bench=BenchDialog(f,rev,{},file,dialog)
        bench.spec.setCurrentIndex(next(i for i in range(bench.spec.count()) if bench.spec.itemData(i)["code"]==q["code"]))
        for k,val in {"a":"0","b":"1","sample":"TEST","instrument":"QA","probe":"1x","firmware":"无 MCU","operator":"QA",
                      "recorded_at":"2026-01-01T10:00:00"}.items():
            bench.fields[k].setText(val)
        bench.save()
        self.assertEqual(bench.result(),QDialog.DialogCode.Accepted,bench.notice.text())
        obs=records_snapshot(f,rev)["bench"][0]
        self.assertAlmostEqual(obs["value"],24.05)
        self.assertEqual(obs["assessment"]["state"],"达标")
        with patch("product_ui.ReviewDialog.execute",return_value="") as run:
            dialog.runbutton.click()
            run.assert_called_once()
        dialog.close()
