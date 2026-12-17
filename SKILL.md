---
name: figure-series-style-unifier
description: >-
  Use this skill to unify visual style and reuse provided object assets across
  a series of related scientific figures—including harmonizing existing figures
  and generating newly added or replaced figures—while strictly preserving
  original scientific content, layout orientation, object/node counts, and
  verbatim labels. Guides image-generation/editing models with 6-block
  reference-locked prompts, Chain-of-Reference Figure-1 anchoring, and targeted
  round-2 repair passes, and also provides an editable SVG+PNG vector engine
  when SVG deliverables are required, backed by reusable style_config.json and
  asset_mapping.json files and a dual-mode 10-invariant consistency auditor.
---

# Scientific Figure Series Asset-Reuse & Style-Unification Skill (G01)

Keep **every figure in a scientific series**—existing, newly added, or
replaced—visually unified in object drawing style, provided assets/icons,
palette, strokes, shading, and typography while **strictly preserving scientific
accuracy, layout orientation, object/node counts, and verbatim labels**.

> **Core design principle**: Never unify a figure series by loose one-shot
> prompts or hand-tweaking figures independently. First inspect all inputs,
> reference images, provided object assets, and `environment/resources.yaml`;
> lock one reusable **`style_config.json`** and **`asset_mapping.json`** plus a
> per-figure **`series_blueprint.json`**; execute via **Track A
> (Reference-Locked Image-Generation / Editing with Chain-of-Reference Figure-1
> Anchoring + Targeted Round-2 Repair)** when an image-generation model is
> configured for raster/illustrated figures OR **Track B (Deterministic Editable
> SVG + PNG Engine)** when editable `.svg` files are required; and verify
> cross-figure unity programmatically (`verify_series.py --mode auto --strict`)
> plus side-by-side visual inspection.

---

## 1. Scope & Non-Negotiable Guardrails

### In Scope
1. **Reusable asset-to-object mapping (`asset_mapping.json`)**: Bind every
   case-specified scientific object/stage to its exact provided asset file
   (PNG/JPG/SVG), SHA-256, visual description, exact occurrence count per
   figure, and recoloring rule so all figures—and future additions or
   replacements—reuse identical objects.
2. **Reusable series style lock (`style_config.json`)**: Extract and lock one
   unified specification for visual aesthetic (matching the reference figure's
   exact illustration/vector finish, shading, and line weight—never forcing flat
   schematic boxes when the reference is an illustrated scientific figure!),
   background hex, exact role palette hexes, stroke widths, arrow styles,
   typography (`font_family`, size hierarchy), and aspect ratio.
3. **Content, count, orientation & language preservation**:
   - Strictly preserve every original scientific label, unit, symbol, node/object
     count, arrow topology, and layout orientation (`horizontal_ltr`,
     `vertical_ttb`, `grid`, `branching`).
   - **Anti-prompt-language-leak rule**: Keep each figure's labels in the exact
     language mandated by the case/source figure—never switch English labels to
     Chinese just because `task.md` is written in Chinese!
4. **Adaptive Dual-Track Execution (driven by `environment/resources.yaml` & `case.json -> output_contract`)**:
   - **Track A (Image-Generation / Image-Editing Model — PRIMARY for raster / illustrated scientific figures when `environment/resources.yaml` exposes an image-generation or image-editing model)**:
     - Compiles 6-block reference-locked prompts (`scripts/prompt_lock_builder.py`:
       `STYLE_LOCK`, `ASSET_LOCK`, `LAYOUT_LOCK`, `TEXT_PRESERVATION_LOCK`,
       `CHAIN_OF_REFERENCE_LOCK`, `NEGATIVE_CONSTRAINTS`, plus
       `ITERATIVE_REPAIR_PATCH_MODE` via `--failed-audit` / `--repair-notes`).
     - Enforces the **Chain-of-Reference Protocol**: generate & visually verify
       **Anchor Figure 1** first (conditioned on the reference style image +
       mapped asset images), then pass **`[style_reference, confirmed_figure_1,
       mapped_asset_images]`** into Figure 2, Figure 3, and every newly added or
       replaced figure so object drawing style, shading, line weight, palette,
       and font stay 100% locked across the entire series!
     - Runs targeted Round-2 repair (`--failed-audit` / `--repair-notes`) if
       visual inspection or `verify_series.py` detects any count mismatch,
       misspelled label, wrong asset, or style/background drift.
   - **Track B (Editable Vector SVG + PNG Preview — PRIMARY whenever `case.json -> output_contract` requests `.svg` deliverables OR no image-gen model is configured)**:
     - Uses `scripts/svg_series_engine.py` to unify existing SVGs (`unify_svg`)
       and compose new/replaced SVGs (`compose`) with `<defs><symbol>` +
       `<use>` asset reuse, `--only-figure` incremental zero-drift additions,
       and multi-backend `.png` preview rendering.
