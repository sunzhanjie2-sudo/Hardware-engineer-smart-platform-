# 本机工程配方

48 V 输入、24 V 输出、20 W 同步 BUCK 配方来自本机 BUCK-48V-24V-20W-Hardware 的 r04 工程。源工程提供器件及网表定义、布线、四层叠层与寄生提取端口、LTspice 行为模型、损耗假设和有限体积热边界。器件数据出处随 specification.json 保留。

平台复制配方和版本输入到每次运行的独立目录。platform_case.py 将单工况的网表生成、原生批处理和波形归约接入可取消的任务流程。board_inspect.py 使用本机 KiCad 的 pcbnew 读取闭合板框、孔位、封装包围盒、铜层、走线与钻孔尺寸，坐标单位为毫米。
