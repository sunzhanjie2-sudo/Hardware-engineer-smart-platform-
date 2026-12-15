# 硬件工程师智能平台

面向 Windows 的本地硬件研发工作台。把 KiCad、LTspice、Elmer、Blender、开关电源设计软件和测试工具放进同一个项目入口，按板次管理工程文件、工况、仿真、实测和交付。工程师用桌面界面，AI 用同一套流程和本地命令行。

[下载 Windows x64 便携版](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.2.0/Hardware-Engineer-Smart-Platform-Windows-x64.zip) · [下载 AI 工作流包](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.2.0/power-workflow-v3.0.zip) · [空白报告 V1.2](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.2.0/power-report-template-v1.2.html) · [发行说明与 SHA-256](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/tag/v1.2.0)

## v1.2.0 重点更新

- **电源设计流程 V3.0**。从需求与失效后果到同版样机校准，共 16 步。求解前绑定原件并冻结验证范围，变更后对比影响项。研发验证和当前交付可分别查询。[阅读完整流程](docs/workflow/AI设计流程.md) · [验证与回填](recipes/power-supply/验证与回填.md)
- **报告模板 V1.2**。沿用 r08 图式、十章与两个附录。可在 PCB 层叠里查看器件和模型来源，区分真实模型、封装示意与缺失模型。数字电源就绪启动与母线冷启动分别判读。[空白报告源文件](docs/power-report-template-v1.2.html)
- **PCB 审查**。88 项检查含 34 项安规专题。按板次与拓扑选用，保留判据、证据和复验结果。[设计要点](recipes/power-supply/pcb-review/references/power-pcb-layout.md) · [安规记录](recipes/power-supply/pcb-review/references/power-pcb-safety.md) · [Excel 审查清单](recipes/power-supply/pcb-review/assets/电源PCB设计审查清单-v1.1.xlsx)
- **92 W QR 研发复验**。便携包内打开 `示例/92W-QR/验证明细.html`，可离线浏览 r10 的 222 个工况、裕量、超限与待实测项。该示例是数值评审，不能作为生产签发依据。[复验方法和边界](examples/qr92_v3/README.md)

![硬件工程师智能平台界面](界面预览.png)

## 上手

1. 完整解压便携包到可写目录，双击 `硬件工程师智能平台.exe`。首次运行会建立本地「平台数据」。
2. 在「软件库」登记此电脑上的工具。可嵌入的软件在「软件工作区」以标签打开，原生工具也可弹出独立窗口。
3. 在「项目工作台」新建或关联项目，选择板次和对应的 KiCad 工程。进入「产品全流程」可查看运行、冻结文件、规格与交付。
4. 打开「AI 电源设计流程」，复制流程给使用的 AI，或把解压目录的 `AGENTS.md`、`workflow/AI设计流程.md` 和数据格式一并交给它。

浏览模板可直接使用浏览器。持有本版报告数据的工程师也可用包内命令行重建 HTML。重新计算、编辑图板、仿真或导出制造文件时，按环节安装并登记本机工具。科学 Python 环境可通过 `HWFLOW_SCIENCE_PYTHON` 指定。各软件的交接字段和操作入口见[工作台操作手册](WORKBENCH.md)。

## 把流程交给其他 AI

能运行命令的 AI 可在平台目录阅读 [AGENTS.md](AGENTS.md)，运行 `.\hwflow.exe projects`，再用实际板次 ID 读取 `.\hwflow.exe power-workflow --revision <ID>`。换机后重新定位项目、板次和外部工具。

只能读文件的 AI 可下载上方工作流包，从 `AGENTS.md` 和 `workflow/AI设计流程.md` 进入。按任务提供同版工程原件，使用[模型输入](docs/workflow/模型输入模板.json)、[验证计划](docs/workflow/资格核查模板.json)、[报告模板数据](docs/workflow/报告数据模板.json)及[数据格式](docs/workflow/报告数据格式.json)。将报告输入与真实证据带回平台生成和校验 HTML。工作流包不含软件或项目数据库。

## 反激示例与交互演示

[反激能量场](visualizations/flyback-field/) 提供浏览器离线回放。下载目录中的 `反激能量场.html`，在本地切换 30 W r02 与 92 W r09 的计算工况。演示、r10 研发复验和下方 r08 图板分别绑定各自版本。


