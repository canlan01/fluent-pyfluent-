"""Windows 拖放菜单。只拼接参数列表，不把用户路径当作命令执行。"""
import subprocess
import sys
from pathlib import Path
from burner_mesh import DEFAULT

# 拖放时 Windows 传入文件名；双击时请用户粘贴绝对路径。
entry = sys.argv[1] if len(sys.argv) > 1 else ""
if not entry:
    print("原始示例：", DEFAULT)
    entry = input("粘贴几何文件完整路径，或输入 0 使用原始示例：").strip().strip('"')
if not entry:
    sys.exit("未指定几何，已取消。")
src = DEFAULT if entry == "0" else Path(entry).resolve()
print("本次几何：", src)
# 预检和正式建网分开，避免首次操作直接启动三组计算。
options = {"1": ["--inspect"], "2": ["--level", "coarse"], "3": ["--level", "medium"],
           "4": ["--level", "fine"], "5": ["--level", "all"], "6": ["--plan", "--level", "all"]}
print("1 仅检查体标签   2 粗网格   3 中网格   4 细网格   5 依次三档   6 仅看参数")
choice = input("选择编号，其他键取消：").strip()
if choice not in options:
    sys.exit("已取消。")
# 复用当前解释器，保留建网脚本返回码。
script = Path(__file__).with_name("burner_mesh.py")
sys.exit(subprocess.call([sys.executable, "-u", str(script), str(src), *options[choice]]))
