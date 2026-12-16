---
name: figure-series-style-unifier
description: >-
  Use this skill to unify visual style and reuse assets across a series of
  related scientific figures—including harmonizing existing figures and
  generating newly added or replaced figures while strictly preserving
  original scientific content, layout orientation, node counts, object-to-asset
  mappings, palette, icons, and typography. Supports both editable vector SVG
  composition/unification (with PNG preview rendering) and reference-locked
  image-generation model workflows, backed by reusable style_config.json and
  asset_mapping.json files and a 10-invariant cross-figure consistency auditor.
---

# Scientific Figure Series Asset-Reuse & Style-Unification Skill (G01)

Keep **every figure in a scientific series**—existing, newly added, or
replaced—visually unified in object drawing style, icons, palette, strokes,
and typography while **strictly preserving scientific accuracy, layout
orientation, and node counts**.

> **Core design principle**: Never unify figures by hand-editing one file at a
> time or writing vague prose recommendations. First extract and lock a single
> reusable `style_config.json` and `asset_mapping.json` from the case inputs,
> enforce a per-figure `content_lock` (exact labels, node count, layout
> orientation, and required assets), generate real editable `.svg` + `.png`
> preview deliverables (or reference-locked image-gen outputs when an image
> generator is required), and verify cross-figure unity programmatically with
> `scripts/verify_series.py --strict`.

---

## 1. Scope & Non-Negotiable Guardrails

### In Scope
1. **Asset inventory & canonical mapping (`asset_mapping.json`)**: Map every
   specified scientific object/stage to its exact provided icon/asset file
   (SVG/PNG), required count, anchor, and recoloring rule so all figures—and
   future additions/replacements—reuse the identical asset definitions.
2. **Series style token lock (`style_config.json`)**: Extract or define one
   unified specification for background, categorical/semantic fills, stroke
   colors and widths, corner radii, arrow markers, typography (`font_family`,
   role font sizes), and spacing across the entire series.
3. **Content, orientation & node-count preservation**: Strictly preserve every
   original scientific label, edge relationship, node count, and layout
   orientation (`horizontal_ltr`, `vertical_ttb`, `grid`, `branching`)—never
   invent, delete, rename, or rearrange scientific nodes unless the case
   explicitly asks to add or replace a specific figure.
4. **Dual-track execution (adaptive to `environment/resources.yaml`)**:
   - **Track A (Editable Vector SVG + PNG Preview)**: Primary path when
     editable SVGs, exact text labels, exact node counts, and reusable `<defs>`
     symbols are required—unifies existing SVGs and composes new/replaced SVGs
     from `series_blueprint.json` + renders real `.png` previews.
   - **Track B (Image-Generation Model Prompt & Reference Lock)**: When
     `environment/resources.yaml` provides an image-generation model/API and
     the case requests raster generation, compiles deterministic, locked
     per-figure prompts (`scripts/prompt_lock_builder.py`) binding the exact
     `style_config.json`, `asset_mapping.json`, reference images, orientation,
     node count, and negative preservation constraints.
5. **Independent 10-invariant cross-figure verification**: Audit asset usage,
   font unity, palette/stroke unity, verbatim text preservation, node/edge
   counts, orientation monotonicity, SVG/PNG binary integrity, incremental
   addition drift, reusable configs, and `/app/output/result.json` contract.

### Out of Scope
- Inventing new scientific hypotheses or fabricating unstated experimental
  content.
- Overriding explicit case style rules with unsolicited "journal makeover"
  aesthetics.

### Hard Integrity Rules
1. **Read actual inputs first**: Inspect `/input/case.json`, `task.md`,
   `environment/resources.yaml`, all existing figures, reference style files,
   and asset directories before authoring configs. Snapshot `/input/` read-only
   to `/app/work/raw_snapshot/`.
2. **Deliver actual files, never suggestions only**: Produce real generated
   figure files (editable `.svg` + rendered `.png` previews as required),
   reusable `style_config.json` & `asset_mapping.json`, and `/app/output/result.json`
   with `case_id` and every `output_contract` key.
3. **Zero silent asset substitution or content mutation**: If a required asset
   file is missing or corrupted, log `missing_asset_file` in `exceptions.json`
   and `uncertainty` instead of fabricating an unapproved icon silently.
