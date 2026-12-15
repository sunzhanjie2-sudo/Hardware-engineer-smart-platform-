# 电源 PCB 设计要点与审查方法

版本 1.1　｜　资料核对日期 2026-12-05　｜　适用于电源 PCB、相应控制与接口，以及板级安规和制造交接

布局评审先找出电流在开关沿突变的闭环、电压快速跳变的铜面，以及可能把耦合噪声当成控制信号的检测引脚。把三个答案标在同一版 PCB 上，再决定电容位置、铜宽、换层、散热和测点。绝缘要求在摆件前确定，原副边之间的最短路径在装配状态下复核。[ADI AN-136][S01] · [PI 布局指南][S02] · [IEC 60664-1][S12]

每个板次复制 [Excel 项目检查清单](../assets/电源PCB设计审查清单-v1.1.xlsx) 填写。AI 读取 [88 项结构化检查及来源索引](power-pcb-checklist.json)，按拓扑、专题和取证阶段筛选。模板从“未检查”开始。产品适用标准和实际限值由该项目登记。

## 一、先用原理图确定要追的铜

在开通和关断两幅原理图分别画出电流箭头，再找两种状态之间电流发生突变的支路。下面的路径用来**标记换流边界**。Buck 的上下管代表两个状态间电流换向的位置，正常工作时两管交替导通。反激要分别画原副边，两侧的功率电流经磁场耦合。[ADI AN-136][S01] · [PI 布局指南][S02]

| 拓扑与清单编号 | 优先围住的元件 | 还要单独检查 |
| --- | --- | --- |
| Buck 降压 · P01 | 局部输入电容 CIN、高侧管、低侧管或续流二极管 | 电感至负载的连续载流路径、输出取样端。 |
| Boost 升压、传统 CCM Boost PFC · P02 | 开关管、二极管或同步整流管、局部输出电容 COUT | 电感和输入侧的 RMS 电流。PFC 还要按线周期检查电流检测和驱动参考。 |
| 四开关 Buck-Boost · P03 | 输入电容与输入桥臂一组，输出电容与输出桥臂一组 | 按降压、升压、过渡模式标出实际工作的桥臂，双向机再查反向。 |
| 反激 CCM、DCM、QR · P04–P08 | 原边的本地输入电容、T1、Q1；次边的绕组、整流器、输出电容；钳位的脉冲充电支路 | 原边电流采样、辅助绕组的 VCC 与 ZCD/VS、同步整流取样、光耦反馈。 |
| LLC 半桥 · P09 | 本地母线电容与上下管 | 谐振电容、谐振电感和变压器的 RMS 路径，自举回流及谐振波形检测。 |
| LDO 后级 · P10 | 输入去耦回路、输出电容与负载的瞬态回路 | 实际料号允许的有效容量、ESR、稳定性及取样位置。 |

各拓扑的原厂对照可查 [ADI Buck／Boost][S01]、[TI 四开关升降压][S06]、[TI PFC 手册][S07]、[TI LLC 家族手册][S08]、[TI LDO 示例][S22]。反激可从 TI 参考板图 1 的原理图追至图 18、19。图 19 从板底观察，须对齐焊盘和视向再叠图。[UCC28740EVM-525 参考板][S05]

## 二、反激摆件的实际顺序

