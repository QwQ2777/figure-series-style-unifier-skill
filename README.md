# Figure Series Style Unifier Skill (`figure-series-style-unifier`)

A reusable Agentic Science Skill (G01) for **unifying visual style and reusing mapped object assets across a series of related scientific figures**—including harmonizing existing figures and generating newly added or replaced figures—while strictly preserving scientific content, layout orientation, object/node counts, and verbatim labels.

## Key Capabilities

- **Single-Source Reusable Configuration (`style_config.json` + `asset_mapping.json`)**: Locks `visual_aesthetic` (matching the reference figure's exact illustration/vector finish), background hex, role palette, typography, stroke rules, and canonical object-to-asset mappings once and reuses them verbatim across every figure in the series.
- **Adaptive Dual-Track Execution**:
  - **Track A (`scripts/prompt_lock_builder.py` — PRIMARY for image-generation / illustrated raster figures)**: Compiles 6-block reference-locked prompts (`STYLE_LOCK`, `ASSET_LOCK`, `LAYOUT_LOCK`, `TEXT_PRESERVATION_LOCK`, `CHAIN_OF_REFERENCE_LOCK`, `NEGATIVE_CONSTRAINTS`) with **Chain-of-Reference Figure-1 Anchoring** (`--anchor-figure`), single-figure compilation (`--only-figure`), and targeted Round-2 surgical repair (`--failed-audit` / `--repair-notes` -> `[ITERATIVE_REPAIR_PATCH_MODE]`).
  - **Track B (`scripts/svg_series_engine.py` — PRIMARY when editable `.svg` files are required)**: Generates publication-grade editable `.svg` figures (embedding SVG assets once inside `<defs><symbol>` and instantiating via `<use href="#..."/>`, or base64 `<image>` for PNG icons) across `horizontal_ltr`, `vertical_ttb`, `grid`, and `branching` layouts, normalizes messy legacy SVGs (`mode: "unify_svg"`), supports zero-drift incremental additions/replacements via `--only-figure`, and automatically renders `.png` previews.
- **Dual-Mode Independent 10-Invariant Auditor (`scripts/verify_series.py --mode auto`)**: Automatically audits **both** pure raster PNG/JPG series (Track A: image decode, resolution, corner background unity, quantized dominant palette match, incremental addition drift, configs, SHA-256, `result.json`) **and** editable SVG+PNG series (Track B: full XML `<symbol>`/`<use>`, fonts, hex palette, strokes, verbatim labels, node/edge counts, orientation monotonicity, PNG previews).

## Directory Structure

```text
.
├── SKILL.md                               # Main Skill specification & 6-phase dual-track playbook
├── SUBMISSION.md                          # Submission overview (好任务 / 好作品 / 好效果)
├── README.md                              # Project documentation
├── GITHUB_URL.txt                         # Public GitHub repository URL
├── scripts/
│   ├── inspect_series_case.py             # Phase 0 forensic inspector & Track A/B router
│   ├── prompt_lock_builder.py             # Track A 6-block Chain-of-Reference & repair prompt compiler
│   ├── svg_series_engine.py               # Track B editable SVG composer/unifier + PNG previewer
│   ├── verify_series.py                   # Dual-mode 10-invariant (G1-G10) series auditor
│   └── run_self_test.py                   # Offline synthetic 8-case self-test runner
├── templates/
│   ├── style_config_template.json         # Reusable visual style token template
│   ├── asset_mapping_template.json        # Reusable object-to-asset mapping template
│   ├── series_blueprint_template.json     # Multi-figure layout & content-lock template
│   └── result_contract_template.json      # /app/output/result.json contract template
├── references/
│   └── series_unification_guide.md        # Technical specification for style & asset locking
└── examples/
    └── synthetic_series_case/             # Minimal synthetic 4-figure + 4-icon walkthrough
```

## Quick Offline Self-Test

```bash
python3 -B scripts/run_self_test.py
```

Requires Python 3.10+ (`pillow`, `numpy`, and `matplotlib` for raster palette verification and PNG preview rendering).