| 项目 | 工况与主要结果 | 交付 |
| --- | --- | --- |
| 30 W CCM 反激 r02 | 20–30 V DC → 30 V / 30 W，12 V 辅助绕组给 MP6005 供电，480 Ω 假负载在 12 V 下消耗 0.30 W。TL431 快车道。设计软件开关模型的两端点穿越为 1.891、2.188 kHz，最小相位裕度 64.37°。 | [项目与 KiCad 源文件](examples/flyback-30w-ccm-r02/) · [本版回路图与 RCD 核查](examples/flyback-30w-ccm-r02/design/primary-loop/) |
| 92 W QR 反激 r08 | 252–442 V DC → 60 V / 92 W，L6565 准谐振。含实际 PCB 寄生的板级模型两端点穿越为 927、1,078 Hz，达到本版 900–1,100 Hz 设计窗，最小相位裕度 71.24°。 | [项目与 KiCad 源文件](examples/flyback-92w-qr-r08/) · [本版回路图与 RCD 核查](examples/flyback-92w-qr-r08/design/primary-loop/) |

上表两套示例保留 v1.1.0 发布时的板次。对应报告 V1.1 的桌面左栏可跳转十章与两个附录，手机点左上角“报告目录”展开。第 04 章可旋转 PCB 层叠、拉开各层或单看一层。第 06 章看环路，第 07 章看四组负载阶跃，第 08 章对照 PCB 与温度场，附录 A 展开本版联合报告。

两份报告均为工程评审稿。30 W r02 有 47 项待关闭，包括独立板级 FRA。92 W r08 有 39 项待关闭。各版的样机验证与放行条件见第 10 章。持有同版证据包可逐字节复现对应的工程报告 HTML。[复现步骤与校验方法](docs/report-reproduction.md)

## 工程流程和接口

| 阶段 | 输入或交付 |
| --- | --- |
| 规格、端口与工况 | 给输入端点、输出、负载、环境、测点和限值建表。登记每项判据来源。 |
| 电路、器件与磁件 | 在同一套硬件上比较低线、高线，记录选型、损耗、应力和补偿。 |
| KiCad 与寄生回填 | 冻结可编辑图板及摘要，运行 ERC、DRC、连接一致性和 BOM 检查，提取关键走线寄生并回填。 |
| 电气与环路 | 包括冷启动、稳态、器件应力、两端点扫频和双向负载阶跃。 |
| 联合软件与电热 | 输出同次原生联合 HTML。按位号将损耗交给热模型，使用同坐标 PCB 图和热图查看热点。 |
| 改版复验 | 复现超限工况、分析原因、改参数、换件、加件或改 PCB。保留改前值、同工况复验与关联项回归。 |
| 制造、实测与归档 | 关联制造及样机证据，按判据计算裕量。按本版证据给出工程结论与样机放行状态。 |

在解压目录打开 PowerShell。

```powershell
.\hwflow.exe capabilities
.\hwflow.exe projects
.\hwflow.exe power-workflow --format markdown
.\hwflow.exe power-workflow --format schema --output schema.json
.\hwflow.exe power-workflow --format specification --output 规范.html
```

用示例证据包中的 `report.json` 生成报告并核对版式、内容及证据。具体命令、退出码和历史数据处理见[报告复现说明](docs/report-reproduction.md)。固定格式见[工程报告正式规范](recipes/power-supply/开关电源工程报告格式规范-v1.2.html)。其他 AI 检索本目录的 [AGENTS.md](AGENTS.md) 即可沿用同一套流程。

## 从源码运行

使用 Windows x64、Python 3.13 和 PowerShell 7。外部工程工具按所需环节安装。完整命令、构建方式和依赖来源见[构建与发行说明](docs/build.md)。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe workbench.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

| 路径 | 用途 |
| --- | --- |
| `workbench.py`、`hwflow.py` | 桌面和命令行入口 |
| `product_flow.py`、`product_engine.py` | 阶段执行、输入冻结与记录 |
| `power_workflow.py`、`power_report*.py` | V3.0 设计流程及 V1.2 报告生成、校验 |
| `power_model.py`、`power_scope.py`、`power_qualification.py`、`power_bench.py` | 模型绑定、范围冻结、工况核查与样机对照 |
| [recipes/](recipes/) | 电源流程模板与工程配方 |
| [examples/](examples/) | 可编辑的反激项目及其他接口算例 |
| [tests/](tests/) | 平台、图板接口、工程验收与报告格式回归 |

[第三方组件与来源](docs/third-party.md) · [全流程开发清单](全流程开发清单.md)