1. **先定隔离带与 T1 引脚方向。** 在图中划出一次侧、二次侧、可触及金属及接口边界，检查光耦、变压器、跨界电容、孔与紧固件。用该产品的绝缘协调表预留空间。[IEC 60664-1][S12] · [参考板图 18、19][S05]
2. **在 T1 和 Q1 旁把本地高频输入电容的两端接实。** 从陶瓷正焊盘出发，经 T1 初级、Q1、分流器（如有）回到陶瓷负焊盘。把去路和返回线同时高亮。如果负焊盘还要绕板回到 Q1 源极，即使电容外观看起来很近，回路仍可很大。输入储能电解保留自己的储能任务。高压 MLCC 查最高母线及瞬态、直流偏置后的容量、端间距和纹波；其他低 ESL 器件给出实际工作频段的阻抗依据。[PI 布局指南][S02] · [Murata 直流偏置说明][S10]
3. **沿绕组引脚就地闭合二次侧和钳位。** 次级绕组端 → 二极管或同步整流管 → 首颗输出高频电容 → 次级另一端。常见回母线 RCD 的充电路径为 Q1 漏极 → 钳位二极管 → 钳位电容 → 初级母线端 → 初级绕组 → 漏极。其他钳位形式按原理图重画。放电电阻按自身电压、电流波形检查。采用同步整流时，从 SR 管的漏源焊盘追到控制器的检测引脚。[PI 布局指南][S02] · [ST AN1326][S03] · [TI 同步整流布局][S25]
4. **缩板时分别比较铜路和器件装配。** 立式 RCD 电阻可节省投影面积。先画焊脚、成形引线、最高点和离板间隙，再核对平均功耗降额、工作电压、重复脉冲和热邻接。平台已有回母线 RCD 工程可从 Kc＝Vc/Vr＝2 试算。Vc 指钳位电容平均电压，Vr 指次级导通时折算到初级的反射电压。该值属于设计起点，最终按同一组实装 R、C 在两端输入下的实测或仿真应力选定。[Vishay PR 系列曲线示例][S14] · [PI 布局指南][S02]
5. **最后沿控制器真实参考脚查小信号。** QR 的辅助整流和 VCC 储能自成回路，ZCD/VS 在控制器规定的采样时刻对本地参考地观察。TL431 的分压、REF 和补偿应远离次边整流及高 dv/dt 铜。有快车道反馈时，在图中圈出输出直接影响光耦 LED 的交流路径；设置注入点时检查每条并行通路是否都被环路测量覆盖。[ST AN1326][S03] · [TI 辅助绕组误判分析][S04] · [onsemi TL431 快车道][S24] · [TI 环路测量][S21]

## 三、走线宽度、回路电感和开关节点各有判据

| 设计决定 | 如何判定 | 图板上留下什么 |
| --- | --- | --- |
| 功率铜有多宽 | 用成品铜厚、有效值电流、允许温升及压降核对最窄处。孔铜、焊盘热辐条、焊盘颈部、连接器可以主导压降和温升。直流电阻的损耗初估用 P＝Iᵣₘₛ²R，R 取该导体工作温度下的电阻。 | 成品叠层、最窄宽度、长度、孔径／孔铜、负载及温升依据。[IPC-2152 公开目录][S11] |
| 去回程怎么走 | 去回程紧邻、尽量短。跨层时一起安排相邻返回通道；避免参考面断裂或开槽导致绕行。比较方案时保留相同端口、层距与提取方法。 | 同层回路画边界，跨层附层别和剖面。记录回路电感的端口、频率和提取条件。[ADI AN-136][S01] |
| SW 铜铺多大 | 高 dv/dt 面积、下方重叠及至接口的耦合都会影响位移电流。按封装散热及 RMS 载流需要定铜面边界，再对照噪声、温度和受扰节点。 | SW 对邻层／散热器的叠图、相同工况下的温升和 EMI。[ADI AN-136][S01] · [Würth 实板对比][S18] |

**算例。** 假设在某次关断事件中，扣除工作电压、已建模的漏感钳位和器件封装贡献后，分给尚未建模 PCB 路径的过冲预算为 8 V。该路径在此边沿的电流变化率为 0.8 A/ns。用 ΔV ≈ L·|di/dt| 初筛，得 L ≈ 8 / 0.8 ＝ **10 nH**。L 是所定义端口间该闭环的等效电感。它只用于此次预算；最终以实际钳位、谐振、非线性电容和测量带宽下的 VDS 峰值核对。变压器漏感、封装和 PCB 建模边界必须能逐项对上。[ADI AN-136][S01] · [PI 布局指南][S02]

另一种耦合由 i＝C·dv/dt 描述。若开关铜到一块金属体的等效电容为 5 pF，边沿为 40 V/ns，该支路瞬时位移电流约 0.20 A。这个例子用来判断应查哪条共模返回路径；接口频谱仍取决于整条回路和测试配置。[ADI AN-136][S01] · [Würth EMC 对比][S18]

## 四、驱动、反馈与接口

