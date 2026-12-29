"""燃烧器多面体网格工具。用法见 README.md。所有长度参数均为 mm。"""
import argparse
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# ===== 用户配置区：改结构后先核对这里。也可从命令行传几何文件路径。=====
HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
DEFAULT = PROJECT / "geometry/flow1116_verified.scdoc"  # 默认原始示例；换结构应指定新文件
CORES = 4                         # Fluent 并行进程数，受许可证和机器资源限制
FACTORS = {"coarse": 1., "medium": 1.382, "fine": 1.9}  # 三档尺寸缩小倍数
MIN_MM, MAX_MM = 0.37, 7.0        # 粗网格全局最小、最大尺寸
GAS_MM = 0.85                     # 燃气入口面尺寸，不是喷口直径
BOI = {                           # 键为独立加密体名称后缀，值为粗网格目标尺寸
    "boi_shear": 1.32,            # 旋流剪切层
    "boi_recirculation": 2.60,    # 下游回流区
    "boi_reaction": 1.58,         # 火焰反应区
}
FLUID = ["whirl", "gas-in", "flame", "flame2"]  # 预期流体体区，注意 gas-in 与 gasin 不同
AIR, GAS, OUT = "airin", "gasin", "out_faust2"  # 两个质量入口和一个 outflow
LAYERS, RATE, TRANSITION = 3, 1.15, 0.25       # 边界层层数、增长率、过渡比
IMPROVE = [0.33, 0.35, 0.36]                  # 逐次改善低质量单元，不保证结果达标
LIMIT = 0.30                                   # 最终以求解器最小正交质量严格大于此值验收
# ===== 常规使用无需修改以下流程 =====


def save(path, data):
    """把参数、识别结果和检查结论保存为易读的 JSON。"""
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def parameters(level, factor=None):
    """沿用已试划的缩放规律，统一细化全局、入口、加密体和曲率控制。"""
    k = FACTORS[level] if factor is None else factor
    if not math.isfinite(k) or k <= 0 or not 0 < MIN_MM < MAX_MM:
        raise ValueError("检查缩放倍数、最小和最大尺寸")
    if len({AIR, GAS, OUT}) != 3 or len(set(FLUID)) != len(FLUID):
        raise ValueError("边界名或体区名重复")
    if any(not math.isfinite(x) or x <= 0 for x in [GAS_MM, *BOI.values()]):
        raise ValueError("局部尺寸必须为正数")
    # 表面网格也控制间隙分辨率。加密时减小增长率和曲率法向角。
    surface = dict(MinSize=MIN_MM/k, MaxSize=MAX_MM/k, GrowthRate=1+0.20/k,
                   CellsPerGap=2*k, CurvatureNormalAngle=16/k)
    return dict(level=level, factor=k, surface=surface, gas=GAS_MM/k,
                boi={key: val/k for key, val in BOI.items()}, fluid=FLUID,
                boundaries=[AIR, GAS, OUT], layers=[LAYERS, RATE, TRANSITION],
                improve=IMPROVE, limit=LIMIT, cores=CORES)


def resolve_labels(labels):
    """导入后 BOI 通常带文件名前缀。拒绝匹配不到或同名歧义。"""
    chosen = {}
    for key in BOI:
        matches = [s for s in labels if s == key or s.endswith("-"+key)]
        if len(matches) != 1:
            raise ValueError(f"{key} 匹配到 {matches}，检查 labels.json 与 CAD 命名")
        chosen[key] = matches[0]
    # 防止新增体被误当作流体，或旋流体区丢失。
    rest = sorted(s for s in labels if s not in chosen.values())
    if rest != sorted(FLUID):
        raise ValueError(f"导入体标签 {rest} 与预期 {FLUID} 不同，请复核几何及 FLUID")
    return chosen


