# 科研绘图·系列图的素材与风格统一 Skill 提交说明

**Skill 名称**：`figure-series-style-unifier`（G01：科研绘图｜系列图的素材与风格统一）

---

## 一、好任务（问题定义与科研痛点）

在论文撰写、课题汇报与方法总览中，科研人员通常需要维护一整套**多图系列**（如总流程横图、子模块纵图、补充实验分支图或替换旧图）。实际创作与迭代中存在四类高频痛点：

1. **素材与对象绘制不统一**：同一科学对象（如样品瓶、反应腔、光谱检测器、算法模块）在图 1、图 2 与新增图 3 中被反复重画，导致图标形态、线宽和配色各自漂移。
2. **系列风格割裂**：已有旧图与新图混用不同字体（如 Comic Sans / Times / Arial）、刺眼色块和不一致圆角/箭头，破坏整套配图的出版级一致性。
3. **重绘过程篡改科学内容**：仅依赖自然语言提示词逐图重绘时，常出现节点被合并或删减、专业术语/单位拼写被改写、以及横排流程被错误旋转成纵排等问题。
4. **缺乏可复用的系列规范与自动核验**：口头风格建议无法在后续“新增/替换单张图”时机械复用，且缺少对全系列 SVG/PNG 产物一致性的程序化验收机制。

本 Skill 将“科研系列图素材复用与风格统一”抽象为**配置驱动、内容锁定、双轨适配、独立验真**的标准化工作流，使已有图统一、新增/替换图零漂移以及科学信息零篡改能够稳定落地。

---

## 二、好作品（Skill 架构与工程设计）

本提交包采用纯 UTF-8 文本结构，包含完整方法规范、双轨可执行脚本、可复用 JSON 模板、技术参考与最小合成示例：

1. **预算感知 6 阶段执行手册（`SKILL.md`）**：
   - 适配评测容器（`/input/case.json`、`environment/resources.yaml`、`/app/work`、`/app/output`）及 64 次请求 / 900 秒预算，明确 Phase 0 勘察快照 → Phase 1 锁定 `style_config.json` / `asset_mapping.json` / `series_blueprint.json` → Phase 2 双轨生成与增量更新 → Phase 3 交付物与 `result.json` 检查点 → Phase 4 独立 10 项不变量核验与视觉复查 → Phase 5 溯源收口。
2. **四大核心可执行脚本（`scripts/`）**：
   - `scripts/inspect_series_case.py`：只读快照 `/input/` 并计算 SHA-256，解析 `case.json`、`output_contract` 与 `environment/resources.yaml`，自动盘点已有图、素材图标并提取基线色板、字体、线宽及可用光栅化器/生图能力。
   - `scripts/svg_series_engine.py`（Track A：可编辑矢量 SVG + PNG 预览引擎）：
     - **组合渲染模式（`compose`）**：支持 `horizontal_ltr`、`vertical_ttb`、`grid`、`branching` 四类布局与分组框，自动文本换行及中文字体兼容；将提供的 SVG 素材统一嵌入 `<defs><symbol id="...">` 并通过 `<use href="#..."/>` 按角色配色复用（PNG 素材以 base64 `<image>` 嵌入），彻底消除同对象重复绘制漂移。
     - **增量新增/替换模式（`--only-figure <figure_id>`）**：直接读取已确认的 `style_config.json` 与 `asset_mapping.json` 单独生成/替换指定子图，同时保留 `series_manifest.json` 中其他系列图记录。
     - **旧图风格统一模式（`unify_svg`）**：解析已有混乱 SVG，将内联色块、字体、字号、线宽与圆角全部映射到 `style_config.json`，同时原样保留原始文本、节点数量与布局方向。
     - **多后端 PNG 预览渲染**：按优先级自动探测 `cairosvg`、`resvg`、`rsvg-convert`、`inkscape`，在无系统矢量渲染库时自动回退至内置高精度 Matplotlib 矢量图标光栅化器，确保任何容器环境都能稳定产出可视觉检查的高分辨率 PNG 预览。
   - `scripts/prompt_lock_builder.py`（Track B：图像生成模型参考锁编译器）：当容器 `environment/resources.yaml` 提供图像生成模型时，基于同一套 `style_config.json`、`asset_mapping.json` 和 `series_blueprint.json` 编译五段式锁定提示词（`STYLE_LOCK`、`ASSET_LOCK`、`LAYOUT_LOCK`、`TEXT_PRESERVATION_LOCK`、`NEGATIVE_CONSTRAINTS`）。
   - `scripts/verify_series.py`（独立 10 项不变量核验器 `G1`–`G10`）：直接读取磁盘上的 `.svg`、`.png`、配置文件、清单与 `result.json`，独立核验：
     - `G1` 素材映射与精确数量复用（`<defs><symbol>` + `<use>`/`<image>`）
     - `G2` 跨图字体族与语义字号层级统一
     - `G3` 跨图色板白名单与线宽统一（拦截越界杂色）
     - `G4` 必保科研术语与标签逐字无损
     - `G5` 节点数与连线数严格一致
     - `G6` 布局方向单调性保持（横排 LTR / 纵排 TTB / 网格 / 分支 DAG）
     - `G7` SVG XML 合法性与 PNG 文件头、分辨率、非空白 RGB 方差及背景色一致性
     - `G8` 新增/替换图相对基线系列图的零风格漂移与 `<symbol>` XML 哈希一致性
     - `G9` 可复用 `style_config.json` / `asset_mapping.json` 及 `result.json` 对 `output_contract` 字段的完整性
     - `G10` `series_manifest.json` 全量 SHA-256 溯源一致性
