# 开关电源设计与报告

本平台的开关电源项目执行电源设计流程 V2.0，使用工程报告模板 V1.1。桌面、命令行和各类 AI 共用平台内置的规则、结构化输入和渲染器。规则适用于新板、改版及新增的开关电源项目。板次、设计指标、项目例外和样机决定按工程独立登记。

## 开始或续作

在解压目录打开 PowerShell。先运行下列命令取得本机内置的规范。也可直接把便携包中的 **workflow/AI设计流程.md**、**workflow/报告数据格式.json** 和 **workflow/报告数据模板.json** 交给 AI。没有命令行权限的 AI 可提交填好的数据，由桌面“AI 电源设计流程 → 从数据生成报告”完成同一项校验。

~~~powershell
.\hwflow.exe power-workflow --format markdown
.\hwflow.exe projects
.\hwflow.exe power-workflow --revision <本机版本ID>
~~~

新 BUCK 和识别出的 QR 配方自动采用流程。其他电源拓扑先用 new-project 登记工程目录，然后用 new-revision --project <项目ID> --code <板次> --power-supply 建版。已存在的通用 KiCad 板次用 use-power-workflow --revision <本机版本ID> 启用。续作先读 project_context 的规格、图板摘要、现有证据与项目决定。已归档版本按当时的模板读取。

## 项目位置与当前交付

从工作台的「项目总目录」或 `hwflow project-library` 打开统一索引。新建项目默认进入「平台数据/工程」。续作先用 `hwflow projects` 找到已登记的工程根目录，在该项目中准备改版。目录中的「当前版」用于交付，包含可打开的 KiCad 图板快照、工程验证报告、报告数据与证据、版本清单。

平台原生产品流程在完整电源报告归档后自动更新「当前版」。其他工具或 AI 完成的版本执行下面的发布命令。平台从证据重新生成报告并比对正文，核实图板摘要与板次，通过完整性检查后整套替换「当前版」。同一链接始终打开当前交付。首次接管已有评审稿时可加 `--initial-review`，评审状态会出现在索引中。历史运行、实测和签发记录继续按原版次查询。

~~~powershell
.\hwflow.exe publish-current --revision <本机版本ID> --report 工程验证报告.html --evidence report.json
~~~

## 工程执行

接手项目先读工程内的「版本管理/变更记录.json」。新建板次用 `new-revision --project <项目ID> --code <板次> --from-revision <来源版ID> --note <改动目的>`。每轮工程变更用 `record-change --revision <版本ID> --summary <改动> --reason <原因> --verification <复验结果> --evidence <工程内文件>` 登记。版本记录保留来源板次、图板摘要、交付状态、交付文件差异和证据摘要。

第 04 章在图 4-1 后展示交互式 PCB 层叠。原生流程从冻结图板生成。外部报告用 `pcb-stackup --revision <版本ID> --output pcb-stackup.json` 生成几何文件，加入 evidence，将该证据键填入报告数据的 pcb_stackup 字段。材料与厚度采用原生设计值，缺项保留待核。接管已有报告后用 `pcb-stackup --revision <版本ID> --update-current` 可给同版交付补图。

冻结规格及端口，完成拓扑、器件及磁件设计，核对图板并回填寄生。按固定硬件复算低线和高线的冷启动、稳态、器件应力、闭环扫频及四组负载阶跃。联合软件与实装板级模型分列取证。按位号的损耗交给热模型，用同坐标实际 PCB 与温度场核对热点。归档制造、实测证据及本版放行条件。完整八个环节及所需输入输出见 power-workflow。

反激初级优先布置本地输入陶瓷电容、变压器初级、主开关和分流回程。第 04 章沿实际焊盘标明去回路、最窄铜宽、回流过孔和提取端口，用同一方法比较改板前后的寄生。母线回接式 RCD 从 Kc=2 试算，第 03 章并列端点计算值和实装阻容。立式电阻作为节省占地的候选，记录封装占地、装配高度、重复脉冲能力和热降额。第 05、08 章用实装支路复核开关尖峰及单颗电阻负荷。

有超限时复现最差工况，用对照试验查因。可调参、换件、增件、改图板或散热。同步原理图、BOM、PCB 和模型后，按原判据复验并回归受影响项目。第 09 章逐轮记原值、原因、改动、复验裕量和证据。继续迭代到适用的数值项无超限，受阻项写明所缺条件。没有目标的效率只记录，器件损耗仍用于热分析。

## 生成与检查

~~~powershell
.\hwflow.exe power-workflow --format input --output report.json
.\hwflow.exe power-workflow --format schema --output schema.json
.\hwflow.exe power-report --input report.json --output "项目名（板次）工程验证报告.html"
.\hwflow.exe power-report --input report.json --require-complete
~~~

填写板次、PCB SHA-256 和项目工况。sections 的 rows 按工作流中各章的 columns 顺序填写。证据登记为相对数据 JSON 的路径及文件 SHA-256。checks 按指标、工况和层级建唯一记录，数值可填单值或范围。正式判据由平台按原始精度计算裕量。正式限值待定、实测缺失、项目豁免、设计对照与仅记录分别呈现。豁免保留原始超限。

plots 可填两个端点的频率、增益和展开相位，两个端点的启动通道，或四组阶跃的负载与电压时序。采样单位和字段见 JSON Schema。曲线复算值可在 checks 的 plot_metric 引用，例如 fra.low.fc_Hz、fra.high.pm_deg、step.high_up.min_V 或 electrical.low.peak_V。对应核查共用同一数值及来源。已有合格图样也可通过 figures 的规定图位引用 PNG。两张热图对照素材填写相同的板边、原点、方向及毫米坐标说明。joint 只引用本版采用的一份完整 HTML、同次输入、运行编号、板卡摘要及原生扫频证据和页面锚点。

正式报告固定十章及两个附录。数据缺失时原位列出待办，生成评审稿。带 --require-complete 检查时，退出码 0 表示报告完整，3 表示仍有缺口或未关闭超限，2 表示数据、摘要或格式错误。样机签发使用平台的同版实测与放行流程。使用 develop 原生运行时，可在本版产品配置中设置 report_input 为工程内的数据 JSON 相对路径，平台会同版冻结、核对并归档。

联合运行导出时一并保存采用凭据 JSON，登记 revision、board_sha256、run、html_sha256、input_sha256 五项。将它作为一项 evidence，填入 joint.receipt。平台会核对它与采用的实际文件。样机放行另行签发。

左侧目录按正文顺序列出十章和两个附录。桌面滚动时高亮当前章节，窄屏可从左上角展开。打印时正文占满版心。由报告数据生成的当前交付可用 `refresh-report-layout --revision <版本ID>` 按新版式重排，平台会从原证据复现两版报告并核对工程判定。

便携包内的 workflow/开关电源工程报告格式规范-v1.1.html 可离线阅读。独立 HTML 规范、空白模板、数据和完整 Schema 也可随时从 EXE 导出。换机后在软件库登记本机 KiCad、仿真器和开关电源设计软件。读取规范、渲染和校验报告直接使用随包的 hwflow.exe。
