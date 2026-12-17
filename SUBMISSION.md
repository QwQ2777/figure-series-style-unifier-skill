# 科研绘图·系列图的素材与风格统一 Skill 提交说明

**Skill 名称**：`figure-series-style-unifier`（G01：科研绘图｜系列图的素材与风格统一）

---

## 一、好任务（问题定义与科研痛点）

在论文撰写、课题汇报与方法总览中，科研人员通常需要维护一整套**多图系列**（如多阶段机制图、横排总流程与纵排子流程、补充实验新增图或替换旧图）。实际创作与迭代中存在四类高频痛点：

1. **素材与对象绘制不统一**：同一科学对象（如特定细胞、实验仪器、样品模块、算法图标）在图 1、图 2 与新增图 3 中被反复重画，导致对象画法、比例、明暗质感、线宽与数量各自漂移。
2. **系列风格割裂与生图漂移**：直接使用生图模型逐张独立生成时，图 2 或新增/替换图极易与图 1 及参考图在背景色、主色板、描边粗细和字体上产生明显风格割裂；而强行套用生硬方框模板又会破坏参考插图的原生科研视觉质感。
3. **重绘过程篡改科学内容与语言串味**：常出现节点/对象数量错误、专业术语/单位拼写被改写、横纵排方向被翻转，或因中文任务描述导致英文科研图被擅自翻译。
4. **缺乏可复用的系列规范与双模式自动核验**：口头建议无法在后续新增/替换图时机械复用，且传统只查 SVG 的脚本在纯栅格生图产物下会误报失败。

本 Skill 面向“科研系列图素材复用与风格统一”，构建**参考图与素材强锁定、图 1 链式锚定（Chain-of-Reference）、二轮审计定向修复、双轨自适应（生图模型 Track A + 可编辑矢量 SVG Track B）与双模式 10 项不变量验真**的标准化工作流。

---

## 二、好作品（Skill 架构与工程设计）

本提交包全部为纯 UTF-8 文本文件，包含完整方法规范、双轨可执行脚本、可复用 JSON 模板、技术参考与最小合成示例：

1. **预算感知 6 阶段双轨执行手册（`SKILL.md`）**：
   - 适配评测容器（`/input/case.json`、`environment/resources.yaml`、`/app/work`、`/app/output`）与 64 请求 / 900 秒预算，明确动态解析 `SKILL_DIR`、按 `environment/resources.yaml` 与 `output_contract` 自动路由 **Track A（生图模型链式锚定流程）** 与 **Track B（可编辑 SVG + PNG 引擎）**。
   - **Track A 核心创新（链式锚定 + 二轮定向修复）**：先用参考图与素材生成并视觉核验**锚点图 1**，确认对象数量、画法、配色、背景与标签零缺陷后，再将 `[参考图, 已确认的图 1, 映射素材图]` 一并传入图 2、图 3 及所有新增/替换图；一旦发现任何数量/标签/风格偏差，调用 `--failed-audit` / `--repair-notes` 生成定向修复补丁提示词仅重绘目标图。
2. **四大核心可执行脚本（`scripts/`）**：
   - `scripts/inspect_series_case.py`：只读快照 `/input/` 并计算 SHA-256，解析 `case.json`、`output_contract` 与 `environment/resources.yaml`，自动提取参考图/已有 PNG/SVG 的主色板、四角中位背景色、宽高比、字体与线宽，并自动推荐 Track A / Track B / Hybrid。
   - `scripts/prompt_lock_builder.py`（Track A 6 段式参考锁与修复编译器）：读取 `style_config.json`（含可定制 `visual_aesthetic`，避免强行覆盖插画参考风格）、`asset_mapping.json` 与 `series_blueprint.json`，输出 `STYLE_LOCK`、`ASSET_LOCK`（精确整数对象计数）、`LAYOUT_LOCK`、`TEXT_PRESERVATION_LOCK`（含防中英串味 `language_lock`）、`CHAIN_OF_REFERENCE_LOCK`（`--anchor-figure`）与 `NEGATIVE_CONSTRAINTS`，并支持 `--only-figure` 与 `--failed-audit`/`--repair-notes` 生成第 7 段 `ITERATIVE_REPAIR_PATCH_MODE`。
   - `scripts/svg_series_engine.py`（Track B 可编辑矢量 SVG + PNG 引擎）：支持 `compose`（`horizontal_ltr`/`vertical_ttb`/`grid`/`branching`）、`unify_svg`（旧图杂乱样式清洗统一）、`<defs><symbol>` + `<use>` 零漂移素材复用、`--only-figure` 增量新增/替换以及多后端自动 PNG 预览渲染。
   - `scripts/verify_series.py`（双模式独立 10 项不变量核验器 `--mode auto | svg | raster`）：
     - 在 **SVG+PNG 模式**下完整核验 `G1`–`G10`（XML `<symbol>`/`<use>`、字体/字号、色板白名单与线宽、逐字标签、节点/边数、方向单调性、PNG 完整性、跨图零漂移、可复用配置与 `result.json`、SHA-256）。
     - 在 **纯栅格模式（Track A 生图产物）** 下无需强制要求 `.svg`，直接基于 Pillow + NumPy 对磁盘真实 PNG/JPG 执行解码完整性、分辨率、非空白方差、四角背景色一致性、主量化色板匹配度、新增/替换图相对基线图的色彩与背景零漂移、素材映射清单、可复用配置、`result.json` 契约与全量 SHA-256 核验。
