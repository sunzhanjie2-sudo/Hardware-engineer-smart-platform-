# 按归档证据复现工程报告

每个示例的 Release 资产包括一份可离线阅读的 HTML 及一份证据 ZIP。ZIP 中的 `report.json` 记录板次、PCB 摘要、工况、核查值、判据和图表引用。按原目录解压后，平台验证证据摘要，再按同一份正式模板排版。

v1.1.0 使用报告模板 V1.1。证据包保留兼容的 V1.0 输入结构及本版 PCB 层叠几何。复现这次发布时，请取同一版便携程序与证据包。单独查看版式可下载[空白报告 HTML](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/power-report-template-v1.1.html)。

## 复现一份报告

以下以 30 W 的 ZIP 为例。输入路径可替换为 92 W 的解压位置。

```powershell
# 在便携程序解压目录执行
Expand-Archive -LiteralPath 'C:\Downloads\flyback-30w-ccm-r02-evidence.zip' -DestinationPath '.\30w-evidence'
.\hwflow.exe power-report --input '.\30w-evidence\report.json' --output '.\30w-reproduced.html'
.\hwflow.exe power-report --check-html '.\30w-reproduced.html'
.\hwflow.exe power-report --check-html '.\30w-reproduced.html' --require-complete
```

前两个检查验证数据、版式及内容摘要。公开的两份报告均为工程评审稿，最后一条严格检查返回 **3**，表示仍有待闭环事项。退出码 **2** 表示输入、摘要或模板错误。模板校验通过只说明报告及证据与当前版次相符，样机签发依赖工程决定和实物记录。

在桌面也可操作。进入「项目工作台 → AI 电源设计流程 → 从数据生成报告」，选择解压后的 `report.json`。重新生成归档 HTML 可直接使用包内输入。重新扫描 KiCad 或运行 SPICE、Elmer 时需要安装原生工具和模型。

## 报告怎么读

1. 首页先看板次、数字设计结论、核查范围及待办。样机放行另有判定。
   桌面点击左栏可跳转到对应章节，滚动时左栏会标出当前章节。手机从左上角“报告目录”进入。第 04 章按源 PCB 显示导电层、焊盘、钻孔及层序表，可直接选择单层。
2. 第 05 章按原始时间范围读冷启动和器件应力。第 06 章读取模型、注入位置、扫描带宽、交越和相位裕度。
3. 第 07 章的 10%/90% 是相对额定等效负载的电导命令。阶跃输出对照带按项目登记。
4. 第 08 章可叠加 PCB 与温度场。图中色标为板面绝对温度，表中的结温升、绕组温升或上界有各自测点和边界。
5. 第 09 章保留每轮原因、器件或 PCB 改动和复验结果。附录 A 展开同版采用的联合报告，附录 B 给出每项判据和证据索引。

证据 ZIP 中 `publication-provenance.json` 列出移除本机路径时处理过的文件及原档、发布文件的 SHA-256。板卡、报告数据和图表之间的对应关系随包保存。报告使用归档数字验证结果，实测和量产放行按各板的待办继续登记。

两个示例的证据包还含 `功率回路专项/RCD阻值对照-LTspice.zip`。按工况打开其中的 `Flyback.cir`，同目录的 `comparison.json` 和 `Flyback.log` 可查本次测值。复跑 92 W 的网表时需自备两份 ST 器件模型。料号和下载来源见 [92 W 示例说明](../examples/flyback-92w-qr-r08/)，原厂文件的 SHA-256 见证据包内 `publication-provenance.json` 的 `rcd_comparison` 字段。