5. **Dual-Mode 10-Invariant Cross-Figure Verification (`verify_series.py --mode auto`)**:
   - Automatically audits **both** pure raster PNG/JPG series (Track A: image
     integrity, resolution/aspect consistency, corner background RGB unity,
     cross-figure dominant palette overlap, incremental addition drift, reusable
     configs, SHA-256 provenance, and `result.json` contract) **and** editable
     SVG+PNG series (Track B: full XML `<symbol>`/`<use>`, fonts, palette hexes,
     stroke widths, verbatim labels, node/edge counts, orientation monotonicity,
     and PNG previews).

### Out of Scope
- Inventing unstated scientific hypotheses or altering scientific facts.
- Replacing explicit case style/reference aesthetics with unsolicited styles.

### Hard Integrity Rules
1. **Read actual inputs first**: Inspect `/input/case.json`, `task.md`,
   `environment/resources.yaml`, all existing figures, reference style images,
   and asset materials before authoring configs. Snapshot `/input/` read-only to
   `/app/work/raw_snapshot/`.
2. **Deliver actual generated files + reusable configs + `result.json`**:
   Produce real figure files matching exact `output_contract` paths/formats,
   reusable `style_config.json` & `asset_mapping.json` (plus any contract-named
   config file), `series_manifest.json`, and `/app/output/result.json` with
   `case_id` and every required `output_contract` field.
3. **Zero silent asset substitution or content mutation**: If a required asset
   file is missing or corrupted, record `missing_asset_file` honestly in
   `exceptions.json` and `uncertainty`.
4. **Incremental reuse proof**: Newly added or replaced figures MUST consume
   the exact confirmed `style_config.json`, `asset_mapping.json`, and (in Track
   A) confirmed anchor figure image with zero style drift (`G8`).

---

## 2. Runtime Paths & Bundled Toolkit

Always resolve `SKILL_DIR` explicitly in Bash before invoking scripts:

```bash
SKILL_DIR="/skills/weekly-skill"
if [ ! -f "${SKILL_DIR}/scripts/inspect_series_case.py" ]; then
  SKILL_DIR="$(dirname "$(dirname "$(find /skills /app -maxdepth 4 -name 'inspect_series_case.py' 2>/dev/null | head -n1)")")"
fi
echo "Resolved SKILL_DIR=${SKILL_DIR}"
```

| Script / Resource | Purpose |
|---|---|
| `scripts/inspect_series_case.py` | Phase 0: Snapshots `/input/` + SHA-256, parses `case.json`/`output_contract`/`environment/resources.yaml`, inventories figures & assets, extracts reference PNG/SVG palette hexes, background hex, dimensions & aspect ratio, and recommends Track A vs Track B. |
| `scripts/prompt_lock_builder.py` | **Track A compiler**: Builds 6-block reference-locked prompts (`STYLE_LOCK`, `ASSET_LOCK`, `LAYOUT_LOCK`, `TEXT_PRESERVATION_LOCK`, `CHAIN_OF_REFERENCE_LOCK`, `NEGATIVE_CONSTRAINTS`) with `--anchor-figure`, `--only-figure`, and targeted Round-2 `--failed-audit` / `--repair-notes` repair mode. |
| `scripts/svg_series_engine.py` | **Track B engine**: Unifies existing SVGs and composes new/replaced editable SVGs (`<defs><symbol>` + `<use>`, `--only-figure` incremental reuse) with multi-backend `.png` preview rendering. |
| `scripts/verify_series.py` | Phase 4 dual-mode auditor (`--mode auto`): Independently checks 10 hard invariants (`G1`–`G10`) on **both** raster-only PNG/JPG series (Track A) and editable SVG+PNG series (Track B), plus `/app/output/result.json`. |
| `templates/style_config_template.json` | Reusable series visual style token template (including `visual_aesthetic`). |
| `templates/asset_mapping_template.json` | Reusable object/stage-to-asset mapping template. |
| `templates/series_blueprint_template.json` | Multi-figure layout, exact count, & verbatim label blueprint template. |
| `templates/result_contract_template.json` | Reference `/app/output/result.json` contract template. |
| `references/series_unification_guide.md` | Detailed rules for Chain-of-Reference image generation, asset locking, SVG normalization, and cross-figure verification. |
| `examples/synthetic_series_case/` | Minimal **synthetic** 4-figure + 4-SVG-icon walkthrough (illustrative only; never treat as formal benchmark data). |

---

## 3. Budget-Aware 6-Phase Execution Playbook (64 Requests / 900s)

### Phase 0 — Case, Assets, Reference Images & Resource Discovery (Requests 1–5)
1. Read `/input/case.json`, `task.md`, and `environment/resources.yaml` (identify
   available image-generation/editing models, exact required output filenames &
   formats in `output_contract`, and whether `.svg` is requested).
