"""Desktop entry for running the product graph and registering scope captures."""
import csv
from functools import partial
from pathlib import Path
import sqlite3
from zipfile import BadZipFile

from PySide6.QtCore import Qt
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QComboBox,QDialog,QFileDialog,QFormLayout,QHBoxLayout,QHeaderView,QInputDialog,
                               QLineEdit,QMessageBox,QScrollArea,QTableWidget,QTableWidgetItem,QTextBrowser,QVBoxLayout,QWidget)
from appearance import button,label
from dialogs import footer,row
from engineering_ui import ReviewDialog
from kicad_review import sha256,timestamp
from product_engine import history,read
import product_flow as flow_api
import power_workflow
from product_records import register,register_data
from product_release import production


class PowerWorkflowDialog(QDialog):
    def __init__(self,flow,revision=None,parent=None):
        super().__init__(parent)
        self.flow,self.revision=flow,revision
        self.guide=power_workflow.revision_guide(flow,revision) if revision is not None else read(power_workflow.GUIDE)
        self.setWindowTitle("AI 电源设计流程")
        layout=QVBoxLayout(self)
        context=self.guide.get("project_context",{})
        if context:
            layout.addWidget(label(context["project_name"]+"　·　"+context["revision_code"],"section",True))
        view=QTextBrowser()
        view.setMarkdown(power_workflow.as_markdown({k:v for k,v in self.guide.items() if k!="project_context"}))
        layout.addWidget(view,1)
        self.notice=label("","muted",True)
        layout.addWidget(self.notice)
        self.copy_button=button("复制给 AI",self.copy_guide,"primary")
        self.template_button=button("导出 HTML 报告模板",self.save_template)
        actions=QHBoxLayout()
        actions.addWidget(self.copy_button);actions.addWidget(self.template_button)
        if context:
            self.enable_button=button("本版采用流程",self.enable)
            self.enable_button.setDisabled(context["workflow_enabled"])
            actions.addWidget(self.enable_button)
            decisions=context.get("dispositions",[])
            self.notice.setText("　".join(item["reason"] for item in decisions))
        actions.addStretch()
        layout.addLayout(actions)
        layout.addLayout(row(button("查看正式规范",self.open_specification),button("导出报告数据",self.save_input),
                             button("从数据生成报告",self.render_input)))
        screen=self.screen().availableGeometry()
        self.resize(min(850,screen.width()-24),min(660,screen.height()-45))

    def copy_guide(self):
        QApplication.clipboard().setText(power_workflow.format_guide(self.guide,"markdown"))
        self.notice.setText("已复制设计流程、报告结构及本次选定的项目资料。")

    def save_template(self):
        path,_=QFileDialog.getSaveFileName(self,"导出电源工程报告模板","电源工程报告模板.html","HTML (*.html)")
        if path:
            try:
                power_workflow.save_text(path,power_workflow.report_template(self.guide))
                self.notice.setText("已保存　"+path)
            except OSError as exc:self.notice.setText(str(exc))

    def open_specification(self):
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(power_workflow.specification(self.guide))))
        except (ValueError,OSError) as exc:self.notice.setText(str(exc))

    def save_input(self):
        path,_=QFileDialog.getSaveFileName(self,"导出本版数据模板","report.json","JSON (*.json)")
        if path:
            try:power_workflow.save_text(path,power_workflow.format_guide(self.guide,"input"))
            except OSError as exc:self.notice.setText(str(exc))
            else:self.notice.setText("已保存报告数据模板　"+path)

    def render_input(self):
        from power_report import render_file
        from project_report import report_name
        source,_=QFileDialog.getOpenFileName(self,"选择本版报告数据","","JSON (*.json)")
        if not source:return
        try:
            data=read(Path(source))
            ctx=self.guide.get("project_context",{})
            if ctx and (data["project"]!=ctx["project_name"] or data["revision"]!=ctx["revision_code"] or
                        ctx.get("board_sha256") and data["board_sha256"]!=ctx["board_sha256"]):
                raise ValueError("所选数据与当前项目、板次或 PCB 摘要不一致。")
            name=report_name({"project_name":data["project"],"code":data["revision"]})
            target,_=QFileDialog.getSaveFileName(self,"保存单项目工程报告",str(Path(source).with_name(name)),"HTML (*.html)")
            if not target:return
            audit=render_file(self.guide,source,target)
            self.notice.setText(f'{audit["status"]}　待闭环 {len(audit["gaps"])} 项　{target}')
        except (ValueError,OSError,KeyError,TypeError) as exc:self.notice.setText(str(exc))

    def enable(self):
        try:
            flow_api.use_power_workflow(self.flow,self.revision)
            self.guide["project_context"]["workflow_enabled"]=True
            self.enable_button.setDisabled(True)
            self.notice.setText("本版后续运行将归档设计流程，并采用电源工程报告模板。")
        except (ValueError,OSError,sqlite3.Error) as exc:self.notice.setText(str(exc))


