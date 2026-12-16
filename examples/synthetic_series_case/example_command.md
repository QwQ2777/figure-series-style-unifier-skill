# Synthetic Series Unification Walkthrough (Illustrative Example Only)

> **Disclaimer**: All figures, icons, and labels in this folder are **minimal synthetic examples** created strictly for offline verification and usage demonstration. Never treat them as official evaluation cases.

## 1. Inspect Input Directory

```bash
python3 ../../scripts/inspect_series_case.py \
  --input-dir . \
  --work-dir /tmp/series_demo_work
```

## 2. Generate Unified Editable SVGs + PNG Previews

```bash
python3 ../../scripts/svg_series_engine.py \
  --blueprint series_blueprint.json \
  --style style_config.json \
  --assets asset_mapping.json \
  --out-dir /tmp/series_demo_out \
  --work-dir /tmp/series_demo_work
```

## 3. Incrementally Add or Replace a Single Figure (`--only-figure`)

Reuse the exact confirmed `style_config.json` and `asset_mapping.json`:

```bash
python3 ../../scripts/svg_series_engine.py \
  --blueprint series_blueprint.json \
  --style /tmp/series_demo_out/style_config.json \
  --assets /tmp/series_demo_out/asset_mapping.json \
  --asset-base-dir . \
  --out-dir /tmp/series_demo_out \
  --only-figure fig3_added
```

## 4. Compile Reference-Locked Prompts (Image-Generation Track B)

```bash
python3 ../../scripts/prompt_lock_builder.py \
  --blueprint series_blueprint.json \
  --style /tmp/series_demo_out/style_config.json \
  --assets /tmp/series_demo_out/asset_mapping.json \
  --out /tmp/series_demo_work/image_gen_prompts.json
```

## 5. Run Independent 10-Invariant Consistency Audit

```bash
python3 ../../scripts/verify_series.py \
  --output-dir /tmp/series_demo_out \
  --work-dir /tmp/series_demo_work \
  --blueprint series_blueprint.json \
  --strict
```
