# 30 W CCM 反激电源 · r02

| 工况 | 设定 |
| --- | --- |
| 输入 | 20–30 V DC，低线及高线分别验证 |
| 主输出 | 30 V / 1 A，额定 30 W，轻载核对 2 W |
| 辅助供电 | 12 V 原边绕组供 MP6005，480 Ω 假负载在 12 V 下为 0.30 W |
| 反馈 | TL431B 快车道二型补偿，VO618A-3 光耦，主路防反前取样 |
| 磁件 | PQ20/20，原边 10 匝，主副边 10+10 匝，辅助 8 匝 |
| 开关 | 250 kHz，固定频率 CCM |

[下载完整报告 HTML](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-30w-ccm-r02-report.html) · [下载报告数据与证据](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-30w-ccm-r02-evidence.zip)

本次发布沿用 r02 图板与核查记录，报告模板升至 V1.1。左栏第 04 章可逐层查看本板的四层布线，第 08 章可对照铜区与温度场，附录 A 可展开所采用的开关电源设计软件联合报告。工程评审稿列有 47 项待关闭。

## 电气与热验证

- 冷启动母线命令由零在 2 ms 内升至端点。显式辅助供电网表包含启动 LDO、假负载和接管支路。Q1 漏源最坏峰值 **125.16 V**，距 127.5 V 降额线 **2.34 V**。
- 设计软件的通用开关模型在 20 V、30 V 分别得到 **1.891 kHz、2.188 kHz** 穿越频率，最小相位裕度 **64.37°**。两个端点均做半幅对照。独立的实装补偿、光耦和 PCB 寄生板级 FRA 待补。
- 输入两个端点分别测试 10% → 90% 和 90% → 10% 单次阶跃，边沿 1 µs，命令后记录 5 ms。四组输出均在 28.5–31.5 V 设计对照带内。
- 环境 40 °C。带板底导热垫和散热件时，Q1 最坏结温升 **28.56 K**，T1 最坏绕组温升预算 **28.01 K**。20 V 弱散热工况的 PCB 顶面局部达 **95.39 °C**。下图与报告可对照焊盘及热点坐标。

| KiCad 元件面 | PCB 顶面绝对温度场 |
| --- | --- |
| ![r02 元件面](previews/pcb.png) | ![r02 温度场](previews/heat.png) |

## 工程文件

| 路径 | 内容 |
| --- | --- |
| [kicad/Flyback30_Aux12.kicad_pro](kicad/Flyback30_Aux12.kicad_pro) | 可编辑工程、分级原理图、四层 PCB、项目符号/封装库、规则和原理图 PDF |
| [design/](design/) | 设计软件输入、工况、BOM、电路定义、PCB 寄生 |
| [design/primary-loop/](design/primary-loop/) | 本版初级换流路径与回流标注图、RCD 钳位比与器件应力对照、候选立式电阻封装。各输入端点的 LTspice 网表与日志在证据包的“功率回路专项”目录。 |
| [spice/](spice/) | 低线、高线各自的冷启动、轻载、加载与卸载。每个目录的入口为 `Flyback.cir`，配套文件在同目录。 |
| [mechanical/](mechanical/) · [fabrication/](fabrication/) | 两套散热件 STEP 和装配条件，Gerber、钻孔及贴装坐标 |
| [checks/](checks/) | 板级检查及原版核查矩阵 |

在 KiCad 10 打开工程。图板局部 3D 元件图需要另行补齐项目相对模型，布局、布线及原理图可直接审查。LTspice 可打开单工况 `Flyback.cir`，同目录行为模型描述控制和取流。

`r02` 是工程评审板次。负责人将效率设为记录项，联合软件原件保留原算例的 92% 门槛及计算读数。样机的上电、动态、应力、热、CTR、安规与 EMC 验证待登记。复现报告见[报告复现说明](../../docs/report-reproduction.md)。
