# 燃烧器 Fluent Meshing 自助建网

适用环境为本项目 Windows、Fluent 2023 R1、已有 fluent_env 和 Fluent_Project/logs/h5tools。保留 mesh_tool 在 Fluent_Project 下。工具生成网格和检查用 case，流程到此结束，不会修改 m-1200、迁移物理模型、点火或迭代。

## 第一次操作

1. 在 SpaceClaim 中将 [已有模型](../geometry/flow1116_verified.scdoc) **另存为新文件**，例如 D:\mysoftset\python_systom\Fluent_Project\geometry\burner_v2.scdoc。改结构后更新相应流体域，保存并关闭。尽量用英文短路径，推荐自包含的 SCDOC。
2. 把新文件拖到 [run_mesh.cmd](run_mesh.cmd)，选 **1** 预检。也可双击后粘贴文件路径。输入 0 才会使用原始示例。菜单 6 仅显示参数，不启动 Fluent。
3. 看 labels.json 中的体标签。确认四个流体体区和三个 BOI 后，再拖一次选 **2** 试划粗网格。预检不能确认入口面、BOI 实际位置或流体连通性。
4. 等控制台打印 PASS。打开本次目录的 check.cas.h5，检查尺寸、喷口、旋流叶片、间隙、加密区与边界层。对比原网格时注意位置和法向，特别确认新开孔没有被设置为壁面。
5. 如需验证，保持同一版 CAD 和参数，分别选 **3、4** 生成中、细网格。选 **5** 会从粗到细重新跑三档，某档未通过会停止。每一档都新建目录，不会复用先前生成的粗网格。

## 改结构后先检查什么

|改动|在 SpaceClaim 或脚本中要做的事|
|---|---|
|改变叶片角度、长度、数量|更新 whirl 流体域，检查叶片尾缘和最窄流道。确认 boi_shear 覆盖新的剪切层。改变通道数量时检查新增内部面。|
|改变喷嘴孔径、位置或数量|保留 gasin 入口面命名，检查 gas1 等实际喷口。GAS_MM 只约束 gasin，不能保证下游小孔分辨率。需要时在小孔周围增加 BOI。原点火球位置须在后续求解时重定。|
|改变燃烧室直径或长度|复核出口和内部监测面，重定位反应区、回流区。原始流场导出的范围只能作起点。|
|更改体区或标签名|编辑 burner_mesh.py 顶部 FLUID、AIR、GAS、OUT、BOI，与导入后的标签相符。新增入口类型或数量还需改 Update Boundaries 和 audit。|
|新增实体壁、共轭传热、非共形接口或开放几何|当前纯流体、无空腔和 WallToInternal 设置不再适用。先调整几何描述、接口与区域检查，不要直接套用。|

**几何准备**：入口和出口用面命名选择，其他流体接触面按原模型保留共享拓扑，流体域应封闭且不重叠。BOI 为独立影响体，允许与流体域重叠，不能与流体合并、相减或作为求解体区。使用毫米。若选择 PMDB，必须从本次新几何重新生成，不能沿用旧缓存。脚本只读取几何，不自动改 CAD。

原模型圆柱以 y 轴为中心，位置来自原始第 1116 步流场，详见 [原始分析](../mesh_trial/flow10.md)。

|BOI 体名|y 范围 mm|半径 mm|粗档目标尺寸 mm|
|---|---:|---:|---:|
|boi_shear|−45.2 至 −29|31|1.32|
|boi_reaction|−27.8 至 1|48|1.58|
|boi_recirculation|1.2 至 55|30|2.60|

例如要给新喷口局部加密，在 SpaceClaim 另建独立影响体，命名 boi_nozzle，在 BOI 字典内加一行 `"boi_nozzle": 0.60,`。0.60 mm 仅为写法示例，需按孔径和目标分辨率选值。若希望局部尺寸低于全局最小值，同时复核 MIN_MM。只改字典中的数字不会移动或生成几何加密体。

## 代码与 Fluent 操作对照

[主程序 burner_mesh.py](burner_mesh.py) 按功能和关键参数写有中文注释。脚本从原 flow_mesh.py、grid_series.py、accept_mesh.py 整理而来。

|顺序|Fluent 操作及代码|目的|
|---|---|---|
|1|parameters → launch_fluent|选尺寸档位，启动双精度 Meshing，默认 4 核|
|2|Watertight Geometry → Import Geometry|导入 mm 几何，resolve_labels 匹配体名称|
|3|Add Local Sizing → Body Of Influence、Face Size|分别对各 BOI 和 gasin 加密|
|4|Generate the Surface Mesh|应用尺寸、增长率、每间隙单元数和曲率法向角|
|5|Describe Geometry → Update Boundaries → Update Regions|纯流体、接触面内部化，airin/gasin 为质量流量入口，out_faust2 为 outflow。out-faust1 是内部面|
|6|Add Boundary Layers|平滑过渡 3 层，增长率 1.15，过渡比 0.25。后续结合求解结果检查 y+|
|7|Generate the Volume Mesh|多面体，最大尺寸和增长率与面网格控制同步|
|8|ImproveVolumeMesh → write_mesh|依次改善 0.33、0.35、0.36 阈值以下的低质量单元|
|9|switch_to_solver → mesh.check → mesh.quality → audit|保存检查用 case，读取日志和 HDF5 复核|

