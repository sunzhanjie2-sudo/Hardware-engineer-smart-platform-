# 硬件工程师智能平台

完整解压发行包并双击 **硬件工程师智能平台.exe** 进入 Windows 桌面平台。「软件工作区」使用标签页显示已打开的程序，「项目工作台」汇集同一工程的设计文件、采样参数与波形。下载及两个正式示例的入口见[仓库首页](README.md)。

从需求到发布的模块、可复用软件、交付物和开发顺序见[全流程开发清单](全流程开发清单.md)。

## 产品全流程

92 W 准谐振反激和 30 W 定频反激的开关周期可以在浏览器里交互查看，能量路径、磁件和七路波形共用同一个时间游标。[打开反激能量场](visualizations/flyback-field/反激能量场.html) · [连接本机计算器](visualizations/flyback-field/README.md)

在「项目工作台 → 进入流程 → 产品全流程」中选择板卡版本。上方显示运行记录，中间列出十二个执行阶段，报告给出每项指标的工况、仿真值、实测值以及放行条件。数据随每个板卡版次独立保存。

- **已有工程**。选择同版 KiCad 工程。48 V 转 24 V、20 W BUCK 的 r04 基线可直接运行完整设计复核。其他项目使用通用配置，按需提供电源树、器件库、网表、热边界、机械及固件接口。
- **新设计**。新建项目和板卡版本，在「产品全流程」底部选择「使用 48 V / 24 V、20 W BUCK 生成模板」。运行后可用「在工作台打开本版 PCB」或「在工作台打开 Blender 装配」进入嵌入式软件。编辑操作使用项目工作副本，工程包保留冻结时的版本。
- **台架结果**。选择「导入实测 CSV」，填写样机、通道、测点、仪器带宽和实际采集窗口。ScopeHost 多通道对齐产生的空值可以位于窗口之外，窗内样点须连续有效。均值按时间加权，响应时间取已知触发时刻至指定阈值首个有效边沿。点「更新验收」可生成新工程包，同时保留旧包和数字计算结果。
- **92 W QR 反激**。绑定 L6565 r06 的原生 KiCad 工程。该配方按 PCB 指纹核对原始清单，重提取六条铜路径，运行 252 V 和 442 V 冷启动、442 V 加载后的 60 ms 瞬态，以及高线弱散热 Elmer 工况。报告并列展示本次结果、同版归档和样机待测项。
- **单项目 HTML**。电源设计流程 V3.0 在运行目录和工程包内生成「项目名（板次）工程验证报告.html」。在项目工作台点击「项目 HTML 报告」默认打开已发布的当前版，首次发布前打开最近归档的报告。历史归档按运行编号查询，复制一个 HTML 即可离线阅读表格和工程图片。
- **92 W QR r10 验证示例**。在项目总目录的「研发验证」列查看工程评审稿与验证明细。示例说明见 [复验方法和工况](examples/qr92_v3/README.md)。r06 自动配方和 r10 的三端口验证使用不同图板，不能混用。
- **制造与评审**。工程包内有原理图 PDF、装配 STEP 与 GLB、顶底面装配图、Gerber、钻孔、坐标、采购 BOM 及 DNP 清单。已登记 Blender 时，平台在后台生成可直接打开的 .blend 场景，并核对场景网格和尺寸。样机首件、板厂参数、工程评审或外部鉴定缺项均在报告中列出。

### 项目位置与换版

项目工作台的「项目总目录」汇总已登记项目。新项目默认建在「平台数据/工程」。每个已发布的电源项目使用固定的「当前版」目录，其中的「图板」是该次交付的 KiCad 快照。研发修改放在项目的工作目录中，已发布的图板、报告和证据可以一起复制给其他工程人员。

平台原生产品流程在完整电源报告归档后自动更新「当前版」。外部设计完成后选择「发布已完成版」，选定板次、本版 HTML 和报告数据 JSON 或证据 ZIP。平台核实图板、从证据重新生成报告并比对正文，随后在同一位置替换整套文件。命令行的对应操作为 `hwflow publish-current --revision <ID> --report <HTML> --evidence <JSON或ZIP>`。首次接管已有评审稿可使用 `--initial-review`，工作台显示原有评审状态。