def build(src, dest, cfg, inspect):
    """实际启动 Fluent Meshing。独立进程运行以捕获完整 Fluent 控制台记录。"""
    # 保留已有代理例外，避免本机 gRPC 通信被转发。
    host = socket.gethostname()
    os.environ["NO_PROXY"] = ",".join([os.getenv("NO_PROXY", ""), "localhost",
                                       "127.0.0.1", host, socket.gethostbyname(host)])
    import ansys.fluent.core as pyfluent
    session = pyfluent.launch_fluent(product_version="23.1.0", mode="meshing",
        precision="double", processor_count=CORES, ui_mode="hidden_gui",
        additional_arguments="-driver null", cwd=str(dest), start_timeout=180)
    try:
        w = session.workflow
        task = w.TaskObject

        def run(name, **args):
            """给工作流任务赋参数，任何一步失败均停止后续任务。"""
            print(">>>", name, args, flush=True)
            t = task[name]
            if args:
                t.Arguments.update_dict(args)
            ok = t.Execute()
            print(name, t.Arguments(), ok)
            if not ok:
                raise RuntimeError("任务失败："+name)

        def child(parent, name, **args):
            """建立局部尺寸或边界层子任务，等待 2023 R1 注册新任务。"""
            t = task[parent]
            t.Arguments = args
            t.AddChildToTask()
            t.InsertCompoundChildTask()
            time.sleep(1)
            # 23.1 首次执行子任务有时尚未同步参数。先读回，异常时按旧脚本重试一次。
            print(task[name]())
            task[name].Arguments = args
            try:
                run(name)
            except RuntimeError:
                time.sleep(2)
                if name not in task.get_object_names():
                    t.InsertCompoundChildTask()
                    time.sleep(2)
                print(task[name]())
                run(name, **args)
        # 1. 导入封闭的纯流体模型，输入几何单位统一为 mm。
        w.InitializeWorkflow(WorkflowType="Watertight Geometry")
        run("Import Geometry", FileName=str(src), LengthUnit="mm")
        task["Add Local Sizing"].Arguments = {}
        task["Generate the Surface Mesh"].Arguments = {}
        # 2. 读取 BOI 模式可见的标签；此列表不包含所有边界面。
        ctrl = session.meshing.AddLocalSizingWTM.create_instance()
        ctrl.BOIExecution = "Body Of Influence"
        labels = list(ctrl.BOIFaceLabelList.allowed_values())
        save(dest/"labels.json", labels)
        print("导入标签", labels)
        chosen = resolve_labels(labels)
        if inspect:
            return  # 预检只读取标签，不生成网格
        # 3. 按独立 BOI 局部加密，名称沿用原工作流。
        surface = cfg["surface"]
        for key, size in cfg["boi"].items():
            name = "ref_"+key[4:] if key.startswith("boi_") else "ref_"+key
            if key == "boi_recirculation":
                name = "ref_recirc"
            child("Add Local Sizing", name, BOIControlName=name, BOIZoneorLabel="label",
                  BOIScopeTo="faces", BOIExecution="Body Of Influence",
                  BOIFaceLabelList=[chosen[key]], BOISize=size, BOIGrowthRate=surface["GrowthRate"])
        # 4. 燃气入口单独采用面尺寸控制，再生成全局面网格。
        child("Add Local Sizing", "gas_face", BOIControlName="gas_face",
              BOIExecution="Face Size", BOIFaceLabelList=[GAS], BOISize=cfg["gas"])
        run("Generate the Surface Mesh", CFDSurfaceMeshControls=surface)
        # 5. 纯流体、无空腔；把相接流体区域间的壁转为内部面。
        desc = "Describe Geometry"
        task[desc].Arguments = dict(SetupType="The geometry consists of only fluid regions with no voids",
                                    WallToInternal="Yes")
        update = task[desc].UpdateChildTasks
        update._get_file_purpose = lambda arg: None  # 本机 PyFluent 23.1 更新任务树兼容处理
        update(SetupTypeChanged=True)
        run(desc)
        # 6. 指定边界类别。此处不写任何质量流量、燃烧机理或温度。
        names = cfg["boundaries"]
        run("Update Boundaries", BoundaryLabelList=names, OldBoundaryLabelList=names,
            OldBoundaryLabelTypeList=["wall"]*3,
            BoundaryLabelTypeList=["mass-flow-inlet", "mass-flow-inlet", "outflow"])
        run("Update Regions")
        # 7. 壁面平滑过渡边界层和多面体体网格。
        child("Add Boundary Layers", "wall_layers", BLControlName="wall_layers",
              NumberOfLayers=LAYERS, Rate=RATE, TransitionRatio=TRANSITION)
        run("Generate the Volume Mesh", VolumeFill="polyhedra",
            VolumeFillControls=dict(TetPolyMaxCellLength=surface["MaxSize"],
                                    GrowthRate=surface["GrowthRate"]))
        # 8. 逐档改善并导出；文件存在不代表通过验收。
        for q in IMPROVE:
            print("改善正交质量", q, session.meshing.ImproveVolumeMesh(CellQualityLimit=q))
        session.tui.file.write_mesh(str(dest/"poly.msh.h5"))
        # 9. 切换至求解器，用米制网格检查体积、面面积和正交质量。
        session = session.switch_to_solver()
        session.tui.mesh.check()
        session.tui.mesh.quality()
        session.tui.file.write_case(str(dest/"check.cas.h5"))
    finally:
        session.exit()  # 成功、预检返回或异常均释放本次 Fluent 会话


def topology(path):
    """读取 HDF5 中的单元分区数目以及所有面区类型，兼容本项目的 h5py 路径。"""
    sys.path.insert(0, str(PROJECT/"logs/h5tools"))
    import h5py
    with h5py.File(path) as f:
        grid = f["meshes/1"]
        cells, faces = [grid[x+"/zoneTopology"] for x in ("cells", "faces")]

        def mapping(zone, values):
            # 名称按分号拆分，防止重名区在字典中被静默合并。
            names = zone["name"][0].decode().split(";")
            if len(set(names)) != len(names) or len(names) != len(values):
                raise ValueError("分区名称重复或数据不完整")
            return dict(zip(names, map(int, values)))

        return (mapping(cells, cells["maxId"][:]-cells["minId"][:]+1),
                mapping(faces, faces["zoneType"][:]))


