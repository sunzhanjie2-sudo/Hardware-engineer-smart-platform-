# 第三方组件与来源

Windows 便携发行包附有 `licenses/`。文件 `versions.txt` 列出本包内的 Python 及主要依赖版本。Qt 动态库、PySide6 扩展和插件位于 `_runtime`。可以在复制出的发行目录中替换 ABI 兼容的库，或从仓库源码构建应用以使用自己构建的库。

- **Qt 6.11.1、PySide6-Essentials 6.11.1、Shiboken6 6.11.1** 随公开便携包分发。Qt 和 Qt for Python 保留各自版权与 LGPLv3 条款。副本位于 `licenses/LGPL-3.0-only.txt` 和 `licenses/GPL-3.0-only.txt`。Qt 内嵌第三方组件名称、许可和版权见 Qt 6.11 清单。[Qt 对应版本源代码](https://download.qt.io/archive/qt/6.11/6.11.1/) · [PySide6 与 Shiboken6 对应版本源代码](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.1-src/) · [Qt 第三方组件清单](https://doc.qt.io/qt-6.11/licenses-used-in-qt.html)
- **CPython、Pillow、openpyxl、et_xmlfile、fastjsonschema、PyInstaller** 保留随包中的各自许可和版权。PyInstaller 分发许可与 bootloader 例外见随包的 COPYING。[CPython](https://www.python.org/downloads/source/) · [Pillow](https://github.com/python-pillow/Pillow) · [openpyxl 与 et_xmlfile](https://foss.heptapod.net/openpyxl) · [fastjsonschema](https://github.com/horejsek/python-fastjsonschema) · [PyInstaller](https://github.com/pyinstaller/pyinstaller)
- **静态绘图依赖**。Windows 版使用 NumPy、Matplotlib、ContourPy、cycler、fontTools、kiwisolver、packaging、pyparsing、python-dateutil 和 six。版本号和随各软件包分发的许可声明可在便携包的 `licenses/` 中查阅。
- **KiCad 库资料**。示例中取自或改编自 KiCad 官方库的符号与封装归 KiCad 库贡献者所有，适用 CC BY-SA 4.0 及 KiCad 库例外。图板中 `${KICAD10_3DMODEL_DIR}` 所指的模型由本机 KiCad 提供。[KiCad 库许可与例外](https://www.kicad.org/libraries/license/)

KiCad、LTspice、Elmer、Blender、开关电源设计软件及厂商 SPICE 和机械模型各自从原发布方获取。工程文件中保留料号、仿真模型名和参考资料，以便复核时匹配版本。