### 便携版与 AI 电源设计流程

将「Hardware-Engineer-Smart-Platform-Windows-x64.zip」解压到有写权限的 Windows x64 目录，运行「硬件工程师智能平台.exe」。平台在旁边建立自己的数据目录。软件库可导入新电脑上的电源设计软件及原生工程工具。运行仿真时科学 Python 可通过 HWFLOW_SCIENCE_PYTHON 指定，工程工具搜索根目录可通过 HWFLOW_CODE_ROOT 指定。

电源设计流程 V3.0 使用工程报告模板 V1.2。左侧目录可跳转到十章或两个附录，并高亮正在阅读的章节。窄屏从左上角展开目录，打印时使用整页正文。桌面“AI 电源设计流程”可阅读正式规范、复制流程、导出数据模板并从本版 JSON 生成报告。在其他 AI 中打开随包的 AGENTS.md 和 workflow/AI设计流程.md 即可开始。完整输入字段见 workflow/报告数据格式.json。命令行从同一份内置定义导出文件。

电源工程的 16 步设计规则和 16 项证据领域见 [验证与回填](recipes/power-supply/验证与回填.md)。原生产品流程保留通用的十二个执行阶段。V3 在单项目报告上增加同版验证计划、证据包和样机校准核查。用 `power-plan` 冻结预定范围及检查变化，用 `power-qualify` 复验并导出空白采集表。命令 `research-report` 登记研发评审，不替换「当前版」。旧版报告仍按冻结时的规则复现。

~~~powershell
.\hwflow.exe power-workflow --format markdown
.\hwflow.exe power-workflow --format specification --output 规范.html
.\hwflow.exe power-workflow --format html --output 模板.html
.\hwflow.exe power-workflow --format input --output report.json
.\hwflow.exe power-report --input report.json --output 工程验证报告.html
.\hwflow.exe power-report --input report.json --require-complete
.\hwflow.exe power-package --input report.json --output 研究复核包.zip
.\hwflow.exe power-package --verify 研究复核包.zip
~~~

「导出离线复核包」和「校验复核包」可在另一台机器上重建报告。校验成功只说明包内原件和报告一致，附加 --require-complete 会在未闭环时返回 3。验证计划可经 power-qualify 的 --matrix 和 --actions 选项分别导出工况与待办。使用新文件名留存复查结果。

92 W 板级案例的源代码入口为 [pipeline.py](examples/qr92_v3/pipeline.py)。在平台源码目录执行 `python -B -X utf8 examples/qr92_v3/pipeline.py status` 清点记录，使用 verify 复验已有研究。建新研究时通过 --out 指定独立目录。只分发示例读数时，构建脚本的可选参数 -QR92Reader 指向该研究的报告输入 JSON。普通构建不带本机研究数据。

现有工程先用 projects 查询本机版本 ID，再用 power-workflow --revision <ID> 读当前规格及项目例外。各版冻结使用的工作流、模板、正式规范、Schema 和 AI 说明。普通开关电源项目可在建版时指定 --power-supply。项目数据 JSON 可通过产品配置的 report_input 交给原生归档流程。旧归档的报告和已登记的样机决定按原版次读取。

让 AI 在平台目录执行下面的接口即可。一次运行将在 `平台数据/产品流程/项目ID/版本ID/运行编号` 生成独立记录。用户可以给 Codex 这样的工程指令：“读取 r04 的验收矩阵，比较热态原装和吸收候选的开关应力，给我工程包和仍缺的台架证据。”

```powershell
.\hwflow.exe projects
.\hwflow.exe develop --revision 2
.\hwflow.exe product-status --revision 2
```

