from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import shutil
import subprocess
import sys
from unittest.mock import patch
import zipfile

from acceptance import Acceptance
from engineering import Engineering
from hub import Library
from kicad_review import sha256
import product_flow as flow_api
from product_delivery import switch_screen
from product_engine import CALC,RECIPE,read,stage_result
from product_records import board_id,records_snapshot,register_data,waveform
from product_release import compact_diff,production,verify_zip


class ProductFixture(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.lib=Library(self.root/"db",self.root/"tools")
        self.addCleanup(self.lib.db.close)
        self.ac=Acceptance(self.lib.db)
        self.flow=Engineering(self.lib,self.ac)
        self.project=self.lib.add_project("验证")
        self.rev=self.ac.new_revision(self.project,"A")
        self.p=Path(self.flow.revision(self.rev)["root"])/"board.kicad_pro"
        self.p.write_text("{}",encoding="utf-8")
        self.p.with_suffix(".kicad_sch").write_text("(kicad_sch)",encoding="utf-8")
        self.p.with_suffix(".kicad_pcb").write_text("(kicad_pcb)",encoding="utf-8")
        self.flow.bind(self.rev,self.p)
        self.board=sha256(self.p.with_suffix(".kicad_pcb"))
        self.q=dict(code="DC",title="输出电压",point="J1/GND",condition="满载",unit="V",minimum=4.8,maximum=5.2,
                    method="measurement",source="测试规格")
        self.flow.put_requirements(self.rev,[self.q])
        self.file=self.root/"scope.csv"
        self.file.write_text("Time_s,CH1_V\n0,4\n0.1,4\n0.3,6\n1,5\n",encoding="utf-8")
        self.bench=dict(kind="bench",source_file=self.file.name,board_sha256=self.board,recorded_at="2026-01-01T09:00:00",
                        operator="测试用例",requirement="DC",sample="TEST-SN",instrument="测试仪器",probe="测试探头",
                        point="J1/GND",condition="满载",firmware="无 MCU",time_column="Time_s",channel="CH1_V",
                        raw_unit="V",statistic="mean",window_s=[.1,.3])

    def save(self,obj):
        return register_data(self.flow,self.rev,obj["kind"],obj,self.file)

    def test_independent_board_report_selection_and_integrity(self):
        import json
        from project_report import export,register_board_report
        source=self.p.with_name("板级报告.html");source.write_text("<html>board review</html>",encoding="utf-8")
        package=self.p.with_name("证据.zip")
        manifest=dict(schema="hardware-workbench.board-evidence.v1",board_sha256=self.board,report=source.name,files={source.name:sha256(source)})
        with zipfile.ZipFile(package,"w") as z:
            z.write(source,source.name);z.writestr("证据清单.json",json.dumps(manifest,ensure_ascii=False))
        entry=register_board_report(self.flow,self.rev,source,package)
        self.assertEqual(verify_zip(package),manifest)
        self.assertEqual(register_board_report(self.flow,self.rev,source,package),entry)
        self.assertEqual(export(self.flow,project=self.project)["report"],str(source))
        copied=self.root/"导出.html"
        self.assertFalse(export(self.flow,revision=self.rev,run=entry["run"],output=copied)["production_ready"])
        self.assertEqual(sha256(copied),sha256(source))
        package.write_bytes(package.read_bytes()+b"changed")
        with self.assertRaisesRegex(ValueError,"发生变化"):export(self.flow,revision=self.rev)

    def test_capture_windows_bandwidth_units_and_immutable_archive(self):
        a=self.save(self.bench)
        self.assertEqual(a["value"],5.)
        self.assertAlmostEqual(waveform(self.file,{**self.bench,"window_s":[.2,.3]})[0],5.5)
        self.assertAlmostEqual(waveform(self.file,{**self.bench,"statistic":"response_s","threshold":5,
                               "trigger_s":.15,"edge":"rising"})[0],.05)
        padded=self.root/"aligned.csv"
        padded.write_text("Time_s,CH1_V\n-1,NaN\n0,4\n0.1,5\n0.3,6\n1,NaN\n")
        self.assertAlmostEqual(waveform(padded,self.bench)[0],5.5)
        with self.assertRaises(ValueError):waveform(padded,{**self.bench,"window_s":[-.5,.3]})
        with self.assertRaises(ValueError):self.save({**self.bench,"raw_unit":"A"})
        with self.assertRaises(ValueError):self.save({**self.bench,"sample":"TEST-OTHER"})
        q={**self.q,"code":"RIP","unit":"Vpp","condition":"满载，20 MHz 带宽","minimum":None,"maximum":.1}
        self.flow.put_requirements(self.rev,[q])
        ripple={**self.bench,"requirement":"RIP","condition":q["condition"],"statistic":"pp"}
        with self.assertRaises(ValueError):self.save(ripple)
        self.assertEqual(self.save({**ripple,"bandwidth_Hz":2e7})["assessment"]["state"],"超限")
        self.file.write_text("changed")
        self.assertTrue(records_snapshot(self.flow,self.rev)["bench"][0]["intact"])
        Path(a["archive"]).write_text("changed")
        self.assertFalse(records_snapshot(self.flow,self.rev)["bench"][0]["intact"])
        with self.assertRaises(ValueError):board_id(self.flow,self.rev,"0"*64)

    def test_switch_models_require_the_same_energy_conditions(self):
        cfg=flow_api.preset("buck48-r04","generate")
        cfg["rails"][1]["voltage_V"]=12
        with self.assertRaises(ValueError):flow_api.configure(self.flow,self.rev,cfg)
        case=dict(V=400,A=10,Tj_C=100,Rg_ohm=5,Vg_on=15,Vg_off=0)
        c=dict(part="筛选测试",family="IGBT",source="数值测试用例",worst_V=450,rated_V=650,peak_A=15,rated_A_at_case=25,
               energy_conditions=case,case_conditions=case,vce_hot_V=1.5,device_avg_A=4,eon_J=.0002,eoff_J=.0003,
               fs_Hz=20000,Qg_C=90e-9,case_C=65,Rth_jc_K_W=.6,Tj_max_C=150)
        model=switch_screen(c)
        self.assertEqual((model["conduction_W"],model["switching_W"]),(6,10))
        self.assertAlmostEqual(model["stress"]["junction_C"]["value"],74.6)
        self.assertEqual(switch_screen({**c,"family":"MOSFET","rds_hot_ohm":.05,"device_rms_A":8})["conduction_W"],3.2)
        self.assertNotIn("switching_W",switch_screen({**c,"energy_conditions":{**case,"Rg_ohm":8}}))
        self.assertEqual(switch_screen({**c,"worst_V":700})["state"],"超限")

    def test_initial_and_postlayout_corner_evidence_remain_independent(self):
        calc=self.root/"calculation"
        shutil.copytree(RECIPE/CALC,calc)
        args=[sys.executable,"-B",str(calc/"calculate.py")]
        subprocess.run(args,check=True,capture_output=True)
        before=sha256(calc/"corner_screen.csv")
        subprocess.run([*args,"--pcb",self.p.with_suffix(".kicad_pcb"),"--output-series-ohm","0.005",
                        "--output-series-henry","9e-9"],check=True,capture_output=True)
        self.assertEqual(sha256(calc/"corner_screen.csv"),before)
        self.assertNotEqual(sha256(calc/"corner_post_layout.csv"),before)

    def test_real_capture_gate_release_refresh_and_tamper(self):
        a=flow_api.arguments(self.flow,self.rev)
        # Small deterministic native-adapter replacements isolate certificate and revision logic.
        from contextlib import ExitStack
        import product_design,product_delivery
        calls=[]
        def simple(r):
            calls.append(r.stage)
            out=r.output(r.stage+"/proof.json",{"test_stage":r.stage})
            if r.stage=="design":
                return stage_result("测试图板",[out],board_sha256=self.board)
            return stage_result("测试适配器",[out])
        with ExitStack() as stack:
            for mod,names in ((product_design,("architecture","design","check_cad","parasitics","simulate","thermal")),
                              (product_delivery,("parts","mechanical","firmware","fabrication"))):
                for name in names:stack.enter_context(patch.object(mod,name,simple))
            path=flow_api.execute(a,until="design")
            self.assertEqual(read(path)["state"],"checkpoint")
            flow_api.execute(a,resume=path.parent.name)
            self.assertEqual(calls.count("design"),1)
            with self.assertRaises(ValueError):production(self.flow,self.rev,path.parent.name,"测试用例")
            original=read(path)
            v=original["stages"]["validation"]["result"]
            self.assertEqual(v["matrix"][0]["assessment"]["state"],"待验证")
            self.save(self.bench)
            gate=next(g for g in v["gates"] if g["id"]=="qualification/scope")
            base=dict(board_sha256=self.board,recorded_at="2026-01-01",source_file=self.file.name,operator="测试用例")
            self.save({**base,"kind":"review","gate":gate["id"],"gate_sha256":gate["sha256"],"decision":"accepted","basis":"测试范围"})
            self.save({**base,"kind":"feedback","ticket":"QA1","sample":"TEST-SN","lot":"TEST-LOT","event":"first_article",
                       "state":"closed","description":"仅验证签发逻辑"})
            new=flow_api.refresh_evidence(flow_api.arguments(self.flow,self.rev),path.parent.name)
            latest=read(new)
            self.assertEqual(len(calls),10)
            self.assertTrue(latest["stages"]["validation"]["result"]["production_ready"])
            self.assertFalse(read(path)["stages"]["validation"]["result"]["production_ready"])
            from project_report import NAME,export,select_run
            report=export(self.flow,project=self.project)
            self.assertEqual(report["run"],new.parent.name)
            self.assertIn("TEST-SN",Path(report["report"]).read_text(encoding="utf-8"))
            self.assertEqual(sha256(Path(report["report"])),verify_zip(new.parent/"工程评审包.zip")["files"][NAME])
            other=self.ac.new_revision(self.project,"下一版")
            with self.assertRaises(ValueError):select_run(self.flow,revision=other)
            self.assertEqual(select_run(self.flow,project=self.project)[1]["revision"]["id"],self.rev)
            issued=production(self.flow,self.rev,new.parent.name,"单元测试用例")
            self.assertTrue(Path(issued["path"]).is_file())
            self.assertFalse(compact_diff(path.parent,new.parent)["parts"])
            archive=new.parent/"工程评审包.zip"
            self.assertTrue(verify_zip(archive)["production_ready"])
            with zipfile.ZipFile(archive,"a") as package:package.writestr("unexpected","1")
            with self.assertRaises(ValueError):verify_zip(archive)
            with self.assertRaises(ValueError):production(self.flow,self.rev,new.parent.name,"测试用例")
            (new.parent/NAME).write_text("changed",encoding="utf-8")
            with self.assertRaises(ValueError):export(self.flow,revision=self.rev,run=new.parent.name)

    def test_portable_html_escapes_project_and_scope_text(self):
        from project_report import render
        text=render(self.root,{"id":"run","started":"2026-11-29","revision":{"project_name":"<script>X</script>","code":"A"},
            "profile":{"template":"kicad"},"stages":{"validation":{"title":"验收","state":"done","result":{
            "board_sha256":self.board,"gates":[{"state":"待关闭","description":"端口 <J1>"}],"matrix":[],"production_ready":False}}}})
        self.assertNotIn("<script>",text)
        self.assertIn("&lt;J1&gt;",text)
        self.assertIn('href="#criteria"',text)

    def test_dependency_failure_is_retried_and_gates_regenerated(self):
        a=flow_api.arguments(self.flow,self.rev)
        with patch("product_design.architecture",side_effect=ValueError("预算缺失")):
            p=flow_api.execute(a,until="design")
        self.assertEqual(read(p)["stages"]["design"]["state"],"blocked")
        with patch("product_design.architecture",return_value=stage_result("修正预算")):
            flow_api.execute(a,resume=p.parent.name,until="design")
        self.assertEqual(read(p)["stages"]["design"]["state"],"done")
        self.p.with_suffix(".kicad_pcb").write_text("modified")
        with self.assertRaises(ValueError):flow_api.execute(a,resume=p.parent.name,until="cad")
