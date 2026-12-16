# Figure Series Style Unifier Skill (`figure-series-style-unifier`)

A reusable Agentic Science Skill for **unifying visual style and reusing mapped object assets across a series of related scientific figures**—including harmonizing existing figures and generating newly added or replaced figures—while strictly preserving scientific content, layout orientation, and node counts.

## Key Capabilities

- **Single-Source Reusable Configuration (`style_config.json` + `asset_mapping.json`)**: Locks palette roles, background hex, typography, stroke widths, corner radii, arrow markers, and canonical object-to-asset icon mappings once and reuses them verbatim across every figure in the series.
- **Dual-Track Execution**:
  - **Track A (`scripts/svg_series_engine.py`)**: Generates publication-grade editable `.svg` figures (embedding SVG assets once inside `<defs><symbol>` and instantiating via `<use href="#..."/>`, or base64 `<image>` for PNG icons) across `horizontal_ltr`, `vertical_ttb`, `grid`, and `branching` layouts, normalizes messy legacy SVGs (`mode: "unify_svg"`), supports zero-drift incremental additions/replacements via `--only-figure`, and automatically renders `.png` previews (`cairosvg` / `resvg` / `rsvg-convert` / `inkscape` with a built-in faithful Matplotlib schematic vector-icon fallback).
  - **Track B (`scripts/prompt_lock_builder.py`)**: Compiles deterministic 5-block reference-locked prompts (`STYLE_LOCK`, `ASSET_LOCK`, `LAYOUT_LOCK`, `TEXT_PRESERVATION_LOCK`, `NEGATIVE_CONSTRAINTS`) when the runtime environment provides an image-generation model.
- **Independent 10-Invariant Auditor (`scripts/verify_series.py`)**: Programmatically checks `G1`–`G10` directly against on-disk `.svg`, `.png`, reusable configs, `series_manifest.json`, and `/app/output/result.json`.

## Directory Structure

```text
.
├── SKILL.md                               # Main Skill specification & 6-phase playbook
├── SUBMISSION.md                          # Submission overview (好任务 / 好作品 / 好效果)
├── README.md                              # Project documentation
├── GITHUB_URL.txt                         # Public GitHub repository URL
├── scripts/
│   ├── inspect_series_case.py             # Phase 0 forensic inspector & input snapshotter
│   ├── svg_series_engine.py               # Track A editable SVG composer/unifier + PNG previewer
│   ├── prompt_lock_builder.py             # Track B 5-block image-generation prompt compiler
│   ├── verify_series.py                   # Independent 10-invariant (G1-G10) series auditor
│   └── run_self_test.py                   # Offline synthetic 5-suite self-test runner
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

Requires Python 3.10+ (standard library for SVG generation/verification; `matplotlib` + `numpy` or `cairosvg` for PNG preview rendering).