| 任务 | 接口与输入 |
| --- | --- |
| 建立自动出图项目 | `new-product --name 项目名称 --code A01`，随后用返回的版本 ID 执行 `develop`。 |
| 按阶段执行、续跑 | `develop --revision ID --until cad`，再用 `develop --revision ID --resume 运行编号`。 |
| 绑定通用工程配置 | `product-template --template kicad` 返回 JSON 结构。填写后用 `configure-product --revision ID --file 文件` 登记。 |
| 取出可编辑图板 | `export-design --revision ID --run 运行编号`，工作副本出现在该项目的文件列表中，重复执行保留已有编辑。 |
| 实测、工程评审、首件和反馈 | `bench-import`、`review-import`、`feedback` 均接受 `--revision ID --file 描述.json`。原件位置相对于描述文件。 |
| 重评、差异、正式发布 | `refresh-evidence --revision ID --run 运行编号`，`compare-product --from-revision 旧ID --revision 新ID`，`release-product --revision ID --run 运行编号 --approved-by 发布人`。 |
| 独立验证评审包 | `verify-package --file 工程评审包.zip` 重算每个条目的 SHA-256。 |
| 生成项目 HTML | `project-report --project 项目ID` 选择最近一次已完成归档。也可用 `--revision 版本ID --run 运行编号` 选择历史记录，或用 `--output 文件.html` 另存。 |

`develop` 的退出码 0 表示指定阶段已执行，放行结论见 `production_ready`。实测值需匹配版本、样机、规格、节点、工况及带宽。既有软件路径在软件库维护，科学 Python 可用 `HWFLOW_SCIENCE_PYTHON` 指定，需要 NumPy、SciPy、Shapely 2 和 Matplotlib。`HWFLOW_C_COMPILER` 可指定 GCC 兼容的目标编译器。通用热模型使用软件库中 Elmer 安装目录的 ElmerSolver。

### 对接其他项目

配置以项目目录为文件根。`spice.files` 填写网表及包含的模型，`spice.deck` 指定入口，`spice.measures` 将需求编号对应到原生 .meas 名称、测点、工况和单位。`elmer.files` 登记 SIF 和网格，`elmer.sif` 指定入口，`elmer.outputs` 列出相对 SIF 目录的求解输出。随附热参考算例的两端边界为 293.15 K 和 313.15 K，中点理论值为 303.15 K。

`mechanical.enclosure_mm` 的 width、depth 为外壳内平面尺寸，top、bottom 为上下板面可用高度，单位均为 mm。`heights_mm` 按位号提供封装最大高度。`keepouts` 可定义装配禁布区与其可用高度。`fabrication.capabilities` 中的工艺能力取自指定供应商。`firmware.pins` 按信号、端口、位号、引脚和网名关联原理图，`build.target` 指定与编译器一致的目标三元组，`files` 列出 C 源文件、头文件及链接脚本。

鉴定范围可在 `qualification` 中按 `id`、`title`、`basis` 登记。外部报告需绑定对应放行条件的散列。数值型计算或检查判据还需报告声明测点、工况、单位和测得值。示例中的记录字段须换成项目自己的真实值，采样时间窗按实际记录调整。[实测描述](examples/bench-descriptor.json) · [工程评审](examples/review-record.json) · [首件与批次](examples/feedback-record.json) · [Elmer 参考算例](examples/thermal-reference/heat.sif)

通用配置示例采用 KiCad 自带 STM32H7 DevEBox 载板的接口。J3.34 对应 PA0，J2.20 对应 PA8。示例的分压网络和一维稳态导热边界分别校验电气、热求解接口，需将网表和热参考目录按配置中的相对路径放入工程目录。工程师为实际产品补齐板框和工程模型后可替换这些参考输入。[载板接口配置](examples/devkit-interface-product.json) · [分压参考网表](examples/divider-reference.cir)

## 工程流程与 AI 调用

进入「项目工作台 → 进入流程」，选择或新增板卡版本。「新增规格」登记编号、工况、测点、上下限、单位、依据和验证方法。上下限均含端点。双击指标可编辑。新增版本时可以继承规格，当前版始终单独绑定图板和证据。

1. 点「选择 KiCad 工程」，选中该版的 `.kicad_pro`。第一条自动流程使用与主工程同目录、同名的原理图和 PCB。支持引用的工程内分级图纸、本地 KiCad 符号与封装库，以及安装的 KiCad 标准库。
2. 点「运行图板审查」。工作台冻结工程文件副本，运行 KiCad 10 原生 ERC、带重新铺铜及图板一致性检查的 DRC，最后导出默认装配变体的设计 BOM。BOM 包含 DNP。每次运行写入独立目录，可从下拉框返回历史结果。
3. 「审查报告」列出实际规则违规、未连接、图板差异、忽略规则和豁免。「设计 BOM」打开原生 CSV。「记录目录」内有图板快照、原生结果、运行日志及 JSON。项目内输入及原始输出按 SHA-256 核对，工程外的安装级库按本机 KiCad 环境解析。重新进入该页或查询状态，可检查输入或证据是否变化。
4. 图板计数只回填同版、选择对应验证方法的规格。实测、计算和仿真规格保留各自的验证状态。既有 AutoTestHost 启动验收在同一版摘要中可查，原始波形仍从「版本与验收」打开。