2. Run the forensic case inspector:
   ```bash
   python3 "${SKILL_DIR}/scripts/inspect_series_case.py" \
     --input-dir /input \
     --work-dir /app/work \
     --case-json /input/case.json
   ```
3. Visually inspect ALL provided reference style images, existing figures, and
   object asset images (when multimodal vision is available) so you capture:
   - Exact visual aesthetic (illustrated vs flat vector, shading, outline weight,
     background tone, label typography),
   - Exact objects/icons provided and how each maps to scientific concepts,
   - Exact object/node counts, layout orientation, and verbatim labels of every
     existing figure and every figure to add/replace.

### Phase 1 — Lock Reusable `style_config.json`, `asset_mapping.json` & `series_blueprint.json` (Requests 6–14)
1. Write `/app/output/style_config.json` capturing:
   - `visual_aesthetic` (exact style description matching the provided reference
     figure—never overriding an illustrated reference with generic flat boxes!),
   - `canvas.background_hex` and target dimensions/aspect ratio extracted from
     the reference figure,
   - Exact `palette` hex roles, `typography`, and `geometry` stroke/arrow rules.
2. Write `/app/output/asset_mapping.json` mapping every case-specified object or
   stage to its exact source asset file path, SHA-256, `object_name`, visual
   rendering notes, exact `recolor_mode`, and default role.
3. Write `/app/work/series_blueprint.json` specifying every figure in the series
   (`existing_unify`, `new_addition`, `replacement`) with exact `figure_id`,
   exact target `output_file` (matching `case.json -> output_contract`),
   `layout_orientation`, `expected_node_count`, `expected_edge_count`,
   `language_lock`, `required_labels`, exact `nodes` (with `asset_id` & exact
   counts), and `edges`.

### Phase 2 — Execute Series Generation / Unification (Requests 15–38)
Select Track A, Track B, or Both based on Phase 0:

- **Track A (Image-Generation / Image-Editing Model — PRIMARY for raster / illustrated figures)**:
  1. **Step A1 — Compile & Generate Anchor Figure 1 first**:
     ```bash
     python3 "${SKILL_DIR}/scripts/prompt_lock_builder.py" \
       --blueprint /app/work/series_blueprint.json \
       --style /app/output/style_config.json \
       --assets /app/output/asset_mapping.json \
       --reference-figure /input/<reference_image> \
       --only-figure <fig1_id> \
       --out /app/work/prompt_fig1.json
     ```
     Invoke the container's image-generation/editing model (per
     `environment/resources.yaml`) passing:
     - `compiled_prompt` from `prompt_fig1.json`,
     - the provided style reference image,
     - the exact provided object asset image(s) listed in `asset_references`,
     - and the original Figure 1 image (when unifying an existing figure).
     Save to the exact target path in `/app/output/`.
  2. **Step A2 — Visually Inspect & Lock Anchor Figure 1**:
     Verify Figure 1 before generating Figure 2:
     - Every specified object uses the provided asset style with the **exact**
       required count?
     - Style, background color, palette, line weight, and font match the
       reference?
     - Every verbatim scientific label, unit, symbol, orientation, and scientific
       relationship is intact?
     If ANY defect appears, re-run `prompt_lock_builder.py --only-figure <fig1_id> --repair-notes "<exact defects>"` and regenerate Figure 1 until verified!
  3. **Step A3 — Chain-of-Reference Generation for Figure 2..N & Newly Added / Replaced Figures**:
     ```bash
     python3 "${SKILL_DIR}/scripts/prompt_lock_builder.py" \
       --blueprint /app/work/series_blueprint.json \
       --style /app/output/style_config.json \
       --assets /app/output/asset_mapping.json \
       --reference-figure /input/<reference_image> \
       --anchor-figure /app/output/<confirmed_fig1.png> \
       --out /app/work/image_gen_prompts.json
     ```
     For each remaining figure (and every newly added or replaced figure), invoke
     the image-generation model passing **`[style_reference, confirmed_fig1.png,
     mapped_asset_images]`** (plus the original figure if unifying an existing
     one) with its compiled prompt. Visually inspect EVERY figure immediately; if
     any figure drifts in style, asset count, or label spelling, compile a
     targeted Round-2 repair prompt (`--only-figure <fid> --failed-audit ...` or
     `--repair-notes ...`) and regenerate ONLY that figure!
  4. Write `/app/output/series_manifest.json` recording `mode: "raster"`,
     `style_config_sha256`, `asset_mapping_sha256`, and for every figure:
     `figure_id`, `series_role`, `png_path` (exact path), `png_sha256`,
     `anchor_figure`, `asset_counts`, and honest `visual_audit` results.