- **驱动。** 从驱动供电电容、输出引脚、栅电阻、栅极一路追到源极／发射极，再回到驱动 COM。有 Kelvin 引脚时使用指定引脚。查共源电感、驱动电阻位置，以及最坏工况的误导通和栅压过冲。高侧自举电容直接跨 HB/HS。用器件 G、S 实际脚间波形评估栅压。[TI UCC21750-Q1][S09] · [TI 半桥 LLC][S08]
- **采样。** 分流器两端从对应焊盘独立引出，检测滤波靠近 IC。输出反馈从规格指定的电容或负载端同时引出电压和返回。按具体控制器定义 PGND/AGND 的连接方式，画出整流电流与控制参考是否共用铜段。闭环测量保留工作点、扰动幅度和原始曲线。[ADI AN-136][S01] · [TI 环路测量][S21]
- **EMI。** 在端口旁画出差模电流沿两根线的闭环，以及共模电流经寄生电容、机壳／环境返回的路径。把滤波器输入、输出分区，查邻层是否旁路了滤波网络。加输入 LC 或 π 滤波后复核阻尼及变换器稳定性。端口 TVS 的钳位效果也取决于接口到器件、器件到返回端两段的寄生电感。预扫记录实际线缆、人工网络、地平面、频段和检波方式。[TI AN-2162][S17] · [Würth ANP044][S18] · [TI 端口保护布局][S26]

## 五、绝缘、热与制造

**绝缘。** 按端子对建立绝缘表，写明适用产品标准、绝缘类型、工作电压波形、过电压类别、污染等级、材料组和海拔。空气间隙量空间最短距离，爬电距离沿绝缘表面量最短路径，绕组、胶带和板层间另核固体绝缘。开槽、涂覆、阻焊或板内层的处理均需对应条款。IEC 的公开页可核对标准范围与版本，具体数值应追到产品采用的条款和表号。绝缘承受高频周期电压时，按屏障两端的实际波形判断第 4 部分是否适用。[IEC 60664-1，第 3.1 版][S12] · [IEC 60664-4][S13]

**热。** 用实际铜层、热过孔、封装焊盘和工作姿态作热模型，记录损耗、环境温度、边界条件与网格／测点。封装手册的 θJA 对应特定试验板；从壳顶温度估结温时核对适用的热表征参数、功耗和安装条件。热焊盘网络、孔工艺、钢网和漏锡风险须与生产方对齐。[TI 热参数解释][S15] · [TI PowerPAD 工艺][S16]

**变压器内部。** 气隙附近的边缘磁场会改变邻近导体损耗。项目需要内部热点时，以实际绕组层序、气隙位置和材料建立剖面，分别报告最内层铜、两个磁芯气隙端面及边缘的峰值温度、坐标和温升 ΔT＝T热点−T环境。表面红外图只用于校核可见表面。内部预测应注明损耗分配、冷却边界、可达的测温位置及不确定度。[TDK 气隙资料][S23]

## 六、按板上的实际功能补查

| 板上电路或生产环节 | 应得出的结论 | 对应清单 |
| --- | --- | --- |
| 桥式逆变、PCS、双向电源 | 母线薄膜／高频电容对每个桥臂的闭环、换向与回生工况、故障关断是否受控。并联管分别比较栅极、源极和功率铜，再用支路电流和温差验均流。 | G01、G02。[TI 并联 MOSFET][S50] · [IEC 驱动系统范围][S33] |
| 多相和多路供电、直流热插拔 | 查每相采样参考、切相、各电源轨 EN／PG 依赖与掉电反灌。限流 MOSFET 的线性安全工作区要与实际充电或故障时间对应。 | G03–G05。[TI 多相控制器][S52] · [TI LM5069][S51] |
| 多层板、ADC、时钟和高速通信 | 查相邻参考层和换层返回。用器件边沿、ADC 采样时刻与共模范围判断 PWM 噪声、差分失配或电源谐振对接口的影响。外部线束接入后按适用端口验证抗扰。 | G06–G10。[ADI 混合信号版图][S54] · [TI 高速接口指南][S53] · [IEC EFT 方法][S57] |
| 制板、装配和量产测试 | 在 Gerber 和钻铣文件中复看铜、孔和隔离槽。确认钢网、散热孔、焊接、板边、净高及工装可达。核对返修、潮湿和转厂后受影响的证据。 | G11–G16。[IPC 刚性板制造清单][S49] · [IEC 湿热方法][S56] |

