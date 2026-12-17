#!/usr/bin/env python3
"""Track A compiler (G01 v2): build 6-block reference-locked prompts for image-generation models.

Reads style_config.json, asset_mapping.json, and series_blueprint.json and emits
a deterministic 6-block locked prompt specification per figure (plus an optional
7th [ITERATIVE_REPAIR_PATCH_MODE] block when --failed-audit or --repair-notes is
supplied for targeted Round-2 fixes):
  1. STYLE_LOCK (honors custom visual_aesthetic from reference figure)
  2. ASSET_LOCK (exact asset file bindings, visual lock & exact integer counts)
  3. LAYOUT_LOCK (exact orientation, node/object counts & directed connections)
  4. TEXT_PRESERVATION_LOCK (verbatim labels + strict language_lock)
  5. CHAIN_OF_REFERENCE_LOCK (anchors Fig 2..N & added/replaced figs to verified Fig 1)
  6. NEGATIVE_CONSTRAINTS
  7. ITERATIVE_REPAIR_PATCH_MODE (optional targeted surgical repair)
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
        if isinstance(spec, dict):
            role_lines.append(
                f"  - {role_name}: fill={spec.get('fill')}, stroke={spec.get('stroke')}, "
                f"icon_tint={spec.get('icon_tint', spec.get('stroke'))}"
            )
        else:
            role_lines.append(f"  - {role_name}: {spec}")

    default_aesthetic = (
        "Match the exact visual rendering aesthetic, line weight, shading/flatness, proportions, "
        "and publication-grade finish of the provided style reference image."
        if reference_figure
        else "Publication-grade clean scientific figure style with uniform strokes, crisp edges, balanced whitespace, and zero decorative clutter."
    )
    aesthetic = style.get("visual_aesthetic") or default_aesthetic

    lines = [
        "[STYLE_LOCK]",
        f"Style Name: {style.get('style_name', 'scientific_series_unified')}",
        f"Visual Aesthetic: {aesthetic}",
        f"Canvas Background: solid {canvas.get('background_hex', '#FFFFFF')}",
        f"Typography: {typo.get('font_family', 'DejaVu Sans, Arial, sans-serif')} "
        f"(title={typo.get('title_size_px', 16)}px bold, node_label={typo.get('node_label_size_px', 12)}px, "
        f"sublabel={typo.get('sublabel_size_px', 10)}px, primary_text={typo.get('text_primary_hex', '#1F2937')}, "
        f"secondary_text={typo.get('text_secondary_hex', '#4B5563')})",
        f"Geometry & Strokes: corner_radius={geom.get('corner_radius_px', 10)}px, "
        f"node_stroke_width={geom.get('node_stroke_width_px', 1.8)}px, "
        f"arrow_stroke={pal.get('arrow_stroke_hex', '#334155')} width={geom.get('arrow_stroke_width_px', 1.8)}px.",
    ]
    if role_lines:
        lines.append("Role Palette (strictly limited to these exact hex colors):")
        lines.extend(role_lines)
    if reference_figure:
        lines.append(
            f"Primary Style Reference Image: {reference_figure} "
            "(replicate its exact drawing style, line thickness, shading, color palette, background tone, and typography)."
        )
    return "\n".join(lines)


def build_asset_lock(
    fig: dict[str, Any],
    assets_map: dict[str, Any],
    search_dirs: list[Path],
) -> tuple[str, list[dict[str, Any]], dict[str, int]]:
    nodes = fig.get("nodes", [])
    counts: Counter[str] = Counter()
    for n in nodes:
        aid = n.get("asset_id")
        if aid:
            counts[aid] += int(n.get("count", 1))
    # Also support explicit figure-level required_asset_counts dict
    for aid, c in (fig.get("required_asset_counts") or {}).items():
        counts[aid] = max(counts.get(aid, 0), int(c))

    asset_defs = assets_map.get("assets", {})
    lines = ["[ASSET_LOCK]"]
    refs: list[dict[str, Any]] = []

    if not counts:
        lines.append("No external object/icon assets assigned; preserve uniform object rendering matching the style reference.")
        return "\n".join(lines), refs, {}

    lines.append(
        "Reuse ONLY the exact provided object assets mapped below with EXACT occurrence counts and identical drawing style across the entire series:"
    )
    for asset_id, cnt in sorted(counts.items()):
        meta = asset_defs.get(asset_id, {})
        src = meta.get("source_path", "<UNMAPPED>")
        resolved = resolve_asset_path(src, search_dirs) if src != "<UNMAPPED>" else None
        digest = sha256_file(resolved) if resolved else meta.get("source_sha256")
        bound_nodes = [n.get("label", n.get("id")) for n in nodes if n.get("asset_id") == asset_id]
        vnote = f" | visual_rule='{meta['visual_notes']}'" if meta.get("visual_notes") else ""
        lines.append(
            f"  - {asset_id} ({meta.get('object_name', asset_id)}): EXACTLY {cnt} instance(s), "
            f"source='{src}', recolor='{meta.get('recolor_mode', 'preserve_asset_style')}', "
            f"bound_nodes={bound_nodes}{vnote}"
        )
        refs.append(
            {
                "asset_id": asset_id,
                "object_name": meta.get("object_name", asset_id),
                "source_path": src,
                "resolved_path": str(resolved) if resolved else None,
                "sha256": digest,
                "count": cnt,
            }
        )
    return "\n".join(lines), refs, dict(counts)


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
        "preserve_source": "strictly preserve the exact spatial layout, panel arrangement, and directional flow of the source figure",
    }.get(orient, orient)

    lines = [
        "[LAYOUT_LOCK]",
        f"Figure ID: {fig.get('figure_id')} (series_role={fig.get('series_role', 'existing_unify')})",
        f"Title: {fig.get('title', '')}",
        f"Orientation: {orient} — {orient_desc}",
        f"Exact Node/Stage Count: {expected_nodes} (render EXACTLY {expected_nodes} nodes/stages, no more, no fewer)",
        f"Exact Edge/Arrow Count: {expected_edges}",
        "Ordered Nodes / Objects:",
    ]
    for idx, n in enumerate(nodes, start=1):
        coord = ""
        if "row" in n or "col" in n:
            coord = f" [row={n.get('row', 0)}, col={n.get('col', idx - 1)}]"
        cnt_str = f" (count={n['count']})" if n.get("count", 1) != 1 else ""
        lines.append(
            f"  {idx}. id={n.get('id')} | role={n.get('role', 'neutral')} | "
            f"asset={n.get('asset_id', 'none')}{cnt_str}{coord} | "
            f"label='{n.get('label', '')}' | sublabel='{n.get('sublabel', '')}'"
        )
    if edges:
        lines.append("Directed Connections:")
        for e in edges:
            lbl = f" (edge_label='{e['label']}')" if e.get("label") else ""
            lines.append(f"  - {e.get('from')} -> {e.get('to')}{lbl}")
    return "\n".join(lines)


def build_text_lock(fig: dict[str, Any]) -> str:
    lang = fig.get("language_lock", "preserve_source")
    lang_rule = {
        "en": "STRICT ENGLISH ONLY — DO NOT translate any text into Chinese even if instructions are in Chinese.",
        "zh": "STRICT CHINESE ONLY — render all Chinese characters crisp, legible, and free of corrupted strokes.",
        "bilingual": "BILINGUAL (Chinese + English) — preserve both languages cleanly with consistent hierarchy.",
        "preserve_source": "Preserve the exact language of every label listed below without unsolicited translation.",
    }.get(lang, f"Language lock: {lang}")

    req = list(fig.get("required_labels", []))
    for n in fig.get("nodes", []):
        if n.get("label") and n["label"] not in req:
            req.append(n["label"])
    lines = [
        "[TEXT_PRESERVATION_LOCK]",
        f"Language Policy: {lang_rule}",
        "Render every required scientific label verbatim with exact spelling, capitalization, units, and scientific symbols:",
    ]
    for lbl in req:
        lines.append(f'  - "{lbl}"')
    if fig.get("title"):
        lines.append(f'  - Title: "{fig["title"]}"')
    return "\n".join(lines)


def build_chain_of_reference_lock(
    fig: dict[str, Any],
    reference_figure: str | None,
    anchor_figure: str | None,
) -> str:
    role = fig.get("series_role", "existing_unify")
    lines = ["[CHAIN_OF_REFERENCE_LOCK]"]
    if anchor_figure:
        lines.append(
            f"Confirmed Series Anchor Image: {anchor_figure} (pass alongside the primary style reference "
            f"{reference_figure or '<style_reference>'} and mapped asset files)."
        )
        lines.append(
            "MANDATORY SERIES UNITY: This figure belongs to the SAME publication figure series as the Confirmed Series Anchor Image. "
            "Match its exact object illustration style, line thickness, shading, background color, color palette, arrow geometry, "
            "and typography weight so both figures look drawn by the exact same illustrator in one session."
        )
        if role in ("new_addition", "replacement"):
            lines.append(
                f"Incremental Role ({role}): Consume the exact confirmed style & asset rules with ZERO visual drift from existing series figures."
            )
    else:
        lines.append(
            "Anchor Figure Role: This figure establishes the visual baseline for all subsequent figures in the series. "
            "Follow the primary style reference image and provided asset images faithfully so subsequent figures can anchor directly to this output."
        )
    return "\n".join(lines)


def build_negative_constraints(fig: dict[str, Any]) -> str:
    orient = fig.get("layout_orientation", "horizontal_ltr")
    expected_nodes = fig.get("expected_node_count", len(fig.get("nodes", [])))
    lines = [
        "[NEGATIVE_CONSTRAINTS]",
        f"- DO NOT change the node/stage count from {expected_nodes} (no merged boxes, no split stages, no hallucinated extra objects).",
        "- DO NOT deviate from the exact integer asset counts declared in [ASSET_LOCK].",
        f"- DO NOT rotate or flip the '{orient}' layout orientation.",
        "- DO NOT alter, paraphrase, misspell, truncate, translate, or omit any verbatim scientific label, unit, or symbol.",
        "- DO NOT introduce off-palette colors, background color shifts, or inconsistent font families.",
        "- DO NOT invent alternative icons or replace provided object assets with different drawings.",
        "- DO NOT add watermarks, clipped edge text, overlapping labels, or decorative clutter.",
    ]
    return "\n".join(lines)


def build_repair_block(
    fid: str,
    failed_audit_path: Path | None,
    repair_notes: str | None,
) -> str | None:
    issues: list[str] = []
    if failed_audit_path and failed_audit_path.is_file():
        try:
            rep = json.loads(failed_audit_path.read_text(encoding="utf-8"))
            for chk in rep.get("checks", []):
                if chk.get("status") != "PASS":
                    cid = chk.get("id", "CHECK")
                    cname = chk.get("name", "")
                    for iss in (chk.get("details") or {}).get("issues", []):
                        if fid in str(iss) or not any(tok in str(iss) for tok in ("fig", "Figure")):
                            issues.append(f"[{cid} {cname}] {iss}")
        except Exception as exc:
            issues.append(f"Failed to parse audit report: {exc}")
    if repair_notes:
        issues.append(f"[VISUAL_AUDIT_NOTE] {repair_notes.strip()}")
    if not issues:
        return None
    lines = [
        "[ITERATIVE_REPAIR_PATCH_MODE]",
        f"Targeted Round-2 Repair for figure '{fid}': fix ONLY the defects listed below while strictly freezing all already-verified layout, objects, palette, and text:",
        *[f"  - FIX: {iss}" for iss in issues],
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile 6-block Chain-of-Reference prompts (+ optional repair patch) for scientific figure series generation."
    )
    parser.add_argument("--blueprint", required=True, help="Path to series_blueprint.json")
    parser.add_argument("--style", required=True, help="Path to style_config.json")
    parser.add_argument("--assets", required=True, help="Path to asset_mapping.json")
    parser.add_argument("--out", required=True, help="Output JSON path for compiled prompts")
    parser.add_argument("--reference-figure", default=None, help="Path to primary style reference image")
    parser.add_argument("--anchor-figure", default=None, help="Path to confirmed Figure 1 for Chain-of-Reference conditioning")
    parser.add_argument("--only-figure", default=None, help="Optional single figure_id to compile")
    parser.add_argument("--failed-audit", default=None, help="Optional failed verification_report.json to trigger Round-2 repair mode")
    parser.add_argument("--repair-notes", default=None, help="Optional human/visual inspection defect notes for Round-2 repair mode")
    args = parser.parse_args()

    bp_path = Path(args.blueprint)
    style_path = Path(args.style)
    assets_path = Path(args.assets)

    blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
    style = json.loads(style_path.read_text(encoding="utf-8"))
    assets_map = json.loads(assets_path.read_text(encoding="utf-8"))

    search_dirs = [assets_path.parent, bp_path.parent, Path.cwd()]
    style_block = build_style_lock(style, args.reference_figure)
    failed_audit_p = Path(args.failed_audit) if args.failed_audit else None

    target_figs = blueprint.get("figures", [])
    if args.only_figure:
        target_figs = [f for f in target_figs if f.get("figure_id") == args.only_figure]
        if not target_figs:
            print(f"ERROR: --only-figure '{args.only_figure}' not found in blueprint", file=sys.stderr)
            return 2

    compiled_figures: list[dict[str, Any]] = []
    for idx, fig in enumerate(target_figs):
        fid = str(fig.get("figure_id"))
        # Apply anchor figure to all figures when explicitly provided (unless this figure IS the anchor path itself)
        use_anchor = args.anchor_figure
        if use_anchor and Path(use_anchor).stem == fid and not (failed_audit_p or args.repair_notes):
            use_anchor = None

        asset_block, asset_refs, asset_counts = build_asset_lock(fig, assets_map, search_dirs)
        layout_block = build_layout_lock(fig)
        text_block = build_text_lock(fig)
        chain_block = build_chain_of_reference_lock(fig, args.reference_figure, use_anchor)
        neg_block = build_negative_constraints(fig)
        repair_block = build_repair_block(fid, failed_audit_p, args.repair_notes)

        blocks: dict[str, str] = {
            "STYLE_LOCK": style_block,
            "ASSET_LOCK": asset_block,
            "LAYOUT_LOCK": layout_block,
            "TEXT_PRESERVATION_LOCK": text_block,
            "CHAIN_OF_REFERENCE_LOCK": chain_block,
            "NEGATIVE_CONSTRAINTS": neg_block,
        }
        parts = [style_block, asset_block, layout_block, text_block, chain_block, neg_block]
        if repair_block:
            blocks["ITERATIVE_REPAIR_PATCH_MODE"] = repair_block
            parts.append(repair_block)

        conditioning_images: list[str] = []
        if args.reference_figure:
            conditioning_images.append(args.reference_figure)
        if use_anchor and use_anchor not in conditioning_images:
            conditioning_images.append(use_anchor)
        for ar in asset_refs:
            rp = ar.get("resolved_path") or ar.get("source_path")
            if rp and rp != "<UNMAPPED>" and rp not in conditioning_images:
                conditioning_images.append(rp)

        compiled_figures.append(
            {
                "figure_id": fid,
                "series_role": fig.get("series_role", "existing_unify"),
                "layout_orientation": fig.get("layout_orientation", "horizontal_ltr"),
                "expected_node_count": fig.get("expected_node_count", len(fig.get("nodes", []))),
                "expected_edge_count": fig.get("expected_edge_count", len(fig.get("edges", []))),
                "asset_counts": asset_counts,
                "reference_figure": args.reference_figure,
                "anchor_figure": use_anchor,
                "conditioning_images": conditioning_images,
                "asset_references": asset_refs,
                "repair_mode": repair_block is not None,
                "blocks": blocks,
                "compiled_prompt": "\n\n".join(parts),
            }
        )

    payload = {
        "schema_version": "1.1",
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
    print(f"Wrote {len(compiled_figures)} 6-block Chain-of-Reference prompt(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