- **Track B (Editable Vector SVG + PNG Preview — when `.svg` is required or no image-gen model is available)**:
  ```bash
  python3 "${SKILL_DIR}/scripts/svg_series_engine.py" \
    --blueprint /app/work/series_blueprint.json \
    --style /app/output/style_config.json \
    --assets /app/output/asset_mapping.json \
    --asset-base-dir /input \
    --out-dir /app/output \
    --work-dir /app/work
  ```
  *(To add or replace a single figure later with guaranteed zero drift, pass
  `--only-figure <figure_id>` consuming the exact saved `style_config.json` and
  `asset_mapping.json`.)*

### Phase 3 — Early Deliverable Checkpoint (`/app/output/result.json`) (Requests 39–44)
Immediately write `/app/output/result.json` containing `case_id`, **every** key
required by `case.json -> output_contract`, exact paths to all unified/added/
replaced figures, reusable `style_config.json` and `asset_mapping.json`,
`series_manifest.json`, honest `status`, `sources` (with SHA-256), `uncertainty`,
and `change_records`.

### Phase 4 — Independent 10-Invariant Audit & Cross-Figure Visual Review (Requests 45–56)
1. Run the dual-mode cross-figure consistency auditor:
   ```bash
   python3 "${SKILL_DIR}/scripts/verify_series.py" \
     --mode auto \
     --output-dir /app/output \
     --work-dir /app/work \
     --blueprint /app/work/series_blueprint.json \
     --case-json /input/case.json \
     --require-result-json \
     --strict
   ```
2. Perform a final side-by-side visual check of **all** figures in `/app/output/`
   (existing unified + newly added/replaced) verifying:
   - Consistent object drawing style & exact provided asset usage/counts,
   - Consistent palette, canvas background, line weight, and typography across
     every figure,
   - Zero missing/misspelled labels, zero altered scientific facts, and exact
     layout orientation.
3. If any invariant (`G1`–`G10`) or visual check fails, run a targeted repair
   (`prompt_lock_builder.py --failed-audit /app/output/verification_report.json --only-figure <fid>`
   or `svg_series_engine.py --only-figure <fid>`) and re-verify until `10/10 PASS`.

### Phase 5 — Final Provenance & Handoff (Requests 57–60)
Confirm `/input/` is unmodified, no stray draft images remain in `/app/output/`,
and all required deliverables (`<figures>`, `style_config.json`,
`asset_mapping.json`, `series_manifest.json`, `verification_report.json`,
`result.json`) are present and verified.

---

## 4. Edge-Case & Failure-Handling Matrix

| Edge Case / Failure Mode | Required Detection & Handling |
|---|---|
| **Illustrated reference figure vs flat schematic** | Extract exact `visual_aesthetic`, background hex, and dominant palette from the reference PNG in Phase 0; NEVER force generic flat boxes when the case provides an illustrated style reference + image-gen model. |
| **Style drift between Figure 1 and Figure 2/3 or newly added figure** | Use **Chain-of-Reference conditioning**: verify Figure 1 first, then pass `[style_reference, confirmed_fig1.png, asset_images]` into every subsequent/added figure via `--anchor-figure`, and verify cross-figure palette/background consistency (`G3`/`G8`). |
| **Image-gen model miscounts an object or misspells a label** | Detect during visual inspection right after generating that figure; compile a targeted Round-2 repair prompt (`prompt_lock_builder.py --only-figure <fid> --repair-notes "..."` or `--failed-audit`) listing the exact defect while freezing all verified elements. |
| **Chinese prompt asking to unify English scientific figures** | Lock `language_lock: "en"` in `series_blueprint.json` so `[TEXT_PRESERVATION_LOCK]` forbids unsolicited translation. |
| **Missing or corrupted asset file** | Do not crash or silently substitute an unapproved icon. Log `missing_asset_file` in `exceptions.json` and `uncertainty`. |
| **Existing messy SVG with rogue inline styles (Track B)** | `svg_series_engine.py` (`mode: "unify_svg"`) maps all rogue fills, strokes, and fonts to `style_config.json` while preserving verbatim `<text>`, node count, and orientation. |

---

## 5. Additional Resources in This Skill

- Style-unification, Chain-of-Reference & prompt-locking guide: [references/series_unification_guide.md](./references/series_unification_guide.md)
- Style config template: [templates/style_config_template.json](./templates/style_config_template.json)
- Asset mapping template: [templates/asset_mapping_template.json](./templates/asset_mapping_template.json)
- Series blueprint template: [templates/series_blueprint_template.json](./templates/series_blueprint_template.json)
- Output contract template: [templates/result_contract_template.json](./templates/result_contract_template.json)
- Minimal synthetic 4-figure walkthrough (example only): [examples/synthetic_series_case/example_command.md](./examples/synthetic_series_case/example_command.md)
