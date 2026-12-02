# 92 W QR 准谐振反激电源 · r08

| 工况 | 设定 |
| --- | --- |
| 输入 | 整流后等效母线 252–442 V DC |
| 主输出 | 60 V / 92 W，39.13 Ω 额定等效负载 |
| 控制 | L6565 准谐振，TL431 与 VO617A-3 光耦反馈，V60_PRE 取样 |
| 补偿 | r08 实装 R15 = 20 kΩ，C15 = 120 nF，C16 = 1.2 nF，COMP 对地 C13 = 1 nF |
| 磁件 | PQ32/30，60:30:7 匝，辅助绕组供 VCC 和 ZCD |
| 带宽 | 本版目标 1 kHz，900–1100 Hz 设计窗 |

[下载完整报告 HTML](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-92w-qr-r08-report.html) · [下载报告数据与证据](https://github.com/sunzhanjie2-sudo/Hardware-engineer-smart-platform-/releases/download/v1.1.0/flyback-92w-qr-r08-evidence.zip)

本次发布沿用 r08 图板与核查记录，报告模板升至 V1.1。左栏第 04 章可展开实际 PCB 层叠，第 06 章可比较两端点的板级环路，第 08 章可对照 PCB 与温度场，附录 A 可展开本版联合报告。工程评审稿列有 39 项待关闭。

## 板级结果

- 含版图寄生、实际光耦及补偿元件的模型在 252 V、442 V 分别穿越 **926.8 Hz、1077.7 Hz**，相位裕度 **72.28°、71.24°**。从 V60_PRE 至 R13 上端注入 0.12 Vpp，做半幅复核。高线近交越采用加长积分复核。
- 两端点分别加载和卸载。10% ↔ 90%，单次 1 µs 边沿，命令后观察 60 ms。四组电压均在本项目 57–63 V 设计对照带内。
- 高线冷启动 J2 峰值 **67.07 V**，对应产品过冲限值待定。归档冷启动采用候选板导出时的文件头，生效寄生和补偿与终版的一致性见报告第 05 章。
- 板级及图板 **287 项通过，0 项超限**。低线弱散热的 T1 绕组温升上界 **36.73 K**，距 40 K 工程线 **3.27 K**。温度图采用核对过的 Elmer 参考场，报告表按本版各位号热源验证上界。

| KiCad 元件面 | PCB 顶面绝对温度参考场 |
| --- | --- |
| ![r08 元件面](previews/pcb.png) | ![r08 温度场](previews/heat.png) |

## 工程文件

| 路径 | 内容 |
| --- | --- |
| [kicad/QR_Flyback.kicad_pro](kicad/QR_Flyback.kicad_pro) | 可编辑原理图与 PCB、项目符号/封装库、规则和原理图 PDF |
| [design/](design/) | 设计软件输入、装配 BOM、电路与 PCB 寄生 |
| [design/primary-loop/](design/primary-loop/) | 本版初级换流路径与回流标注图、RCD 钳位比与器件应力对照、候选立式电阻封装。各输入端点的 LTspice 网表与日志在证据包的“功率回路专项”目录。 |
| [spice/板级验证/](spice/板级验证/) | 两端点冷启动和四组动态的 `Flyback.cir` 与工程模型 |
| [spice/扫频工程/](spice/扫频工程/) | 双端点主扫、半幅和高线加长积分的网表 |
| [mechanical/](mechanical/) · [checks/](checks/) | 本版沿用的散热组件及其装配条件，板级 FRA、图板检查、原版矩阵 |

在 KiCad 10 打开工程。复跑 LTspice 时，将 ST 原生 `STB20N95K5_V2.LIB` 和 `STPSC10H12G2Y-TR.LIB` 放到选定工况的 `Flyback.cir` 同目录。来源、料号和网表引用保留在工程内。下载后的历史记录可以直接复核，复跑生成的测值应按所用厂商模型另行登记。[STB20N95K5](https://www.st.com/en/power-transistors/stb20n95k5.html) · [STPSC10H12G2Y-TR](https://www.st.com/resource/en/spice_model/stpsc10h12g2y-tr_diode_pspice_model_v1.zip)

独立板级 FRA 属于本版工程验证，样机环路及全温光耦分散、绝缘、EMC、热边界和量产放行仍需实物证据。复现报告见[报告复现说明](../../docs/report-reproduction.md)。