def show_power_workflow(flow,revision,parent):
    try:
        PowerWorkflowDialog(flow,revision,parent).exec()
    except (ValueError,KeyError,OSError,sqlite3.Error,BadZipFile) as exc:
        QMessageBox.warning(parent,"AI 电源设计流程",str(exc))


class BenchDialog(QDialog):
    def __init__(self,flow,revision,record,file,parent):
        super().__init__(parent)
        self.setWindowTitle("登记示波器实测")
        self.flow,self.rev,self.file=flow,revision,file
        self.board=record.get("stages",{}).get("design",{}).get("result",{}).get("board_sha256")
        cad=flow.plan(revision)["cad"]
        if not self.board and cad:self.board=sha256(Path(cad).with_suffix(".kicad_pcb"))
        outer=QVBoxLayout(self)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        box=QWidget()
        form=QFormLayout(box)
        self.spec=QComboBox()
        for q in flow.requirements(revision):
            if q["method"]=="measurement":self.spec.addItem(q["code"]+"　"+q["title"],q)
        form.addRow("验收规格",self.spec)
        self.condition=label("","muted",True)
        form.addRow(self.condition)
        self.spec.currentIndexChanged.connect(self.update_condition)
        self.update_condition()
        with file.open(encoding="utf-8-sig",newline="") as f:cols=next(csv.reader(f),[])
        self.time,self.channel=QComboBox(),QComboBox()
        for c in cols:
            self.time.addItem(c)
            self.channel.addItem(c)
        if "Time_s" in cols:self.time.setCurrentText("Time_s")
        channels=[c for c in cols if c!=self.time.currentText() and c.casefold()!="index"]
        if channels:self.channel.setCurrentText(channels[0])
        form.addRow("时间列（秒）",self.time)
        form.addRow("采样通道",self.channel)
        self.stat=QComboBox()
        for name,key in (("时间加权均值","mean"),("峰峰值","pp"),("最小值","min"),("最大值","max"),("触发至响应时间","response_s")):
            self.stat.addItem(name,key)
        form.addRow("统计量",self.stat)
        self.fields={}
        for key,title,default in (("sample","样机 SN",""),("instrument","仪器型号及编号",""),("probe","探头及倍率",""),
                                 ("operator","测试人",""),("recorded_at","采集时间",""),("firmware","固件版本或无 MCU",""),
                                 ("raw_unit","采样值单位","V"),("a","时间窗起点（秒）",""),("b","时间窗终点（秒）",""),
                                 ("bandwidth_Hz","仪器带宽（Hz）",""),("trigger_s","响应测量触发时刻（秒）",""),
                                 ("threshold","响应测量阈值","")):
            edit=QLineEdit(default)
            self.fields[key]=edit
            form.addRow(title,edit)
        self.edge=QComboBox()
        self.edge.addItem("上升","rising")
        self.edge.addItem("下降","falling")
        form.addRow("响应边沿",self.edge)
        scroll.setWidget(box)
        outer.addWidget(scroll)
        self.notice=label("","warning",True)
        outer.addWidget(self.notice)
        outer.addWidget(footer(self,"归档并计算",self.save))
        bounds=self.screen().availableGeometry()
        self.resize(min(570,bounds.width()-30),min(700,bounds.height()-45))

    def update_condition(self):
        q=self.spec.currentData() or {}
        self.condition.setText("　".join(q[k] for k in ("point","condition") if k in q))

    def save(self):
        try:
            q=self.spec.currentData()
            if not q:raise ValueError("请先为本版登记实物测量指标。")
            obj={k:edit.text().strip() for k,edit in self.fields.items() if edit.text().strip()}
            obj.update(kind="bench",source_file=self.file.name,board_sha256=self.board,requirement=q["code"],
                       point=q["point"],condition=q["condition"],statistic=self.stat.currentData(),raw_unit=obj.get("raw_unit"),
                       channel=self.channel.currentText(),time_column=self.time.currentText(),edge=self.edge.currentData(),
                       window_s=[obj.pop("a",""),obj.pop("b","")])
            register_data(self.flow,self.rev,"bench",obj,self.file)
        except (ValueError,TypeError,OSError,KeyError,sqlite3.Error) as exc:
            self.notice.setText(str(exc))
            return
        self.accept()