3. **可复用模板、参考规范与合成示例（`templates/`、`references/`、`examples/synthetic_series_case/`）**：提供完整 JSON 模板、详细技术规范以及包含 4 个 SVG 图标与 1 个旧版杂乱 SVG 的最小**合成示例**（纯文本，无二进制产物）。

---

## 三、好效果（离线合成自测验证结果）

> **诚实说明**：以下结果全部来自提交前的**本地离线合成自测套件**（`scripts/run_self_test.py`，基于 `examples/synthetic_series_case/` 合成数据运行，输出在隔离临时目录中完成，不代表任何官方在线评测集成绩）。

运行 `python3 -B scripts/run_self_test.py` 全部 5 组测试通过：

1. **端到端 4 图系列构建 + 增量新增图验证（Test 1 — PASS）**：
   - 先运行 `inspect_series_case.py` 完成输入盘点，再由 `svg_series_engine.py` 生成基线系列图（横排 `fig1_horizontal`、纵排 `fig2_vertical`、旧图统一 `fig4_legacy_unified`），随后使用已落盘的 `style_config.json` 与 `asset_mapping.json` 通过 `--only-figure fig3_added` 增量新增双分支带分组框图 `fig3_added`，生成符合 `output_contract` 的 `result.json`，最终 `verify_series.py --require-result-json --strict` 达成 **10/10 项不变量全部 PASS**。
2. **混乱旧图 SVG 风格统一验证（Test 2 — PASS）**：
   - 验证 `fig4_legacy_unified.svg` 彻底清除了旧图中的 `Comic Sans MS`、`Times New Roman` 与 `#FF00FF`/`#00CC00`/`#FFCCFF` 杂色，同时 100% 保留 `"Raw Lysate"`、`"Column Elution"`、`"UV-Vis Quant"` 全部标签、3 节点结构及横排方向。
3. **Track B 图像生成锁定提示词验证（Test 3 — PASS）**：
   - 验证 `prompt_lock_builder.py` 为全部 4 张图稳定编译出完整的 5 段式锁定提示词及素材 SHA-256 引用。
4. **异常容错与中文双语标签验证（Test 4 — PASS）**：
   - 构造缺失素材文件（`assets/nonexistent_icon.svg`）与中文科研标签场景：引擎不崩溃、在 `exceptions.json` 中显式记录 `missing_asset_file` 并绘制带 `data-placeholder="true"` 标记的占位框，正常渲染中文字体与非空白 PNG 预览；同时 `verify_series.py` 默认严格模式在 `G1` 准确拦下缺失素材，开启 `--allow-placeholder-assets` 后其余不变量全部通过。
5. **对抗性篡改检出验证（Test 5 — PASS）**：
   - 人工向产物注入越界色 `#FF00AA`、篡改科研标签、删除节点标记、漂移新增图字体为 `Comic Sans MS` 后，`verify_series.py --strict` 精准拦截并报告 **`G2`、`G3`、`G4`、`G5`、`G8`、`G10` 失败**，验证了审计器的独立检错能力。
6. **人工视觉复核（离线合成渲染 PNG）**：
   - 对临时目录中生成的 4 张合成系列 PNG 预览图逐一进行视觉检查：4 张图在圆角卡片、色盲友好 Okabe-Ito 语义色板、嵌入矢量图标、箭头样式与排版层级上呈现高度一致的出版级风格，文字居中清晰、无遮挡、无裁切。