**给 AI 的本地入口是同目录的 `hwflow.exe`**。桌面上的「复制 AI 查询命令」给出当前版本的完整 PowerShell 命令。命令行和桌面使用同一数据库、同一任务实现和同一份运行记录。当前自动任务为图板审查与 BOM 导出，执行时无需打开 KiCad 窗口。

```powershell
.\hwflow.exe capabilities
.\hwflow.exe projects
# 将 2 替换为 projects 返回的目标板卡版本 ID
.\hwflow.exe plan --revision 2
.\hwflow.exe run --revision 2
.\hwflow.exe status --revision 2
```

AI 也可以用 `new-project --name 名称 --folder 工程目录` 登记项目，用 `new-revision --project 项目ID --code 版次` 新建修订，用 `bind-cad --revision 版本ID --file 工程文件` 选定图板。用 `requirements --revision 版本ID --file 规格.json` 一次写入多项，同版同编号更新判据。字段及验证方法可用 `capabilities` 查询。可以从[真实 BUCK r04 规格示例](examples/buck-r04-requirements.json)开始。历史运行保留当时的规格快照。数据目录可通过全局选项 `--data` 指定。

所有业务命令返回 UTF-8 JSON。`plan` 的 `ready` 和 `missing` 给出准备情况，`status` 列出规格、同版台架记录、最新图板结论和历史路径。`run` 的退出码 0 表示检查通过，3 表示有违规、规则覆盖待复核或证据过期，2 表示输入或工具错误，130 表示已取消。修正后重新运行会创建新的记录。运行期间中断的目录保留已完成的步骤。

## 接入软件

平台预置本机的开关电源设计、采样调理设计、ScopeHost、KiCad、ElmerGUI、Blender、LTspice 和 AutoTestHost。升级旧版软件库时会补登记检测到的新工具。电源软件有多个发布目录时，初次登记选择 EXE 修改时间最晚的一份。卡片右上角的「⋯」可查看或更改路径。

点击「导入软件」浏览或粘贴启动文件路径。EXE 和带桌面界面的 Python 脚本可进入标签页。Windows 快捷方式、CMD、BAT 和本地 HTML 使用系统打开。要嵌入快捷方式所指的工具，可登记它的 EXE。Python 脚本优先使用同目录的 .venv，其次用本机解释器。

## 在软件工作区操作

1. 点击软件卡片上的「打开软件」，然后在顶部切换标签。回到软件库或项目工作台，再次点同一软件可返回已打开的窗口。
2. KiCad 卡片的「⋯」可直接打开原理图和 PCB 编辑器。工程中的 `.kicad_sch` 或 `.kicad_pcb` 文件点「交给软件」时会优先显示对应编辑器。
3. 软件的最小尺寸超过工作台可用空间时，使用右侧和底部滚动条。文件对话框及软件自己的附属窗口可按原程序方式弹出。
4. 「弹出窗口」可把正在使用的软件移到桌面，「嵌回工作台」可恢复同一窗口。点击标签上的关闭按钮后，由原软件处理保存提示。退出整个平台时，仍打开的软件会恢复为独立窗口。

## 从一个项目开始

1. 进入「项目工作台 → 新建项目」。填写名称即可创建目录，也可选择已有硬件工程目录。
2. 使用「关联文件」按环节登记已有文件的路径。双击文件后选择目标软件。对于支持首个文件参数的 EXE 或 Python 入口，可在编辑入口时启用直接传入。其他入口启动后，打开或导入对话框中可粘贴平台复制的路径。
3. 选择「开始校核」可运行下述流程。已关联文件会出现在下拉框，也可直接浏览选择。

## 版本与验收