class ProductDialog(QDialog):
    def __init__(self,flow,revision,open_path,parent):
        super().__init__(parent)
        self.flow,self.rev,self.open_path=flow,revision,open_path
        self.setWindowTitle("产品全流程")
        layout=QVBoxLayout(self)
        info=flow.revision(revision)
        layout.addWidget(label(info["project_name"]+"　·　"+info["code"],"section",True))
        self.runs=QComboBox()
        self.runs.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.runbutton=button("运行全流程",lambda:self.perform("new"),"primary")
        self.resume=button("续跑",lambda:self.perform("resume"))
        layout.addLayout(row(self.runs,self.runbutton,self.resume,button("AI 电源设计流程",lambda:show_power_workflow(flow,revision,self))))
        self.table=QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels(["环节","执行状态","结果"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.table.setWordWrap(False)
        layout.addWidget(self.table)
        self.note=label("","muted",True)
        layout.addWidget(self.note)
        self.report=button("项目 HTML 报告",self.open_report,"soft")
        self.package=button("打开评审包目录",lambda:self.open_path(self.folder))
        self.refreshbtn=button("更新验收",lambda:self.perform("refresh"))
        layout.addLayout(row(self.report,self.package,self.refreshbtn))
        self.action=QComboBox()
        self.action.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.action.setMinimumContentsLength(10)
        for key,title in (("bench","导入实测 CSV"),("record","导入实测、评审或批次记录 JSON"),("configure","导入产品配置 JSON"),
                          ("generate","使用 48 V / 24 V、20 W BUCK 生成模板"),("qr","使用已绑定的 92 W QR r06 配方"),
                          ("run-report","打开本次评审文件索引"),("export","将可编辑图板加入项目文件"),
                          ("pcb","在工作台打开本版 PCB"),("assembly","在工作台打开 Blender 装配"),("release","登记生产放行")):
            self.action.addItem(title,key)
        layout.addLayout(row(self.action,button("执行",self.action_selected)))
        self.runs.currentIndexChanged.connect(self.show_record)
        self.reload()
        bounds=self.screen().availableGeometry()
        self.resize(min(900,bounds.width()-24),min(630,bounds.height()-45))

    def reload(self):
        self.runs.blockSignals(True)
        self.runs.clear()
        for p in sorted(history(self.flow,self.rev).glob("*/product.json"),reverse=True):
            self.runs.addItem(p.parent.name,p)
        self.runs.blockSignals(False)
        self.show_record()

    def show_record(self):
        p=self.runs.currentData()
        self.folder=Path(p).parent if p else None
        self.record=read(p) if p else {}
        stages=self.record.get("stages",{})
        self.table.setRowCount(len(flow_api.STAGES))
        for i,(key,(title,_)) in enumerate(flow_api.STAGES.items()):
            s=stages.get(key,{})
            state={"done":"已执行","failed":"失败","running":"执行中","cancelled":"已取消","blocked":"前置未完成"}.get(s.get("state"),"待运行")
            for col,value in enumerate((title,state,s.get("result",{}).get("summary") or s.get("error",""))):
                cell=QTableWidgetItem(value)
                cell.setToolTip(str(value))
                self.table.setItem(i,col,cell)
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(1)
        from project_report import registered_dir
        self.report.setEnabled(self.record.get("state")=="finished" or not self.record and any(registered_dir(self.flow,self.rev).glob("*.json")))
        self.package.setEnabled(bool(self.folder))
        self.resume.setEnabled(bool(p and self.record["state"]!="finished"))
        self.refreshbtn.setEnabled(bool(p and self.record["state"]=="finished"))
        v=stages.get("validation",{}).get("result",{})
        self.note.setText(v.get("summary") or ("当前正在执行，可刷新查看结果。" if self.record.get("state")=="running" else
                         "选择本版产品配置或 BUCK 生成模板，即可执行。"))

    def perform(self,action):
        try:
            args=flow_api.arguments(self.flow,self.rev)
            runner=partial(flow_api.refresh_evidence,force=True) if action=="refresh" else flow_api.execute
            options=(args,self.record["id"]) if action!="new" else (args,)
            error=ReviewDialog(options,self,runner,"运行产品全流程").execute()
            if error:raise ValueError(error)
        except (ValueError,TypeError,OSError,KeyError,sqlite3.Error) as exc:
            QMessageBox.warning(self,"产品流程",str(exc))
        self.reload()

    def open_report(self):
        from project_report import export
        try:
            saved=export(self.flow,revision=self.rev,run=self.record.get("id"))
            self.open_path(Path(saved["report"]))
        except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
            QMessageBox.warning(self,"项目 HTML 报告",str(exc))

    def action_selected(self):
        key=self.action.currentData()
        try:
            if key=="generate":
                flow_api.set_generator(self.flow,self.rev)
            elif key=="qr":
                from product_qr import sources
                info=self.flow.revision(self.rev)
                cad=self.flow.plan(self.rev)["cad"]
                if not cad:raise ValueError("请先绑定 r06 的 KiCad 工程。")
                sources(Path(info["root"]),cad)
                flow_api.configure(self.flow,self.rev,flow_api.preset("qr92-r06"))
            elif key=="run-report":
                if not self.folder:raise ValueError("此运行尚无评审文件索引。")
                manifest=self.folder/"manifest.json"
                if manifest.is_file() and read(manifest).get("report"):
                    self.open_report()
                elif (self.folder/"工程评审.html").is_file():self.open_path(self.folder/"工程评审.html")
                else:raise ValueError("此运行尚无评审文件索引。")
            elif key=="export":
                result=flow_api.export_design(self.flow,self.rev,self.record.get("id",""))
                self.open_path(Path(result["cad"]).parent)
            elif key in ("pcb","assembly"):
                main=self.parentWidget()
                tools=self.flow.library.tools()
                if key=="assembly":
                    if "mechanical/assembly.blend" not in self.record.get("stages",{}).get("mechanical",{}).get("hashes",{}):
                        raise ValueError("此运行尚无 Blender 装配场景。")
                    target=next((t for t in tools if Path(t["path"]).name.lower()=="blender.exe"),None)
                else:
                    target=next((ed for t in tools for ed in main.kicad_editors(t) if Path(ed["path"]).name.lower()=="pcbnew.exe"),None)
                if not target:raise ValueError("请在软件库登记对应的软件。")
                result=flow_api.export_design(self.flow,self.rev,self.record.get("id",""))
                path=Path(result["scene"]) if key=="assembly" else Path(result["cad"]).with_suffix(".kicad_pcb")
                self.accept()
                main.start_tool(target,path)
                return
            elif key=="release":
                who,ok=QInputDialog.getText(self,"登记生产放行","发布人")
                if ok:
                    result=production(self.flow,self.rev,self.record.get("id",""),who)
                    self.open_path(Path(result["path"]).parent)
            else:
                name,_=QFileDialog.getOpenFileName(self,self.action.currentText(),self.flow.revision(self.rev)["root"],
                                                   "CSV (*.csv)" if key=="bench" else "JSON (*.json)")
                if not name:return
                file=Path(name)
                if key=="bench":
                    BenchDialog(self.flow,self.rev,self.record,file,self).exec()
                elif key=="configure":
                    flow_api.configure(self.flow,self.rev,read(file))
                else:
                    register(self.flow,self.rev,read(file)["kind"],file)
            self.reload()
        except (ValueError,TypeError,OSError,KeyError,sqlite3.Error) as exc:
            QMessageBox.warning(self,"产品流程",str(exc))