**安规专项。** 单板评审从产品用途、供电边界、可触及人员和保护类别开始。图板、装配、型式试验和量产另有各自的证据。涉及市电、高压直流、隔离、能量较大的输出或终端设备安全时，打开 [安规审查与绝缘路径记录](power-pcb-safety.md)。Excel 的「审查专题」可直接筛出 34 项安规检查，「绝缘路径」分别登记空气、沿面及固体绝缘。

## 七、怎样填写和关闭检查项

| 状态 | 何时使用 | 项目记录 |
| --- | --- | --- |
| 未检查 | 还没审到 | 保留默认状态。 |
| 通过 | 本阶段已有判据、实际结果与同版证据 | 写测点、工况、数值或可观察的几何事实，指向图层、位号、文件或波形。 |
| 需整改 | 已发现超限或明确违反适用要求 | 保留原值、限值和原因；写明改动、影响范围和下版复验。 |
| 待验证 | 限值未定，或缺模型、厂方资料、实测／适用证据 | 写缺口及补证条件。 |
| 不适用 | 本板拓扑、器件或产品边界不包含该项 | 写理由。样机尚未到位的适用测试填“待验证”。 |

**AI 执行顺序。** 先记录本板工况与评审阶段，逐项判断适用性；对每个适用项找到图板位置、判据和证据，再给状态。出现超限时记下最差工况及裕量，区分布局、器件、模型和测量接线的影响，允许改铜路、换／加器件，按原判据复查受影响的应力、热、环路和 EMI。版图、仿真和样机结论分别登记。项目要求实测而手上只有仿真时保留待验证。手册没有给出的统一线宽、间距、固定电容值、温升或穿越频率，应回到项目要求确定。[KiCad DRC][S20] · [Tektronix 探测方法][S19] · [TI 环路测量][S21]

## 一手资料索引

厂商应用笔记用于解释机理和提供布局对照。器件参数取实际料号和修订版，制造能力取生产方确认值。标准条目链接到发布方公开的范围或目录，项目采用的条款、表号和正式限值单独登记。