3. **模板、技术参考与合成示例（`templates/`、`references/`、`examples/synthetic_series_case/`）**：纯 UTF-8 文本，无任何二进制文件。

---

## 三、好效果（离线合成自测验证结果与已知限制）

> **诚实说明**：以下验证全部来自提交前在隔离临时目录中运行的**本地离线合成自测套件**（`scripts/run_self_test.py`，基于 `examples/synthetic_series_case/` 合成数据运行，不代表官方在线评测集成绩）。

运行 `python3 -B scripts/run_self_test.py` 全部 **8 组自测通过**：

1. **Test 1 — PASS（Track B 端到端 4 图 SVG+PNG 系列 + 增量新增图）**：完成 Phase 0 盘点、基线 3 图生成与 `--only-figure fig3_added` 复用同一配置增量新增双分支图，`verify_series.py --mode auto --require-result-json --strict` 自动识别 `svg` 模式并达成 **10/10 PASS**。
2. **Test 2 — PASS（旧版混乱 SVG 风格统一）**：`fig4_legacy_unified.svg` 彻底清除 `Comic Sans`、`Times New Roman` 及 `#FF00FF`/`#00CC00`/`#FFCCFF` 杂色，完整保留全部原始标签、节点数与横排方向。
3. **Test 3 — PASS（Track A 6 段式链式锚定提示词编译器）**：验证自定义插画风格 `visual_aesthetic` 未被生硬方框描述覆盖，全部 4 张图生成完整 6 段锁定提示词，且图 2/3/4 正确绑定 `fig1_horizontal.png` 作为 `anchor_figure`。
4. **Test 4 — PASS（缺失素材容错与中文双语标签）**：缺失素材不崩溃、显式记录 `missing_asset_file` 并绘制标记占位框；严格模式准确在 `G1` 拦截，开启 `--allow-placeholder-assets` 后其余全部通过。
5. **Test 5 — PASS（Track B 对抗性 SVG 篡改拦截）**：人工注入越界色、篡改标签、破坏节点标记与漂移新增图字体后，`verify_series.py --strict` 准确捕获 `G2`、`G3`、`G4`、`G5`、`G8`、`G10` 失败。
6. **Test 6 — PASS（Track A 二轮定向修复提示词编译）**：传入 `--only-figure fig3_added --failed-audit ... --repair-notes ...` 精准生成仅针对目标图的 `[ITERATIVE_REPAIR_PATCH_MODE]` 补丁提示词。
7. **Test 7 — PASS（Track A 纯栅格 PNG 系列核验）**：在完全不含 `.svg` 文件的纯 PNG 产物目录中运行 `verify_series.py --mode auto --require-result-json --strict`，自动切换至 `raster` 模式并完成 **10/10 PASS** 像素级与配置/SHA-256 核验。
8. **Test 8 — PASS（Track A 对抗性栅格风格漂移拦截）**：向新增图 `fig3_added.png` 替换为深色霓虹偏色 PNG 后，`verify_series.py --mode auto --strict` 精准捕获 **`G3`、`G7`、`G8`、`G10` 失败**。
9. **已知限制**：纯栅格生图产物的细粒度文字拼写与对象精确计数仍需结合多模态视觉核查完成（并在 `series_manifest.json -> visual_audit` 如实登记），离线自测未调用在线商业生图模型接口。