4. **Incremental reuse proof**: When adding or replacing a figure in the
   series, consume the **exact same** confirmed `style_config.json` and
   `asset_mapping.json` with zero style drift (`verify_series.py` Invariant G8).

---

## 2. Runtime Paths & Bundled Toolkit

Locate `SKILL_DIR` at runtime (typically `/skills/weekly-skill`):

| Script / Resource | Purpose |
|---|---|
| `scripts/inspect_series_case.py` | Phase 0: Snapshots `/input/` + SHA-256, parses `case.json`/`output_contract`/`environment/resources.yaml`, inventories figures & asset icons, and extracts baseline hex palette, fonts, strokes, and dimensions from reference SVG/PNG files. |
| `scripts/svg_series_engine.py` | Track A renderer: Unifies existing SVGs AND composes new/replaced editable SVGs from `series_blueprint.json` + `style_config.json` + `asset_mapping.json` with embedded `<defs><symbol>` reuse and automatic `.png` preview rendering. |
| `scripts/prompt_lock_builder.py` | Track B compiler: Compiles `style_config.json` + `asset_mapping.json` + `series_blueprint.json` into reference-locked structured prompts for image-generation models. |
| `scripts/verify_series.py` | Phase 4 auditor: Independently verifies 10 hard invariants (`G1`–`G10`) across all figures in the series, including newly added/replaced figures and `/app/output/result.json`. |
| `templates/style_config_template.json` | Reusable series visual style token template. |
| `templates/asset_mapping_template.json` | Reusable object/stage-to-asset mapping template. |
| `templates/series_blueprint_template.json` | Reusable multi-figure layout & content-lock blueprint. |
| `templates/result_contract_template.json` | Reference `/app/output/result.json` contract template. |
| `references/series_unification_guide.md` | Detailed rules for SVG normalization, asset reuse, orientation preservation, and image-gen prompt locking. |
| `examples/synthetic_series_case/` | Minimal **synthetic** 3-figure + 4-SVG-icon walkthrough (illustrative only; never treat as formal benchmark data). |

---

## 3. Budget-Aware 6-Phase Execution Playbook (64 Requests / 900s)

### Phase 0 — Case, Asset, Reference & Tool Discovery (Requests 1–4)
1. Read `/input/case.json`, `task.md`, and `environment/resources.yaml` (check
   whether image-generation models/APIs and SVG-to-PNG tools are provided).
2. Run the series forensic inspector:
   ```bash
   python3 "${SKILL_DIR}/scripts/inspect_series_case.py" \
     --input-dir /input \
     --work-dir /app/work \
     --case-json /input/case.json
   ```
3. Review `/app/work/inspection_report.json`: list every figure to unify,
   add, or replace; every provided asset icon; extracted reference style tokens;
   and exact `output_contract` fields required in `/app/output/result.json`.

### Phase 1 — Lock Style Tokens, Asset Mapping & Content Locks (Requests 5–14)
1. Author `/app/output/style_config.json` (canonical reusable palette, fonts,
   stroke widths, corner radii, arrow markers, spacing, canvas aspect/DPI)
   strictly honoring the case's reference figure or style instructions.
2. Author `/app/output/asset_mapping.json` mapping every case-specified object
   or stage to its exact source asset file (SVG/PNG), SHA-256, canonical label,
   icon size, and recolor policy.
3. Author `/app/work/series_blueprint.json` capturing every figure in the series
   (`existing_unify`, `new_addition`, `replacement`) with explicit
   `layout_orientation`, `expected_node_count`, `required_labels`, exact
   `nodes` (binding `asset_id`), and `edges`.

### Phase 2 — Execute Generation / Unification (Requests 15–32)
- **Track A (Editable SVG + PNG Previews)**:
  ```bash
  python3 "${SKILL_DIR}/scripts/svg_series_engine.py" \
    --blueprint /app/work/series_blueprint.json \
    --style /app/output/style_config.json \
    --assets /app/output/asset_mapping.json \
    --out-dir /app/output \
    --work-dir /app/work
  ```
  *(To add or replace a single figure later while guaranteeing zero drift,
  update `series_blueprint.json` and pass `--only-figure <figure_id>` reusing
  the exact same `style_config.json` and `asset_mapping.json`.)*