| 编号 | 类型 | 工程中查什么 | 原始资料 |
| --- | --- | --- | --- |
| S01 | 应用笔记 | Buck、Boost 导通状态与高频换流回路图，过孔配对、功率地与 Kelvin 采样。 | [Analog Devices · AN-136 · PCB Layout Considerations for Non-Isolated Switching Power Supplies][S01] |
| S02 | 设计工具指南 | 反激原边和次边的脉动电流、钳位回路、旁路与反馈布局。 | [Power Integrations · PI Expert · Appendix B: Printed Circuit Board Layout Considerations][S02] |
| S03 | 应用笔记 | 准谐振反激的 ZCD 和电流检测、控制器回流及实例。 | [STMicroelectronics · AN1326 · L6565 Quasi-Resonant Controller][S03] |
| S04 | 应用笔记 | 辅助绕组振铃对过压、欠压检测的影响，可对照控制器采样窗口。 | [Texas Instruments · SLUAAC5 · Flyback Aux Winding OVP and UVLO Fault Sensing Design and Troubleshooting Tips][S04] |
| S05 | 参考板 | 图 1 原理图、图 18 顶层铜、图 19 底层铜。从相同焊盘追踪初级、次级和反馈。底层图为底视图。 | [Texas Instruments · SLUUAL8 · UCC28740EVM-525 User’s Guide][S05] |
| S06 | 技术文章 | 四开关升降压在不同工作模式下的高 di/dt 回路。 | [Texas Instruments · SSZTAE5 · Four-switch buck-boost layout tip No. 1][S06] |
| S07 | 器件手册 | Layout Guidelines 与 Layout Example，电流检测、栅极及 CCM Boost PFC 功率级。 | [Texas Instruments · UCC28180 · CCM Boost PFC Controller][S07] |
| S08 | 器件手册 | UCC256404 产品页的家族手册，Layout Guidelines、谐振电容电压检测和半桥驱动。 | [Texas Instruments · UCC25640x · LLC Resonant Controller][S08] |
| S09 | 器件手册 | Layout 与 Layout Example，驱动供电去耦、驱动回路和发射极／源极参考。 | [Texas Instruments · UCC21750-Q1 · Isolated Single-Channel Gate Driver][S09] |
| S10 | 元件指南 | 高介电常数陶瓷电容在直流偏置下的容量变化。实际料号用其特性曲线。 | [Murata · Ceramic Capacitors FAQ · DC Bias Characteristics][S10] |
| S11 | 标准公开目录 | 导体载流与可接受温升；公开目录用于定位，具体设计图表查项目采用的授权版本。 | [IPC · IPC-2152 · Standard for Determining Current Carrying Capacity in Printed Board Design][S11] |
| S12 | 标准官方摘要 | 第 3.1 版。查适用范围、空气间隙、爬电、固体绝缘及海拔。具体限值须由适用产品标准及条款给出。 | [IEC · IEC 60664-1:2020+AMD1:2025 CSV · Insulation co-ordination, Part 1][S12] |
| S13 | 标准官方摘要 | 核对绝缘两端高频周期电压的适用条件，以及与第 1 部分和产品标准的关系。 | [IEC · IEC 60664-4:2005 · Consideration of high-frequency voltage stress][S13] |
| S14 | 元件手册 | 工作电压、环境温度降额、脉冲负载图和外形。曲线限于列明系列与波形。 | [Vishay · PR01, PR02, PR03 · High Power Metal Film Leaded Resistors][S14] |
| S15 | 应用笔记 | 结到环境热阻的测试板依赖性、ΨJT 等热表征参数的用途。 | [Texas Instruments · SPRA953D · Semiconductor and IC Package Thermal Metrics][S15] |
| S16 | 应用笔记 | 裸露焊盘、热过孔、漏锡及印刷钢网设计。以所选封装图为准。 | [Texas Instruments · SLMA002H · PowerPAD Thermally Enhanced Package][S16] |
| S17 | 应用笔记 | LISN 测量、输入滤波器、阻尼以及滤波器与变换器的相互作用。 | [Texas Instruments · AN-2162 / SNVA489C · Simple Success With Conducted EMI From DC-DC Converters][S17] |
| S18 | 应用笔记与实测比较 | 实板对比布局、器件及滤波方式对 EMC 的影响。 | [Würth Elektronik · ANP044 · Impact of the Layout, Components, and Filters on the EMC of Modern DC/DC Switching Controllers][S18] |
| S19 | 仪器应用笔记 | 根据参考点、共模电压、带宽和连接方式选择探头；查纹波与浮地测量示例。 | [Tektronix · 51W-60161 · Probing Techniques for Voltage Measurements on Power Supplies with Oscilloscopes][S19] |
| S20 | 工具手册 | 规则优先级、检查选项、例外、未连接项和与原理图的匹配。 | [KiCad · PCB Editor 10.0 · Design Rules and Design Rules Checker][S20] |
| S21 | 应用笔记 | 注入点阻抗、交流注入、测量连线与闭环环路传递函数。 | [Texas Instruments · SNVA364A · How to Measure the Loop Transfer Function of Power Supplies][S21] |
| S22 | 器件手册 | 输入和输出电容、工作条件与 Layout。可作为低噪声线性后级的查表示例。 | [Texas Instruments · TPS7A49 · Positive Linear Regulator][S22] |
| S23 | 磁芯资料 | 气隙边缘磁场与其附近绕组的附加损耗；与实际气隙和绕组结构结合使用。 | [TDK Electronics · Ferrite Cores with Distributed Air Gaps][S23] |
| S24 | 厂商技术讲义 | 第 12 页示意 TL431 与光耦的快、慢两条交流反馈路径。按实际补偿接法确定环路注入点。 | [onsemi · TND381/D · The TL431 in the Control of Switching Power Supplies][S24] |
| S25 | 器件手册 | Layout Guidelines 及示例，SR 漏源电压检测、驱动与功率回流路径的关系。 | [Texas Instruments · UCC24612 · High Frequency Synchronous Rectifier Controller][S25] |
| S26 | 应用笔记 | 连接器、TVS 与返回路径的寄生电感；图 2-1 与保护器件的摆放、接地示例。 | [Texas Instruments · SLVA680A · ESD Protection Layout Guide][S26] |
| S27 | 产品标准公开摘要 | 音视频、信息与通信设备，按能量源、接触人员及防护措施组织电击、起火和热伤害评估。 | [IEC · IEC 62368-1:2023][S27] |
| S28 | 国家标准信息页 | 中国市场音视频、信息技术和通信技术设备的适用标准入口。记录采用版本、实施状态和适用的国家差异。 | [国家市场监督管理总局／国家标准化管理委员会 · GB 4943.1-2022][S28] |
| S29 | 产品族标准公开摘要 | 电力电子变换系统和设备安全。结合专用产品标准、安装类别及系统边界选用。 | [IEC · IEC 62477-1:2022][S29] |
| S30 | 产品标准公开摘要 | 测量、控制和实验室设备，应用时核对相应特殊部分与测量端口。 | [IEC · IEC 61010-1:2010+AMD1:2016 CSV][S30] |
| S31 | 产品标准公开摘要 | 家用和类似用途电器，核对整机类别及适用的第 2 部分。 | [IEC · IEC 60335-1:2020+AMD1:2025 CSV][S31] |
| S32 | 产品标准公开摘要 | 医用电气设备的基本安全和基本性能，核对应用部分、MOOP/MOPP 及专用标准。 | [IEC · IEC 60601-1:2005+AMD1:2012+AMD2:2020 CSV][S32] |
| S33 | 产品标准公开摘要 | 可调速电力驱动系统的电、热及能量安全。 | [IEC · IEC 61800-5-1:2022][S33] |
| S34 | 基础标准公开摘要 | 电击防护通用原则及设备与装置之间的配合，区分保护接地、保护绝缘等措施。 | [IEC · IEC 61140:2016][S34] |
| S35 | 试验方法公开摘要 | 接触电流和保护导体电流的测量方法与测量网络。产品限值及状态另取自产品标准。 | [IEC · IEC 60990:2016][S35] |
| S36 | 基础标准公开摘要 | 用涂覆、灌封或模塑提供防污染保护时的适用条件、类型和资格试验。 | [IEC · IEC 60664-3:2016][S36] |
| S37 | 材料试验公开摘要 | 固体绝缘材料相比电痕化指数 CTI 和耐电痕化指数 PTI 的试验方法。材料组和采用条款需指明。 | [IEC · IEC 60112:2025][S37] |
| S38 | 元件标准公开摘要 | 电源抑制干扰电容及相关 RC 组合的额定、分类和试验。按连接位置核对 X/Y 类别。 | [IEC · IEC 60384-14:2023+AMD1:2025 CSV][S38] |
| S39 | 元件／产品标准公开摘要 | 一般用途开关型电源装置及其变压器的特殊要求和试验，需配合 Part 1 与产品要求使用。 | [IEC · IEC 61558-2-16:2021][S39] |
| S40 | 元件标准公开摘要 | 用于基本或加强绝缘的磁、电容耦合器。光耦应查自身适用文件和证书。 | [IEC · IEC 60747-17:2020][S40] |
| S41 | 认证机构说明 | 元件认可的适用条件、终端产品评价及可追溯性。 | [UL Solutions · The UL Component Recognition Classification][S41] |
| S42 | 认证机构说明 | 电气绝缘系统及热等级的相关标准入口，核实变压器材料组合与绝缘系统。 | [UL Solutions · Electrical Insulation Systems (EIS) Product Standards][S42] |
| S43 | 元件标准公开摘要 | 小型熔断器一般要求和适用范围。选型另查具体分册及料号。 | [IEC · IEC 60127-1:2023][S43] |
| S44 | 元件应用指南 | 区分交流／直流额定、分断能力、过载时间曲线、温度和浪涌 I²t。 | [Littelfuse · Fuseology Selection Guide][S44] |
| S45 | 元件数据与应用 | 持续异常过电压下的热脱扣保护及安装要求。对照实际 MOV 和保护配置。 | [Littelfuse · TMOV and iTMOV Series · Thermally Protected Varistors][S45] |
| S46 | 试验方法公开摘要 | 低压设备耐电压和冲击试验技术，指导设备、试验条件和测量。试验端点和判据来自产品规范。 | [IEC · IEC 61180:2016][S46] |
| S47 | 产品例行试验公开摘要 | 音视频、信息与通信技术设备的生产电气安全例行试验。仅在对应范围内采用。 | [IEC · IEC 62911:2025][S47] |
| S48 | 认证机构说明 | 按适用的板型、认证构造和装配热应力核查认可条件，与实际板厂和材料配对。 | [UL Solutions · PWB Sourcing Streamlined with Standardized Assembly Profiles][S48] |
| S49 | 制造指南 | 从设计输入、裸板加工、组装到检验与测试的交接与证据，具体能力按工厂确认。 | [Global Electronics Association（IPC） · IPC Checklist for Producing Rigid Printed Board Assemblies][S49] |
| S50 | 应用简报 | 并联功率 MOSFET 的载流、驱动与热路径对称，以及动态均流。 | [Texas Instruments · SLPA020 · Paralleling Power MOSFETs][S50] |
| S51 | 器件手册 | 直流热插拔前端、突入电流、MOSFET 线性 SOA、旁路和采样布局。 | [Texas Instruments · LM5069 · Hot Swap / Inrush Controller][S51] |
| S52 | 器件手册 | 多相电源的功率级、电流与电压检测、相间均流和布局。 | [Texas Instruments · TPS53681 · Multiphase Step-Down Controller][S52] |
| S53 | 应用笔记 | 高速接口的叠层、阻抗、回流、差分对换层与连接器布局。 | [Texas Instruments · SPRAAR7J · High-Speed Interface Layout Guidelines][S53] |
| S54 | 应用文章 | 混合信号板的分区、地平面、去耦与混合信号转换器周围的噪声路径。 | [Analog Devices · What Are the Basic Guidelines for Layout Design of Mixed-Signal PCBs?][S54] |
| S55 | EMC 方法公开摘要 | 浪涌抗扰度测试方法，端口、等级及性能判据由产品和使用环境确定。 | [IEC · IEC 61000-4-5:2014+AMD1:2017 CSV][S55] |
| S56 | 环境试验公开摘要 | 稳态湿热试验的范围与方法。按实际环境设置应力和恢复后的复验。 | [IEC · IEC 60068-2-78:2025][S56] |
| S57 | EMC 方法公开摘要 | 电快速瞬变脉冲群抗扰度方法。最终按适用产品规范选择端口和试验条件。 | [IEC · IEC 61000-4-4:2012][S57] |
| S58 | EMC 方法公开摘要 | 静电放电抗扰度测试，覆盖外壳、可触及连接与间接路径时按适用产品要求安排。 | [IEC · IEC 61000-4-2:2025][S58] |
| S59 | 设计研讨资料 | 用工作电压、瞬态、海拔、污染和材料组推导空气与沿面路径，对照项目采用的标准。 | [Texas Instruments · SDAA268 · Key Considerations to Select ISO Devices and Demystify Clearance and Creepage Distance][S59] |
| S60 | 认证机构技术问答 | 应用实例帮助定位电击、放电、阻燃、防护措施及元件采用问题，具体结论回查采用版条款。 | [UL Solutions · IEC 62368-1 · Ask the Engineers][S60] |