## 尺寸控制和历史结果

缩放倍数 k 越大，尺寸越小。全局最小、最大及气体入口尺寸分别为 0.37/k、7/k、0.85/k mm。BOI 尺寸同样除以 k。增长率 1+0.20/k，每间隙单元数 2k，曲率法向角 16°/k。k 是输入缩放倍数，计算 GCI 时要另算实际有效加密比。

|档位|k|原模型历史单元数|历史最小正交质量|
|---|---:|---:|---:|
|coarse|1|422053|0.360001|
|medium|1.382|917633|0.360030|
|fine|1.9|2044455|0.360051|

更改几何后网格量、质量和流场都会变。先试粗档并检查局部分辨率，再调尺寸。不要把旧网格和新几何混成一套无关性验证。完整历史参数见 [网格表](../mesh_trial/grid_series.md)。

## PowerShell 命令

在工作区运行。将第二行换成自己的文件路径，以下命令按需选一条。直接执行主程序而省略几何参数会使用原始示例。

```powershell
Set-Location D:\mysoftset\python_systom
$cad = 'D:\mysoftset\python_systom\Fluent_Project\geometry\flow1116_verified.scdoc'
$py = '.\fluent_env\Scripts\python.exe'
$tool = '.\Fluent_Project\mesh_tool\burner_mesh.py'
$env:PYTHONUTF8 = '1'
# 只预览三档参数
& $py $tool $cad --plan --level all
# 只导入检查体标签
& $py $tool $cad --inspect
# 试划粗网格
& $py $tool $cad --level coarse
# 仅划中网格或细网格
& $py $tool $cad --level medium
& $py $tool $cad --level fine
# 依次生成三档
& $py $tool $cad --level all
# 单档指定自定义缩放倍数，以 settings.json 的 factor 为准
& $py $tool $cad --factor 1.15
```

## 如何确认成功

每次输出到 mesh_tool/runs/日期_时间_档位/。终端显示完整日志路径。新目录中的 burner.scdoc 或 burner.pmdb 是输入副本。settings.json 记录实际参数，labels.json 记录体标签，fluent.log 记录各任务和错误。工作目录与输出路径尽量保持简短，预留足够磁盘空间。

- **poly.msh.h5** 是要使用的 Fluent 多面体网格。**check.cas.h5** 是检查用的米制 case，没有原始燃烧设置。
- **quality.json** 中 passed 为 true 且控制台显示 PASS，才表示通过自动检查。脚本检查最小正交质量严格大于 0.30、最小面面积和单元体积为正、网格检查日志、两份文件的分区单元数及指定进出口类型。未通过或缺少报告时不要把目录里的中间文件当成合格网格。
- 新结构可改变内部面数，因此不会要求所有面与旧模型完全相同。请人工核对 face_types 和实际几何。还需检查流体体积、间隙、边界层、BOI 覆盖及新增壁面。原始模型 y 约为 −0.104 至 0.275 m，可作原版单位核对。
- 若导入失败，检查是否安装并许可 Fluent 和 CAD 接口、文件是否含外部引用、名称及单位。标签不匹配先读 labels.json；预检看不到 gasin 等边界面是正常现象。若出现 23.1 子任务第一次同步报错，程序会再执行一次，以任务最终状态与完整检查为准。
- 若质量未达标，先定位 fluent.log 中 Minimum Orthogonal Quality 的坐标（m），回查局部尖角、碎面、狭缝、边界层挤压，调整几何或加密参数后再试。不要通过降低 LIMIT 放行。
- 重新使用 m-1200 物理模型前需逐个核对区名和边界映射。新增、合并或删除面区后，旧迁移脚本的映射假设可能不再成立。原试算交接见 [交接文档](../grid_independence/handover.md)。

## 本机实测

新脚本直接导入 flow1116_verified.scdoc 并完整试划粗档，422053 个单元，最小正交质量 0.360005，最大长宽比 36.8573。另用原 verify_boi.py 核对三圆柱坐标，并与 m-1200 对比 33 个面区的名称和类型，均一致。此额外核对仅针对原版示例。中、细档已用历史成品和日志回测验收代码，本次未重新生成。压缩包只含脚本及说明，解压到已有 Fluent_Project 下的 mesh_tool 目录，依赖环境和几何仍使用原项目。