def audit(log, mesh, case):
    """以求解器日志和导出文件交叉检查，任何指标缺失均不判通过。"""
    txt = log.read_text(encoding="utf8", errors="replace")
    def number(key):
        # 使用最后一次求解器报告，避免采到质量优化前的数值。
        hits = re.findall(re.escape(key)+r"\s*([\d.eE+-]+)", txt, re.I)
        if not hits or not math.isfinite(float(hits[-1])):
            raise ValueError("日志缺失有效指标："+key)
        return float(hits[-1])

    cells, faces = topology(case)
    raw, _ = topology(mesh)
    q = number("Minimum Orthogonal Quality =")
    v = number("minimum volume (m3):")
    area = number("minimum face area (m2):")
    # 20 和 36 分别为本机 23.1 HDF5 的质量流量入口和 outflow 类型号。
    checks = {
        "solver_check": "Checking mesh" in txt and not re.search(
            r"mesh check failed|too small area|negative cell volume", txt, re.I),
        "quality": q > LIMIT, "positive": v > 0 and area > 0,
        "cells": raw == cells and set(cells) == set(FLUID) and min(cells.values()) > 0,
        "in_out": all(faces.get(k) == v0 for k, v0 in [(AIR, 20), (GAS, 20), (OUT, 36)])
                  and {k for k, t in faces.items() if t in (20, 36)} == {AIR, GAS, OUT},
    }
    return dict(passed=all(checks.values()), checks=checks, total=sum(cells.values()),
                min_orthogonal=q, min_volume_m3=v, min_area_m2=area,
                volume_m3=number("total volume (m3):"), max_aspect=number("Maximum Aspect Ratio ="),
                cells=cells, face_types=faces)


def main():
    """命令行入口。每次生成独立目录，三档串行运行，失败后不再启动下一档。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", nargs="?", type=Path, default=DEFAULT, help="SCDOC 或 PMDB 文件")
    parser.add_argument("--level", choices=[*FACTORS, "all"], default="coarse")
    parser.add_argument("--factor", type=float, help="覆盖单档缩放倍数")
    parser.add_argument("--plan", action="store_true", help="只显示参数，不启动 Fluent")
    parser.add_argument("--inspect", action="store_true", help="仅导入核对体标签")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    src = args.geometry.resolve(strict=True)
    if src.suffix.lower() not in (".scdoc", ".pmdb") or not src.is_file():
        parser.error("请输入 .scdoc 或 .pmdb 文件")
    if args.level == "all" and args.factor is not None:
        parser.error("--factor 只能与单档一起用")
    if args.worker:
        # 子进程只负责 Fluent，输出由父进程保存。
        cfg = json.loads((args.worker/"settings.json").read_text(encoding="utf8"))
        return build(src, args.worker, cfg, args.inspect)
    levels = list(FACTORS) if args.level == "all" and not args.inspect else [args.level if args.level != "all" else "coarse"]
    for level in levels:
        cfg = dict(parameters(level, args.factor), geometry=str(src), inspect=args.inspect)
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        if args.plan:
            continue
        kind = "inspect" if args.inspect else level
        dest = HERE/"runs"/(datetime.now().strftime("%Y%m%d_%H%M%S_%f_")+kind)
        dest.mkdir(parents=True, exist_ok=False)
        save(dest/"settings.json", cfg)
        log = dest/"fluent.log"
        print("运行记录：", log, flush=True)
        # 复制输入到新目录，避免 CAD 转换复用同名旧 PMDB，也不把缓存写回原几何旁。
        import shutil
        local = dest/("burner"+src.suffix.lower())
        shutil.copyfile(src, local)
        cmd = [sys.executable, "-u", str(Path(__file__).resolve()), str(local), "--worker", str(dest)]
        if args.inspect:
            cmd.append("--inspect")
        with log.open("wb") as out:
            code = subprocess.call(cmd, stdout=out, stderr=subprocess.STDOUT,
                                   env=dict(os.environ, PYTHONUTF8="1"))
        if code:
            print(log.read_text(encoding="utf8", errors="replace")[-1500:])
            raise SystemExit("Fluent 任务失败，详见 "+str(log))
        if args.inspect:
            print("导入体标签通过：", (dest/"labels.json").read_text(encoding="utf8"))
            continue
        result = audit(log, dest/"poly.msh.h5", dest/"check.cas.h5")
        save(dest/"quality.json", result)
        print("单元数", result["total"], "最小正交质量", result["min_orthogonal"])
        if not result["passed"]:
            raise SystemExit("未通过验收，请检查 quality.json 和 fluent.log")
        print("PASS", dest/"poly.msh.h5")


# 作为模块导入时不会启动 Fluent，方便独立复核历史网格。
if __name__ == "__main__":
    main()

