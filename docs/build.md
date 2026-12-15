# 源码运行与 Windows 打包

使用 Windows x64、Python 3.13 和 PowerShell 7。应用包内的 GUI 运行于 Qt Widgets。各原生工程工具独立安装，在软件库中绑定本机路径。

## 运行与测试

从仓库根目录执行。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe workbench.py
.\.venv\Scripts\python.exe hwflow.py power-workflow --format markdown
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

核心测试可在空平台数据目录运行。原生工具联测需配置 KiCad、LTspice、Elmer 及 GCC 兼容编译器，设置 `HWFLOW_NATIVE_TEST=1` 后运行同一测试命令。外部科学脚本所需 Python 包见 [requirements-science.txt](../requirements-science.txt)，计算、热模型和装配工具按各配方输入准备。

## 生成公开便携包

使用新虚拟环境安装构建依赖。该配方使用 PySide6-Essentials。

```powershell
py -3.13 -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install -r requirements-build.txt
.\build-public.ps1 -Python .\.venv-build\Scripts\python.exe
```

`build-public.ps1` 在 `.build/public-windows/distribution/` 生成 `Hardware-Engineer-Smart-Platform-Windows-x64.zip`。解压时保持目录结构。桌面 EXE 从 `_runtime` 读取 Qt、Python 与内置配方，`hwflow.exe` 是独立命令行程序。ZIP 同时提供 AI 说明、模板、Schema 和第三方许可。

如需附带与已核查的 r10 板次相符的数值示例，在构建命令中增加 `-QR92Reader <同版报告输入.json的路径>`。程序复核计划、图板、证据和文件摘要后，仅将验证明细、四张表和索引加入发行包。无原件时省略该选项，默认包保留阅读说明。

发布时可用 PowerShell 的 `Get-FileHash -Algorithm SHA256` 核对 Release 中的 `SHA256SUMS.txt`。应用首次运行后将本地项目与软件登记保存到 EXE 同目录的「平台数据」。项目及相关原件备份时应与数据库一起保存。

## 外部工具和项目数据

| 入口 | 用法 |
| --- | --- |
| 软件库 | 登记本机 KiCad、LTspice、Elmer、Blender 等可执行程序。图板审查调用安装目录的 `kicad-cli.exe`。 |
| `HWFLOW_CODE_ROOT` | 可选，设置用于寻找本机开关电源设计、ScopeHost、AutoTestHost 等工程工具的上级目录。 |
| `HWFLOW_SCIENCE_PYTHON` | 可选，指定包含配方所需科学库的 Python 可执行文件。 |
| `HWFLOW_C_COMPILER` | 可选，指定固件接口联测使用的 GCC 兼容编译器。 |
| `hwflow.exe --data <目录>` | 指定另一套平台数据库与运行记录目录，此参数位于子命令前。 |

示例库位于各板的 `kicad` 子目录，项目级库表使用 `${KIPRJMOD}`。直接浏览、审查电气连接和导出制造文件可使用 KiCad 10。完整 3D 预览需要安装项目引用的官方 3D 库与选用器件模型，机械文件另在示例的 `mechanical` 目录提供。

[工作台操作手册](../WORKBENCH.md) · [第三方组件与来源](third-party.md)