从「项目总目录 → 版本与变更」查看每个工程的来源板次、当前交付、PCB 摘要和逐次改动。建版、绑定图板和发布当前版会自动登记。在「项目工作台 → 进入验收 → 记录变更」填写原因、改动、复验结果，并选择同项目的证据文件。HTML 和供 AI 读取的 JSON 均位于工程内的「版本管理」目录。

调整已登记规格时会保存修改前后的数值，导入启动实测时会记录样机、工况、峰值、限值和波形摘要。接管既有工程时，`archive-board --project <ID> --code <板次> --pcb <工程内路径> --summary <变更> --evidence <依据路径>` 可补录原有图板，用 `--from-code` 指定来源板次。

电源报告第 04 章可直接旋转、展开或合起 PCB，并选择单层查看走线、焊盘、铜区和钻孔。层序表给出设计材料与厚度。打开 HTML 即可离线使用。对只绑定图板的工程，在「进入验收」选择板次后点击「预览 PCB 层叠」。导出几何需本机 KiCad 的 pcbnew Python。

1. 在已有项目中点「进入验收」，新增板卡版本。填写 PCB 版次或实装配置的名称，可附上固件版本、换料和飞线记录。新版本可以沿用一版的测点、工况和限值，初始状态为「待复测」。
2. 点「导入测试报告」，选择 AutoTestHost 实机黑盒 XLSX 中的上电工况。平台从「执行汇总」取出输入、负载、环温和输出通道，按链接读取同一工况的波形 CSV。原始档案迁移后，可以浏览选择同名 CSV。
3. 填写样机编号、测点与参考端，以及峰值电压上限和依据。采集 JSON 带原测试上限时会预填该值。已有验收项的复测沿用原测点与判据。
4. 平台由 CSV 全部样点计算峰值，并检查波形极值与报告一致。峰值上限减实测峰值得到裕量，单位 V。峰值不高于上限为通过。点「打开原始报告」或「查看波形」能回到该次记录的证据。PNG、NPZ 和采集 JSON 存在时会随记录关联。

表中的峰值取本版各样机最近记录中的最大值。选择一项可查看其中每次采集。旧波形留在它对应的版本中，文件被移动或变更时显示「证据待核」。平台保存判据、数据摘要、路径及 SHA-256，备份时连同原报告和波形一起保存。模块当前适用于启动时的输出峰值验收。

## 直流输出电压校核

比较对象是同一工况下，电源输出端相对同一参考端的电压。电源输出、采样前端输入和所选探头应对应同一对节点，工程记录中应写明负载及测点位置。

| 来源 | 可读取的输入 | 在校核中的含义 |
| --- | --- | --- |
| 开关电源设计 | 功率级参数 JSON | 单路取 V_out，多路取选定主反馈路的目标，支持软件保存的 SI 数值和单位前缀 |
| 采样调理设计 | 采样工程 JSON v1–v4 | 从当前拓扑选择已保存的直流电压测点，读取声明输入量程的上下限，单位 V |
| 示波器上位机 | 多通道电压 CSV | 首列 Time_s，通道列如 CH1_V。选择探头对应通道，波形应取调理前输入侧电压 |

记录给出量程越界情况、设计目标、样本均值、均值减目标、最小值、最大值和峰峰值。时间按 CSV 的原始秒数，均值按有效样本等权计算。ScopeHost 对齐通道时写出的 NaN 单独计数。输出精度、纹波限值和指定带宽按产品要求另行核对。

结果保存在 **项目目录/平台校核记录**，可在工作台双击打开。每份 HTML 附工况、通道、时间区间、三份输入的路径及 SHA-256。软件入口与文件关联保存在 EXE 旁的 **平台数据/平台.sqlite3**。备份时可将平台数据、实际项目目录及外部关联文件一起保存。

## 源码运行

本机开发环境为 Windows、Python 3.13、PySide6 和 openpyxl。可运行 `python workbench.py` 启动，或用 `python hwflow.py capabilities` 访问命令行。运行 `python -m unittest discover -s tests -v` 检查文件交接、工程流程、板卡验收和界面入口。公开便携包使用 `build-public.ps1` 构建。详见[依赖与打包步骤](docs/build.md)。
