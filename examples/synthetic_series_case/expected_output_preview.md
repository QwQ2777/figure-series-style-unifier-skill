# Expected Output Preview (Synthetic Walkthrough)

Running the commands in `example_command.md` produces the following deliverables inside the output directory:

| Output File | Description |
|---|---|
| `fig1_horizontal.svg` + `fig1_horizontal.png` | Unified 3-node horizontal LTR workflow embedding `asset_sample`, `asset_process`, and `asset_detect` via `<defs><symbol>` + `<use>`. |
| `fig2_vertical.svg` + `fig2_vertical.png` | Unified 4-node vertical TTB workflow reusing the exact same `<symbol>` definitions and adding `asset_model`. |
| `fig3_added.svg` + `fig3_added.png` | Newly added 4-node branching DAG figure with dashed group box, verified at zero drift (`G8`) against baseline figures. |
| `fig4_legacy_unified.svg` + `fig4_legacy_unified.png` | Messy legacy `raw_legacy_fig.svg` normalized from Comic Sans / Times / neon colors to `style_config.json` tokens while preserving all 3 nodes, verbatim labels, and horizontal LTR layout. |
| `style_config.json` | Reusable visual style configuration (palette, typography, geometry, canvas). |
| `asset_mapping.json` | Reusable object-to-asset mapping enriched with `source_sha256` digests. |
| `series_manifest.json` | Complete SHA-256 provenance manifest for all figures and reusable configs. |
| `exceptions.json` | Transparent log of legacy normalization notes and PNG renderer backend used. |
| `verification_report.json` | Independent 10/10 (`G1`–`G10`) verification audit report (`overall_status: "PASS"`). |
