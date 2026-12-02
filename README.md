# 硬件工程师智能平台

面向 Windows 的本地硬件研发工作台。把 KiCad、LTspice、Elmer、Blender、开关电源设计软件和测试工具放进同一个项目入口，按板次管理工程文件、工况、仿真、实测和交付。工程师用桌面界面，AI 用同一套流程和本地命令行。

[Windows x64 便携版](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/Hardware-Engineer-Smart-Platform-Windows-x64.zip) · [V1.1 空白报告 HTML](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/power-report-template-v1.1.html) · [发行文件与校验值](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/tag/v1.1.0) · [工作台操作手册](WORKBENCH.md)

![硬件工程师智能平台界面](界面预览.png)

## 上手

1. 完整解压便携包到可写目录，双击 `硬件工程师智能平台.exe`。首次运行会建立本地「平台数据」。
2. 在「软件库」登记此电脑上的工具。可嵌入的软件在「软件工作区」以标签打开，原生工具也可弹出独立窗口。
3. 在「项目工作台」新建或关联项目，选择板次和对应的 KiCad 工程。进入「产品全流程」可查看运行、冻结文件、规格与交付。
4. 打开「AI 电源设计流程」，复制流程给使用的 AI，或把解压目录的 `AGENTS.md`、`workflow/AI设计流程.md` 和数据格式一并交给它。

查看示例报告和重新生成 HTML 只需要浏览器及包内命令行。重新计算、编辑图板、仿真或导出制造文件时，按环节安装并登记本机工具。科学 Python 环境可通过 `HWFLOW_SCIENCE_PYTHON` 指定。各软件的交接字段和操作入口见[工作台操作手册](WORKBENCH.md)。

## 两套反激示例

| 项目 | 工况与主要结果 | 交付 |
| --- | --- | --- |
| 30 W CCM 反激 r02 | 20–30 V DC → 30 V / 30 W，12 V 辅助绕组给 MP6005 供电，480 Ω 假负载在 12 V 下消耗 0.30 W。TL431 快车道。设计软件开关模型的两端点穿越为 1.891、2.188 kHz，最小相位裕度 64.37°。 | [项目与 KiCad 源文件](examples/flyback-30w-ccm-r02/) · [报告 HTML](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-30w-ccm-r02-report.html) · [报告数据和证据](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-30w-ccm-r02-evidence.zip) |
| 92 W QR 反激 r08 | 252–442 V DC → 60 V / 92 W，L6565 准谐振。含实际 PCB 寄生的板级模型两端点穿越为 927、1,078 Hz，达到本版 900–1,100 Hz 设计窗，最小相位裕度 71.24°。 | [项目与 KiCad 源文件](examples/flyback-92w-qr-r08/) · [报告 HTML](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-92w-qr-r08-report.html) · [报告数据和证据](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-92w-qr-r08-evidence.zip) |

下载 HTML 后即可离线阅读。V1.1 的桌面左栏可跳转十章与两个附录，手机点左上角“报告目录”展开。第 04 章可旋转 PCB 层叠、拉开各层或单看一层。第 06 章看环路，第 07 章看四组负载阶跃，第 08 章对照 PCB 与温度场，附录 A 展开本版联合报告。

两份报告均为工程评审稿。30 W r02 有 47 项待关闭，包括独立板级 FRA。92 W r08 有 39 项待关闭。各版的样机验证与放行条件见第 10 章。证据包可用于逐字节复现对应的发布版 HTML。[复现步骤与校验方法](docs/report-reproduction.md)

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

用示例证据包中的 `report.json` 生成报告并核对版式、内容及证据。具体命令、退出码和历史数据处理见[报告复现说明](docs/report-reproduction.md)。固定格式见[工程报告正式规范](recipes/power-supply/开关电源工程报告格式规范-v1.1.html)。其他 AI 检索本目录的 [AGENTS.md](AGENTS.md) 即可沿用同一套流程。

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
| `power_workflow.py`、`power_report*.py` | V2.0 设计流程及 V1.1 报告生成、校验 |
| [recipes/](recipes/) | 电源流程模板与工程配方 |
| [examples/](examples/) | 可编辑的反激项目及其他接口算例 |
| [tests/](tests/) | 平台、图板接口、工程验收与报告格式回归 |

[第三方组件与来源](docs/third-party.md) · [全流程开发清单](全流程开发清单.md)