[S01]: https://www.analog.com/en/resources/app-notes/an-136.html
[S02]: https://piexpertonline.power.com/help/piexpert/en/topics/appendixb.htm
[S03]: https://www.st.com/resource/en/application_note/an1326-l6565-quasiresonant-controller-stmicroelectronics.pdf
[S04]: https://www.ti.com/lit/an/sluaac5/sluaac5.pdf
[S05]: https://www.ti.com/lit/ug/sluual8/sluual8.pdf
[S06]: https://www.ti.com/document-viewer/lit/html/SSZTAE5/GUID-1402DA8B-73DB-44B4-B203-A3AF307A6C45
[S07]: https://www.ti.com/lit/ds/symlink/ucc28180.pdf
[S08]: https://www.ti.com/product/UCC256404
[S09]: https://www.ti.com/lit/ds/symlink/ucc21750-q1.pdf
[S10]: https://www.murata.com/support/faqs/capacitor/ceramiccapacitor/char/0005
[S11]: https://www.ipc.org/TOC/IPC-2152.pdf
[S12]: https://webstore.iec.ch/en/publication/107319
[S13]: https://webstore.iec.ch/en/publication/2804
[S14]: https://www.vishay.com/docs/28729/pr010203.pdf
[S15]: https://www.ti.com/lit/an/spra953d/spra953d.pdf
[S16]: https://www.ti.com/lit/an/slma002h/slma002h.pdf
[S17]: https://www.ti.com/lit/an/snva489c/snva489c.pdf
[S18]: https://www.we-online.com/en/support/knowledge/application-notes?d=anp44-impact-of-the-layout-components-and-filters-on-the-emc-of-modern-dcdc-switching-controllers
[S19]: https://download.tek.com/document/Voltage%20on%20Power%20Supplies_App-Note_51W-60161-3.pdf
[S20]: https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html
[S21]: https://www.ti.com/lit/an/snva364a/snva364a.pdf
[S22]: https://www.ti.com/lit/ds/symlink/tps7a49.pdf
[S23]: https://www.tdk-electronics.tdk.com/en/2796388/products/product-catalog/ferrites-and-accessories/cores-with-distributed-air-gaps
[S24]: https://www.onsemi.com/pub/collateral/tnd381-d.pdf#page=12
[S25]: https://www.ti.com/lit/ds/symlink/ucc24612.pdf
[S26]: https://www.ti.com/lit/an/slva680a/slva680a.pdf
[S27]: https://webstore.iec.ch/en/publication/69308
[S28]: https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=862145EBF14F5CC3771FC64CE94A48DF
[S29]: https://webstore.iec.ch/en/publication/28936
[S30]: https://webstore.iec.ch/en/publication/59769
[S31]: https://webstore.iec.ch/en/publication/110266
[S32]: https://webstore.iec.ch/en/publication/67497
[S33]: https://webstore.iec.ch/en/publication/62103
[S34]: https://webstore.iec.ch/en/publication/23997
[S35]: https://webstore.iec.ch/en/publication/24992
[S36]: https://webstore.iec.ch/en/publication/26148
[S37]: https://webstore.iec.ch/en/publication/79781
[S38]: https://webstore.iec.ch/en/publication/108455
[S39]: https://webstore.iec.ch/en/publication/65385
[S40]: https://webstore.iec.ch/en/publication/33841
[S41]: https://www.ul.com/thecodeauthority/knowledge/ul-component-recognition-classification
[S42]: https://www.ul.com/resources/electrical-insulation-systems-eis-product-standards
[S43]: https://webstore.iec.ch/en/publication/65528
[S44]: https://www.littelfuse.com/assetdocs/fuseology-selection-guide?assetguid=fa4aa360-f6c4-4eec-88a6-3d7ec3fe57d5
[S45]: https://www.littelfuse.com/assetdocs/varistors-tmov-datasheet?assetguid=bd475732-1071-4352-b8aa-f78b0007eb05
[S46]: https://webstore.iec.ch/en/publication/25234
[S47]: https://webstore.iec.ch/en/publication/72287
[S48]: https://www.ul.com/news/pwb-sourcing-streamlined-standardized-assembly-profiles
[S49]: https://www.electronics.org/sites/default/files/documents/PCBA-Checklist.pdf
[S50]: https://www.ti.com/document-viewer/lit/html/slpa020
[S51]: https://www.ti.com/lit/ds/symlink/lm5069.pdf
[S52]: https://www.ti.com/product/TPS53681
[S53]: https://www.ti.com/lit/an/spraar7j/spraar7j.pdf
[S54]: https://www.analog.com/en/resources/analog-dialogue/articles/what-are-the-basic-guidelines-for-layout-design-of-mixed-signal-pcbs.html
[S55]: https://webstore.iec.ch/en/publication/61166
[S56]: https://webstore.iec.ch/en/publication/82357
[S57]: https://webstore.iec.ch/en/publication/4222
[S58]: https://webstore.iec.ch/en/publication/68954
[S59]: https://www.ti.com/lit/an/sdaa268/sdaa268.pdf
[S60]: https://www.ul.com/resources/iec-62368-1-ask-engineers-question-and-answer-page