- **Track B (Image-Generation Model Workflow, when required by case)**:
  1. Generate locked per-figure prompts:
     ```bash
     python3 "${SKILL_DIR}/scripts/prompt_lock_builder.py" \
       --blueprint /app/work/series_blueprint.json \
       --style /app/output/style_config.json \
       --assets /app/output/asset_mapping.json \
       --out /app/work/image_gen_prompts.json
     ```
  2. Invoke the container's image-generation tool (per `environment/resources.yaml`)
     passing the locked prompt + reference style image + provided asset images,
     and save outputs + `series_manifest.json` in `/app/output/`. If editable
     SVG is also required by `output_contract`, always generate Track A SVGs
     alongside PNGs!

### Phase 3 — Early Deliverable Checkpoint (Requests 33–38)
Immediately write `/app/output/result.json` containing `case_id`, **every**
`output_contract` key, paths to all unified/added figures (`.svg` and `.png`),
paths to reusable `style_config.json` and `asset_mapping.json`, honest
`status`, `sources`, `uncertainty`, and `change_records`.

### Phase 4 — Independent 10-Invariant Audit & Visual Inspection (Requests 39–52)
1. Run the independent cross-figure consistency auditor:
   ```bash
   python3 "${SKILL_DIR}/scripts/verify_series.py" \
     --output-dir /app/output \
     --work-dir /app/work \
     --blueprint /app/work/series_blueprint.json \
     --case-json /input/case.json \
     --require-result-json \
     --strict
   ```
2. Visually inspect the rendered `.png` previews (when multimodal vision is
   available) to verify clean alignment, zero text collisions, accurate asset
   icons, and unmistakable cross-figure unity across all figures in the series.
3. Remediate any failed invariant (`G1`–`G10`) and re-run until `10/10 PASS`.

### Phase 5 — Final Provenance & Handoff (Requests 53–58)
Confirm `/input/` is unmodified, all required SVG/PNG figures + reusable
`style_config.json` + `asset_mapping.json` + `series_manifest.json` +
`verification_report.json` + `result.json` exist cleanly under `/app/output/`.

---

## 4. Edge-Case & Failure-Handling Matrix

| Edge Case / Failure Mode | Required Detection & Handling |
|---|---|
| **Missing or corrupted asset icon file** | Do not crash or silently substitute an unrelated icon. Log `missing_asset_file` in `exceptions.json`, render an explicit labelled placeholder frame with the exact `asset_id`, and flag in `uncertainty`. |
| **Existing messy SVG with rogue inline styles** | Strip/map inline `style="..."` hex fills, strokes, and font families to `style_config.json` tokens while preserving original `<text>` strings, node positions, and layout orientation. |
| **Long scientific labels or CJK text** | Auto-wrap text cleanly inside node bounds, expand node box height proportionally without colliding with icons, and bind an installed CJK font when Chinese text is present. |
| **No external SVG rasterizer (`cairosvg`/`rsvg-convert`/`inkscape`)** | `svg_series_engine.py` automatically falls back to a built-in `matplotlib` faithful schematic PNG renderer so `.png` previews are always produced cleanly (and records `png_renderer` in `series_manifest.json`). |
| **Newly added or replaced figure** | Consume the existing confirmed `style_config.json` and `asset_mapping.json` verbatim; `verify_series.py` Invariant `G8` mathematically checks zero drift against baseline figures. |
| **Image-gen model alters text or drops a node** | Detect discrepancy via visual inspection / node-count check; regenerate with tightened negative constraints or composite crisp SVG text/icon overlays onto the verified layout. |

---

## 5. Additional Resources in This Skill

- Style-unification & prompt-locking guide: [references/series_unification_guide.md](./references/series_unification_guide.md)
- Style config template: [templates/style_config_template.json](./templates/style_config_template.json)
- Asset mapping template: [templates/asset_mapping_template.json](./templates/asset_mapping_template.json)
- Series blueprint template: [templates/series_blueprint_template.json](./templates/series_blueprint_template.json)
- Output contract template: [templates/result_contract_template.json](./templates/result_contract_template.json)
- Minimal synthetic 3-figure walkthrough (example only): [examples/synthetic_series_case/example_command.md](./examples/synthetic_series_case/example_command.md)
