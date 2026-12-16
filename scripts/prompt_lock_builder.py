#!/usr/bin/env python3
"""Track B compiler: build reference-locked prompts for image-generation models.

Reads style_config.json, asset_mapping.json, and series_blueprint.json and
emits a deterministic 5-block locked prompt specification per figure:
  1. STYLE_LOCK
  2. ASSET_LOCK
  3. LAYOUT_LOCK
  4. TEXT_PRESERVATION_LOCK
  5. NEGATIVE_CONSTRAINTS
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_asset_path(source_path: str, search_dirs: list[Path]) -> Path | None:
    p = Path(source_path)
    if p.is_absolute() and p.is_file():
        return p
    for base in search_dirs:
        cand = base / source_path
        if cand.is_file():
            return cand
    return None


def build_style_lock(style: dict[str, Any], reference_figure: str | None) -> str:
    canvas = style.get("canvas", {})
    typo = style.get("typography", {})
    pal = style.get("palette", {})
    geom = style.get("geometry", {})
    roles = pal.get("roles", {})

    role_lines = []
    for role_name, spec in roles.items():
        role_lines.append(
            f"  - {role_name}: fill={spec.get('fill')}, stroke={spec.get('stroke')}, "
            f"icon_tint={spec.get('icon_tint', spec.get('stroke'))}"
        )

    lines = [
        "[STYLE_LOCK]",
        f"Style Name: {style.get('style_name', 'scientific_series_unified')}",
        "Visual Aesthetic: Publication-grade flat vector scientific schematic, clean crisp edges, zero 3D bevels, zero photorealistic shadows, zero decorative clutter.",
        f"Canvas Background: solid {canvas.get('background_hex', '#FFFFFF')}",
        f"Typography: {typo.get('font_family', 'DejaVu Sans, Arial, sans-serif')} "
        f"(title={typo.get('title_size_px', 16)}px bold, node_label={typo.get('node_label_size_px', 12)}px, "
        f"sublabel={typo.get('sublabel_size_px', 10)}px, primary_text={typo.get('text_primary_hex', '#1F2937')}, "
        f"secondary_text={typo.get('text_secondary_hex', '#4B5563')})",
        f"Geometry & Strokes: rounded rectangles corner_radius={geom.get('corner_radius_px', 10)}px, "
        f"node_stroke_width={geom.get('node_stroke_width_px', 1.8)}px, "
        f"arrow_stroke={pal.get('arrow_stroke_hex', '#334155')} width={geom.get('arrow_stroke_width_px', 1.8)}px.",
        "Role Palette (strictly limited to these exact hex colors):",
        *role_lines,
    ]
    if reference_figure:
        lines.append(
            f"Style Reference Conditioning Image: {reference_figure} "
            "(match line weight, icon rendering style, proportions, and flat palette exactly)."
        )
    return "\n".join(lines)


def build_asset_lock(
    fig: dict[str, Any],
    assets_map: dict[str, Any],
    search_dirs: list[Path],
) -> tuple[str, list[dict[str, Any]]]:
    nodes = fig.get("nodes", [])
    counts = Counter(n.get("asset_id") for n in nodes if n.get("asset_id"))
    asset_defs = assets_map.get("assets", {})
    lines = ["[ASSET_LOCK]"]
    refs: list[dict[str, Any]] = []

    if not counts:
        lines.append("No external icon assets assigned; preserve clean uniform node glyphs.")
        return "\n".join(lines), refs

    lines.append(
        "Use ONLY the exact provided object assets mapped below with exact occurrence counts and consistent rendering style:"
    )
    for asset_id, cnt in sorted(counts.items()):
        meta = asset_defs.get(asset_id, {})
        src = meta.get("source_path", "<UNMAPPED>")
        resolved = resolve_asset_path(src, search_dirs) if src != "<UNMAPPED>" else None
        digest = sha256_file(resolved) if resolved else meta.get("source_sha256")
        bound_nodes = [n.get("label", n.get("id")) for n in nodes if n.get("asset_id") == asset_id]
        lines.append(
            f"  - {asset_id} ({meta.get('object_name', asset_id)}): count={cnt}, "
            f"source='{src}', recolor='{meta.get('recolor_mode', 'apply_role_tint')}', "
            f"bound_nodes={bound_nodes}"
        )
        refs.append(
            {
                "asset_id": asset_id,
                "source_path": src,
                "resolved_path": str(resolved) if resolved else None,
                "sha256": digest,
                "count": cnt,
            }
        )
    return "\n".join(lines), refs


def build_layout_lock(fig: dict[str, Any]) -> str:
    orient = fig.get("layout_orientation", "horizontal_ltr")
    nodes = fig.get("nodes", [])
    edges = fig.get("edges", [])
    expected_nodes = fig.get("expected_node_count", len(nodes))
    expected_edges = fig.get("expected_edge_count", len(edges))

    orient_desc = {
        "horizontal_ltr": "strict horizontal left-to-right linear progression (stage 1 on far left -> final stage on far right)",
        "vertical_ttb": "strict vertical top-to-bottom linear progression (stage 1 at top -> final stage at bottom)",
        "grid": "strict 2D grid preserving exact declared (row, col) coordinates",
        "branching": "strict directed branching DAG preserving exact stage column order and branch lanes",
    }.get(orient, orient)

    lines = [
        "[LAYOUT_LOCK]",
        f"Figure ID: {fig.get('figure_id')} (series_role={fig.get('series_role', 'existing_unify')})",
        f"Title: {fig.get('title', '')}",
        f"Orientation: {orient} — {orient_desc}",
        f"Exact Node Count: {expected_nodes} (must render EXACTLY {expected_nodes} nodes, no more, no fewer)",
        f"Exact Edge Count: {expected_edges}",
        "Ordered Nodes:",
    ]
    for idx, n in enumerate(nodes, start=1):
        coord = ""
        if "row" in n or "col" in n:
            coord = f" [row={n.get('row', 0)}, col={n.get('col', idx - 1)}]"
        lines.append(
            f"  {idx}. id={n.get('id')} | role={n.get('role', 'neutral')} | "
            f"asset={n.get('asset_id', 'none')}{coord} | "
            f"label='{n.get('label', '')}' | sublabel='{n.get('sublabel', '')}'"
        )
    if edges:
        lines.append("Directed Connections:")
        for e in edges:
            lbl = f" (edge_label='{e['label']}')" if e.get("label") else ""
            lines.append(f"  - {e.get('from')} -> {e.get('to')}{lbl}")
    return "\n".join(lines)


def build_text_lock(fig: dict[str, Any]) -> str:
    req = list(fig.get("required_labels", []))
    for n in fig.get("nodes", []):
        if n.get("label") and n["label"] not in req:
            req.append(n["label"])
    lines = [
        "[TEXT_PRESERVATION_LOCK]",
        "Render every required scientific label verbatim with exact spelling, capitalization, units, and symbols:",
    ]
    for lbl in req:
        lines.append(f'  - "{lbl}"')
    if fig.get("title"):
        lines.append(f'  - Title: "{fig["title"]}"')
    return "\n".join(lines)


def build_negative_constraints(fig: dict[str, Any]) -> str:
    orient = fig.get("layout_orientation", "horizontal_ltr")
    expected_nodes = fig.get("expected_node_count", len(fig.get("nodes", [])))
    lines = [
        "[NEGATIVE_CONSTRAINTS]",
        f"- DO NOT change the node count from {expected_nodes} (no merged boxes, no split stages, no extra decorative callouts).",
        f"- DO NOT rotate or flip the '{orient}' layout orientation.",
        "- DO NOT alter, paraphrase, misspell, truncate, or omit any verbatim scientific label or unit.",
        "- DO NOT introduce neon, rainbow, gradient, or off-palette colors outside style_config.json.",
        "- DO NOT invent alternative icons or replace mapped assets with different drawings.",
        "- DO NOT add watermarks, drop shadows, glossy 3D textures, or inconsistent font families.",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile reference-locked prompts for scientific figure series generation."
    )
    parser.add_argument("--blueprint", required=True, help="Path to series_blueprint.json")
    parser.add_argument("--style", required=True, help="Path to style_config.json")
    parser.add_argument("--assets", required=True, help="Path to asset_mapping.json")
    parser.add_argument("--out", required=True, help="Output JSON path for compiled prompts")
    parser.add_argument(
        "--reference-figure",
        default=None,
        help="Optional path to baseline reference figure for style conditioning",
    )
    args = parser.parse_args()

    bp_path = Path(args.blueprint)
    style_path = Path(args.style)
    assets_path = Path(args.assets)

    blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
    style = json.loads(style_path.read_text(encoding="utf-8"))
    assets_map = json.loads(assets_path.read_text(encoding="utf-8"))

    search_dirs = [assets_path.parent, bp_path.parent, Path.cwd()]
    style_block = build_style_lock(style, args.reference_figure)

    compiled_figures: list[dict[str, Any]] = []
    for fig in blueprint.get("figures", []):
        asset_block, asset_refs = build_asset_lock(fig, assets_map, search_dirs)
        layout_block = build_layout_lock(fig)
        text_block = build_text_lock(fig)
        neg_block = build_negative_constraints(fig)

        full_prompt = "\n\n".join(
            [style_block, asset_block, layout_block, text_block, neg_block]
        )
        compiled_figures.append(
            {
                "figure_id": fig.get("figure_id"),
                "series_role": fig.get("series_role", "existing_unify"),
                "layout_orientation": fig.get("layout_orientation", "horizontal_ltr"),
                "expected_node_count": fig.get("expected_node_count", len(fig.get("nodes", []))),
                "expected_edge_count": fig.get("expected_edge_count", len(fig.get("edges", []))),
                "reference_figure": args.reference_figure,
                "asset_references": asset_refs,
                "blocks": {
                    "STYLE_LOCK": style_block,
                    "ASSET_LOCK": asset_block,
                    "LAYOUT_LOCK": layout_block,
                    "TEXT_PRESERVATION_LOCK": text_block,
                    "NEGATIVE_CONSTRAINTS": neg_block,
                },
                "compiled_prompt": full_prompt,
            }
        )

    payload = {
        "schema_version": "1.0",
        "series_id": blueprint.get("series_id", "series_main"),
        "style_name": style.get("style_name"),
        "style_config_sha256": sha256_file(style_path),
        "asset_mapping_sha256": sha256_file(assets_path),
        "figure_count": len(compiled_figures),
        "figures": compiled_figures,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {len(compiled_figures)} reference-locked prompts to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
