"""Desktop entry for running the product graph and registering scope captures."""
import csv
from functools import partial
from pathlib import Path
import sqlite3
from zipfile import BadZipFile

from PySide6.QtCore import Qt,QEventLoop,QThread
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QComboBox,QDialog,QFileDialog,QFormLayout,QHBoxLayout,QHeaderView,QInputDialog,
                               QLineEdit,QMessageBox,QProgressDialog,QScrollArea,QTableWidget,QTableWidgetItem,QTabWidget,QTextBrowser,QVBoxLayout,QWidget)
from appearance import button,label
from dialogs import footer,row
from engineering_ui import ReviewDialog
from kicad_review import sha256,timestamp
from product_engine import history,read
import product_flow as flow_api
import power_workflow
from product_records import register,register_data
from product_release import production


class ReviewFileTask(QThread):
    """Run only file-based checks here. All database and UI access stays on the GUI thread."""
    def __init__(self,work,parent):
        super().__init__(parent)
        self.work=work
        self.error,self.result=None,None

    def run(self):
        try:
            self.result=self.work()
        except Exception as exc:
            self.error=str(exc) or type(exc).__name__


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
            study=context.get("research")
            entry=context.get("current_delivery")
            if study or entry:
                actions=QHBoxLayout()
                if study:
                    suffix="" if study["same_revision"] else " · 其他板次"
                    actions.addWidget(button("研发验证 "+study["revision"]+suffix,
                        lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(study["report"]))))
                    if study.get("dashboard"):actions.addWidget(button("验证明细",
                        lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(study["dashboard"]))))
                if entry:actions.addWidget(button("当前交付 "+entry["revision"],
                    lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(entry["report"]))))
                actions.addStretch()
                layout.addLayout(actions)
        view=QTextBrowser()
        view.setOpenLinks(False)
        view.anchorClicked.connect(lambda url:self.help_view(url.fileName()))
        view.setMarkdown(power_workflow.as_markdown({k:v for k,v in self.guide.items() if k!="project_context"}))
        layout.addWidget(view,1)
        self.notice=label("","muted",True)
        layout.addWidget(self.notice)
        self.copy_button=button("复制给 AI",self.copy_guide,"primary")
        self.template_button=button("导出 HTML 报告模板",self.save_template)
        actions=QHBoxLayout()
        actions.addWidget(self.copy_button)
        actions.addWidget(button("查看正式规范",self.open_specification))
        actions.addWidget(button("验证与回填说明",lambda:self.help_view("验证与回填.md")))
        if context:
            self.enable_button=button("本版采用流程",self.enable)
            self.enable_button.setDisabled(context["workflow_enabled"])
            actions.addWidget(self.enable_button)
            decisions=context.get("dispositions",[])
            self.notice.setText("　".join([item["reason"] for item in decisions]+[context.get("research_issue","")]).strip())
        actions.addStretch()
        layout.addLayout(actions)
        steps=QTabWidget()
        def tab(title,hint,*buttons):
            w=QWidget()
            box=QVBoxLayout(w)
            box.addWidget(label(hint,"muted",True))
            for fields in buttons:
                line=QHBoxLayout()
                for field in fields:line.addWidget(field,1)
                box.addLayout(line)
            steps.addTab(w,title)
        tab("01　模型与范围","先填两份模板，用同版原件生成模型标识。确认工况、窗口与限值后再冻结范围。",
            [button("导出验证计划",self.save_plan),button("导出模型输入",partial(self.save_plan,"model")),
             button("绑定模型原件",partial(self.model_action,True))],
            [button("复查模型输入",partial(self.model_action,False)),button("冻结范围",partial(self.run_qualification,"freeze")),
             button("对比范围",partial(self.run_qualification,"against"))])
        tab("02　工况与样机","按计划复核仿真记录。样机表可以提前导出，临时对照不会改变已归档的结论。",
            [button("复核验证包",self.inspect_plan),button("导出工况表",partial(self.run_qualification,"matrix")),
             button("导出待闭环清单",partial(self.run_qualification,"actions"))],
            [button("封装验证证据",partial(self.run_qualification,"seal")),button("导出待测表",self.export_bench),button("对照实测",self.preview_bench)])
        reports=[self.template_button,button("导出报告数据",self.save_input),
                 button("从数据生成报告",self.render_input)]
        transfer=[button("导出离线复核包",partial(self.review_package,True)),button("校验复核包",partial(self.review_package,False))]
        if context:transfer.insert(0,button("登记研发报告",self.register_study))
        tab("03　报告与交接","研发报告与当前交付分别登记。离线复核从包内原件重建报告，不改变签发状态。",reports,transfer)
        layout.addWidget(steps)
        screen=self.screen().availableGeometry()
        self.resize(min(850,screen.width()-24),min(660,screen.height()-45))

    def help_view(self,name):
        if name=="模型输入模板.json":return self.save_plan("model")
        if name=="资格核查模板.json":return self.save_plan()
        if name==Path(power_workflow.SPEC).name:return self.open_specification()
        folder=power_workflow.GUIDE.parent
        paths=["验证与回填.md",*self.guide.get("pcb_review",{}).values()]
        doc=next((folder/p for p in paths if Path(p).name==name),None)
        if not doc or not doc.is_file():
            self.notice.setText("请通过导出功能或便携版的 workflow 目录查看　"+name)
            return
        if doc.suffix.lower()!=".md":
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(doc)))
            return
        help_dialog=QDialog(self)
        help_dialog.setWindowTitle(doc.stem)
        view=QTextBrowser()
        view.setSearchPaths([str(doc.parent)])
        view.setOpenExternalLinks(True)
        view.setMarkdown(doc.read_text("utf-8-sig"))
        QVBoxLayout(help_dialog).addWidget(view)
        help_dialog.resize(self.size())
        help_dialog.exec()
        help_dialog.deleteLater()

    def review_package(self,create,*_):
        from power_package import build,verify
        context=self.guide.get("project_context",{})
        study=context.get("research") or {}
        title="导出离线复核包" if create else "校验复核包"
        start=study.get("input","") if study.get("same_revision") else ""
        source,_=QFileDialog.getOpenFileName(self,"选择工程报告输入" if create else "选择离线复核包",
                start if create else (str(Path(start).parent) if start else ""),"JSON (*.json)" if create else "ZIP (*.zip)")
        if not source:return
        path=Path(source)
        def same(data):
            return not context or (data['project']==context['project_name'] and data['revision']==context['revision_code']
                    and (not context.get('board_sha256') or data['board_sha256']==context['board_sha256']))
        target=None
        if create:
            try:
                from power_qualification import read as report_input
                if not same(report_input(path)):raise ValueError("报告输入与所选项目、板次或图板不一致。")
            except (OSError,ValueError,KeyError,TypeError) as exc:
                self.notice.setText(str(exc))
                return
            target,_=QFileDialog.getSaveFileName(self,"保存独立复核包",str(path.with_name("工程复核包.zip")),"ZIP (*.zip)")
            if not target:return
        data=self.file_task(title,"正在核对证据并逐字节重建报告…",partial(build,path,target) if create else partial(verify,path))
        if data is None:return
        current="本版" if context and same(data) else ("其他项目或板次" if context else "离线")
        result=f"{current}复核包已重建一致　{data['project']} · {data['revision']} · {data['status']}"
        if data.get("planned") is not None:
            result+=f"　记录 {data['observed']}/{data['planned']} 组，待闭环 {data['open_count']} 项，待测 {data['missing_bench']} 条"
        self.notice.setText(result)
        dialog=QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setText(result)
        dialog.setInformativeText("本次只核对归档及报告一致性。未更改在研、交付和签发状态。")
        dialog.setDetailedText(data['file']+"\nSHA-256　"+data['sha256']+f"\n{data['members']} 个压缩包条目")
        dialog.exec()

    def file_task(self,title,message,work):
        busy=QProgressDialog(message,"",0,0,self)
        busy.setCancelButton(None)
        busy.setWindowTitle(title)
        busy.setWindowModality(Qt.WindowModality.ApplicationModal)
        busy.setWindowFlags(Qt.WindowType.Dialog|Qt.WindowType.CustomizeWindowHint|Qt.WindowType.WindowTitleHint)
        busy.setMinimumDuration(450)
        busy.setValue(0)
        loop=QEventLoop()
        job=ReviewFileTask(work,self)
        job.finished.connect(loop.quit,Qt.ConnectionType.QueuedConnection)
        job.start()
        loop.exec()
        job.wait()
        busy.reset()
        busy.close()
        busy.deleteLater()
        job.deleteLater()
        if job.error:
            self.notice.setText("复核失败　"+job.error)
            return None
        return job.result

    def save_plan(self,kind=None,*_):
        is_model=kind=="model"
        path,_=QFileDialog.getSaveFileName(self,"导出模型输入" if is_model else "导出同版验证计划",
                                          "模型输入.json" if is_model else "计划草稿.json","JSON (*.json)")
        if path:
            try:
                if Path(path).exists() or Path(path).suffix.lower()!=".json":raise ValueError("请为模板指定未使用的 JSON 文件名。")
                power_workflow.save_text(path,power_workflow.format_guide(self.guide,"model" if is_model else "qualification"))
            except (OSError,ValueError) as exc:self.notice.setText(str(exc))
            else:self.notice.setText("已导出　"+path)

    def model_action(self,create,*_):
        from types import SimpleNamespace
        import power_model
        from power_qualification import read as load_plan
        source,_=QFileDialog.getOpenFileName(self,"选择验证计划 JSON","","JSON (*.json)")
        if not source:return
        try:
            path=Path(source)
            data=load_plan(path)
            context=self.guide.get('project_context',{})
            if context and (data['project']!=context['project_name'] or data['revision']!=context['revision_code']
                     or context.get('board_sha256') and data['board_sha256']!=context['board_sha256']):
                raise ValueError('请导出当前图板对应的计划。')
            draft=dest=None
            if create:
                draft,_=QFileDialog.getOpenFileName(self,"选择已填写原件相对路径的模型输入",str(path.parent),"JSON (*.json)")
                if not draft:return
            folder=QFileDialog.getExistingDirectory(self,"选择原件所在证据源目录",str(path.parent))
            if not folder:return
            if create:
                dest,_=QFileDialog.getSaveFileName(self,"另存已绑定的新计划",str(path.with_name("qualification.json")),"JSON (*.json)")
                if not dest:return
            info,_=power_model.command(SimpleNamespace(input=path,source=folder,draft=draft,output=dest))
            label="已绑定" if create else "已复核"
            self.notice.setText(f"{label} {len(info['references'])} 件模型原件　{info['model_id'][:12]}　{info['plan']}")
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:self.notice.setText(str(exc))

    def register_study(self):
        from power_research import register as register_report
        source,_=QFileDialog.getOpenFileName(self,"选择项目研发验证子目录内的报告输入","","JSON (*.json)")
        if not source:return
        try:
            path=Path(source)
            data=read(path)
            item=data.get("evidence",{}).get("验证明细")
            dashboard=path.parent/item["path"] if item else None
            result=register_report(self.flow,self.revision,path,dashboard)
            self.guide=power_workflow.revision_guide(self.flow,self.revision)
            self.notice.setText(f'已登记研发验证 {result["revision"]}，{result["observed"]}/{result["planned"]} 组。当前交付不变。重新打开本窗口查看最新入口。')
        except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,BadZipFile) as exc:self.notice.setText(str(exc))

    def scope_action(self,mode,path):
        from types import SimpleNamespace
        from power_scope import command
        if mode=="freeze":
            file,_=QFileDialog.getSaveFileName(self,"保存新的复验范围快照",str(path.with_name("范围快照.json")),"JSON (*.json)")
        else:
            file,_=QFileDialog.getOpenFileName(self,"选择原范围快照",str(path.parent),"JSON (*.json)")
        if not file:return
        result,code=command(SimpleNamespace(input=path,freeze=Path(file) if mode=="freeze" else None,
                                             against=Path(file) if mode=="against" else None))
        if mode=="freeze":
            msg=f'已冻结 {result["planned"]} 组，未覆盖工况 {len(result["uncovered"])} 组，未覆盖领域 {len(result["missing_domains"])} 个。'
            details=[result["sha256"],"工况　"+"、".join(result["uncovered"]),"领域　"+"、".join(result["missing_domains"])]
        else:
            msg=("范围已变更" if code else "范围一致")+f'。当前共 {result["planned"]} 组。'
            details=[result["before"],result["after"],*result["fields"]]
            for group,d in result["changes"].items():
                for k,label in (("removed","删除"),("added","增加"),("changed","改动")):
                    if d[k]:details.append(group+"　"+label+"　"+"、".join(d[k]))
                if d.get("order_changed"):details.append(group+"　顺序变化")
        self.notice.setText(msg)
        dialog=QMessageBox(self)
        dialog.setWindowTitle("复验范围")
        dialog.setText(msg)
        dialog.setDetailedText("\n".join(details))
        dialog.exec()

    def inspect_plan(self):
        self.run_qualification("check")

    def export_bench(self):
        self.run_qualification("template")

    def preview_bench(self):
        self.run_qualification("preview")

    def run_qualification(self,mode,*_):
        from power_qualification import qualify,read as plan_data
        from power_bench import template
        study=self.guide.get("project_context",{}).get("research") or {}
        default=study.get("plan","") if study.get("same_revision") else ""
        source,_=QFileDialog.getOpenFileName(self,"选择验证计划 JSON",default,"JSON (*.json)")
        if not source:return
        try:
            path=Path(source)
            plan=plan_data(path)
            context=self.guide.get("project_context",{})
            if context and (plan["project"]!=context["project_name"] or plan["revision"]!=context["revision_code"]
                            or context.get("board_sha256") and plan["board_sha256"]!=context["board_sha256"]):
                raise ValueError("验证计划与所选项目或板次不一致。")
            if mode in ("freeze","against"):return self.scope_action(mode,path)
            if mode=="seal":
                from types import SimpleNamespace
                from power_qualification import command
                if plan["package"].get("sha256"):raise ValueError("该计划已封包，请选未归档的计划。")
                snap,_=QFileDialog.getOpenFileName(self,"选择求解前的范围快照",str(path.parent),"JSON (*.json)")
                if not snap:return
                folder=QFileDialog.getExistingDirectory(self,"选择专用证据源目录，核对全部文件并回填计划中的 ZIP 摘要",str(path.parent))
                if not folder:return
                args=SimpleNamespace(input=path,expect_plan=Path(snap),seal_source=Path(folder),matrix=None,actions=None,
                                     output=None,bench=None,bench_template=None,require_complete=False)
                result=self.file_task("封装验证证据","核对冻结范围、原件、工况和样机记录…",partial(command,args))
                if result is None:return
                info=result[0]
                self.notice.setText(f"证据已封装并回填计划　记录 {info['observed']}/{info['planned']} 组，待闭环 {info['pending']} 项。")
                return
            csv=None
            if mode=="preview":
                csv,_=QFileDialog.getOpenFileName(self,"选择实测表，仅作预览",str(path.parent),"CSV (*.csv)")
                if not csv:return
            if mode=="template":
                from power_scope import inspect
                if not inspect(plan)['bench']:raise ValueError("请先在计划中列出样机待测点。")
            else:
                a=self.file_task("全流程验证","正在逐项核对判断依据和工况记录…",partial(qualify,path,csv))
                if a is None:return
            if mode in ("template","matrix","actions"):
                import power_review
                label={"template":"空白待测表","matrix":"工况与裕量","actions":"待闭环清单"}[mode]
                name,_=QFileDialog.getSaveFileName(self,"保存"+label,str(path.with_name(label+".csv")),"CSV (*.csv)")
                if not name:return
                if Path(name).exists() or Path(name).suffix.lower()!=".csv":raise ValueError("请另取新 CSV 文件名。")
                body=template(plan) if mode=="template" else getattr(power_review,"tasks" if mode=="actions" else "matrix")(plan,a)
                power_workflow.save_text(name,body)
                self.notice.setText("已导出"+label+"　"+name)
                return
            b=a.get("preview_only",a["bench"])
            brief=f'{a["observed"]}/{a["planned"]} 组记录 · 待闭环 {len(a["open"])} 项 · 待实测 {len(b["missing"])} 项'
            if csv:brief+=f' · 实测异常或待判 {len(b["conflicts"])} 项 · 仅预览'
            self.notice.setText(brief)
            dialog=QMessageBox(self)
            dialog.setWindowTitle("全流程验证")
            dialog.setText(brief)
            lines=[v["issue"] for v in a["open"]]
            if csv:lines=[r["id"]+"　"+r["state"] for r in b["rows"]]+[r["group"]+"　"+r["state"] for r in b["calibration"]]+lines
            dialog.setDetailedText("\n".join(lines) or "本次验证包无待闭环项。样机签发单独办理。")
            dialog.exec()
        except (ValueError,OSError,KeyError,TypeError,BadZipFile) as exc:self.notice.setText(str(exc))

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
            audit=self.file_task("工程报告","正在核对数据并生成报告…",partial(render_file,self.guide,source,target))
            if audit is None:return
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
