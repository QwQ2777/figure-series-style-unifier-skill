#!/usr/bin/env python3
"""Independent 10-invariant (G1-G10) cross-figure consistency auditor for scientific figure series.

Reads actual on-disk deliverables (SVGs, PNGs, style_config.json, asset_mapping.json,
series_manifest.json, exceptions.json, and optionally result.json) and audits:
  G1  Asset-mapping usage & exact counts (<defs><symbol> + <use> / <image>)
  G2  Cross-figure typography unity (font-family & semantic font-size tiers)
  G3  Cross-figure palette hex membership & stroke-width unity
  G4  Verbatim scientific label preservation across all figures
  G5  Exact node count and edge count preservation
  G6  Layout orientation preservation (horizontal_ltr, vertical_ttb, grid, branching)
  G7  SVG XML validity + PNG binary header, resolution, non-blank variance & canvas bg match
  G8  Zero style/symbol drift on newly added or replaced figures vs baseline series
  G9  Reusable style_config.json / asset_mapping.json & result.json output_contract compliance
  G10 SHA-256 provenance integrity across manifest, configs, SVGs, and PNGs
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
STYLE_PROP_RE = re.compile(r"([a-zA-Z_-]+)\s*:\s*([^;]+)")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def normalize_hex(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", s):
        return "#" + "".join(ch * 2 for ch in s[1:]).upper()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", s):
        return s.upper()
    return None


def hex_to_rgb(hx: str) -> tuple[int, int, int]:
    nh = normalize_hex(hx) or "#FFFFFF"
    return int(nh[1:3], 16), int(nh[3:5], 16), int(nh[5:7], 16)


def parse_float(val: str | None) -> float | None:
    if val is None:
        return None
    m = re.search(r"[-+]?(?:\d*\.\d+|\d+)", str(val))
    return float(m.group(0)) if m else None


def parse_inline_style(style_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in STYLE_PROP_RE.findall(style_str or ""):
        out[k.strip().lower()] = v.strip()
    return out


def collect_allowed_hex_palette(style: dict[str, Any]) -> set[str]:
    allowed: set[str] = set()

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
        elif isinstance(obj, str):
            nh = normalize_hex(obj)
            if nh:
                allowed.add(nh)

    walk(style.get("canvas", {}))
    walk(style.get("typography", {}))
    walk(style.get("palette", {}))
    return allowed


def canonical_symbol_hash(sym_el: ET.Element) -> str:
    raw = ET.tostring(sym_el, encoding="utf-8")
    compact = re.sub(rb"\s+", b" ", raw).strip()
    return hashlib.sha256(compact).hexdigest()


def inspect_svg_for_audit(svg_path: Path) -> dict[str, Any]:
    res: dict[str, Any] = {
        "valid_xml": False,
        "viewBox": None,
        "canvas_bg": None,
        "symbols": {},
        "symbol_recolor_modes": {},
        "use_counts": Counter(),
        "image_counts": Counter(),
        "placeholder_counts": Counter(),
        "font_families": [],
        "font_sizes": [],
        "hex_colors": [],
        "non_defs_stroke_widths": [],
        "node_stroke_widths": [],
        "edge_stroke_widths": [],
        "texts": [],
        "verbatim_labels": [],
        "nodes": [],
        "edges": [],
    }
    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except Exception as exc:
        res["error"] = str(exc)
        return res

    res["valid_xml"] = True
    res["viewBox"] = root.attrib.get("viewBox")

    def walk(el: ET.Element, inside_defs: bool = False, preserve_sym_colors: bool = False, parent_class: str = "") -> None:
        tag = strip_ns(el.tag)
        cls = el.attrib.get("class", "") or parent_class
        inline = parse_inline_style(el.attrib.get("style", ""))
        merged = {k.lower(): v for k, v in el.attrib.items()}
        merged.update(inline)

        if tag == "rect" and el.attrib.get("id") == "canvas_bg":
            res["canvas_bg"] = normalize_hex(merged.get("fill"))

        cur_preserve = preserve_sym_colors
        if tag == "symbol":
            sid = el.attrib.get("id") or el.attrib.get("data-asset-id")
            if sid:
                res["symbols"][sid] = canonical_symbol_hash(el)
                rm = el.attrib.get("data-recolor-mode", "apply_role_tint")
                res["symbol_recolor_modes"][sid] = rm
                if rm == "preserve_original":
                    cur_preserve = True

        if tag == "use":
            aid = el.attrib.get("data-asset-id") or (el.attrib.get("href", "").lstrip("#"))
            if aid:
                res["use_counts"][aid] += 1
        elif tag == "image":
            aid = el.attrib.get("data-asset-id")
            if aid:
                res["image_counts"][aid] += 1
        elif el.attrib.get("data-placeholder") == "true" and el.attrib.get("data-asset-id"):
            res["placeholder_counts"][el.attrib["data-asset-id"]] += 1

        if "data-node-id" in el.attrib:
            res["nodes"].append(
                {
                    "id": el.attrib["data-node-id"],
                    "cx": parse_float(el.attrib.get("data-cx")),
                    "cy": parse_float(el.attrib.get("data-cy")),
                    "asset_id": el.attrib.get("data-asset-id"),
                }
            )
        if "data-edge-id" in el.attrib:
            res["edges"].append(
                {
                    "id": el.attrib["data-edge-id"],
                    "from": el.attrib.get("data-from"),
                    "to": el.attrib.get("data-to"),
                }
            )

        if not cur_preserve:
            for prop in ("fill", "stroke", "color", "stop-color"):
                val = merged.get(prop)
                if val:
                    for m in HEX_RE.findall(val):
                        nh = normalize_hex(m)
                        if nh:
                            res["hex_colors"].append(nh)

        if not inside_defs and "stroke-width" in merged:
            sw = parse_float(merged["stroke-width"])
            if sw is not None:
                res["non_defs_stroke_widths"].append(sw)
                if "series-node" in cls:
                    res["node_stroke_widths"].append(sw)
                elif "series-edge" in cls:
                    res["edge_stroke_widths"].append(sw)

        if tag == "text":
            ff = merged.get("font-family")
            if ff is not None:
                res["font_families"].append(ff.strip().strip("'\""))
            else:
                res["font_families"].append("<MISSING>")
            fs = parse_float(merged.get("font-size"))
            if fs is not None:
                res["font_sizes"].append(fs)
            else:
                res["font_sizes"].append(-1.0)
            joined = " ".join("".join(el.itertext()).split())
            if joined:
                res["texts"].append(joined)
            if "data-verbatim-label" in el.attrib:
                res["verbatim_labels"].append(el.attrib["data-verbatim-label"])

        next_defs = inside_defs or (tag == "defs")
        for ch in el:
            walk(ch, inside_defs=next_defs, preserve_sym_colors=cur_preserve, parent_class=cls)

    walk(root, inside_defs=False, preserve_sym_colors=False, parent_class="")
    return res


def check_png_integrity(png_path: Path, expected_bg_hex: str) -> tuple[bool, dict[str, Any]]:
    meta: dict[str, Any] = {"exists": png_path.is_file()}
    if not png_path.is_file():
        return False, meta

    raw = png_path.read_bytes()
    meta["size_bytes"] = len(raw)
    if len(raw) < 2048:
        meta["error"] = "PNG file unexpectedly tiny (< 2 KB)"
        return False, meta
    if raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        meta["error"] = "Invalid PNG magic header or missing IHDR"
        return False, meta

    w, h = struct.unpack(">II", raw[16:24])
    meta["width_px"] = int(w)
    meta["height_px"] = int(h)
    if w < 200 or h < 120:
        meta["error"] = f"PNG resolution too low: {w}x{h}"
        return False, meta

    # Pixel-level variance and corner background check via Pillow or Matplotlib
    rgb_arr = None
    if importlib.util.find_spec("PIL") is not None and importlib.util.find_spec("numpy") is not None:
        try:
            import numpy as np  # type: ignore
            from PIL import Image  # type: ignore

            with Image.open(png_path) as im:
                rgb_arr = np.asarray(im.convert("RGB"), dtype=np.float32)
        except Exception:
            rgb_arr = None
    elif importlib.util.find_spec("matplotlib") is not None and importlib.util.find_spec("numpy") is not None:
        try:
            import matplotlib.image as mpimg  # type: ignore
            import numpy as np  # type: ignore

            arr = mpimg.imread(str(png_path))
            if arr.max() <= 1.0:
                arr = arr * 255.0
            rgb_arr = arr[:, :, :3].astype(np.float32)
        except Exception:
            rgb_arr = None

    if rgb_arr is not None:
        std_val = float(rgb_arr.std())
        meta["rgb_std"] = round(std_val, 3)
        if std_val < 1.0:
            meta["error"] = f"PNG appears blank/flat (rgb_std={std_val:.3f})"
            return False, meta
        corner = rgb_arr[0, 0]
        exp_rgb = hex_to_rgb(expected_bg_hex)
        max_diff = max(abs(float(corner[i]) - exp_rgb[i]) for i in range(3))
        meta["corner_rgb"] = [int(round(float(c))) for c in corner]
        meta["expected_bg_rgb"] = list(exp_rgb)
        if max_diff > 8.0:
            meta["error"] = (
                f"Corner background RGB {meta['corner_rgb']} differs from canvas.background_hex "
                f"{expected_bg_hex} {list(exp_rgb)}"
            )
            return False, meta

    return True, meta


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify 10 hard invariants (G1-G10) across a unified scientific figure series."
    )
    parser.add_argument("--output-dir", required=True, help="Directory with generated SVG/PNG & configs")
    parser.add_argument("--work-dir", default=None, help="Working directory (defaults to output-dir)")
    parser.add_argument("--blueprint", required=True, help="Path to series_blueprint.json")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json")
    parser.add_argument("--require-result-json", action="store_true", help="Require valid result.json")
    parser.add_argument("--allow-placeholder-assets", action="store_true", help="Allow logged missing-asset placeholders in G1")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any invariant fails")
    parser.add_argument("--report-out", default=None, help="Optional output path for verification_report.json")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    bp_path = Path(args.blueprint)
    style_path = out_dir / "style_config.json"
    assets_path = out_dir / "asset_mapping.json"
    manifest_path = out_dir / "series_manifest.json"
    result_path = out_dir / "result.json"

    blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
    style = json.loads(style_path.read_text(encoding="utf-8")) if style_path.is_file() else {}
    assets_map = json.loads(assets_path.read_text(encoding="utf-8")) if assets_path.is_file() else {}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    case_data = (
        json.loads(Path(args.case_json).read_text(encoding="utf-8"))
        if args.case_json and Path(args.case_json).is_file()
        else None
    )

    figures_bp = blueprint.get("figures", [])
    svg_audits: dict[str, dict[str, Any]] = {}
    for fig in figures_bp:
        fid = fig["figure_id"]
        svg_p = out_dir / f"{fid}.svg"
        if svg_p.is_file():
            svg_audits[fid] = inspect_svg_for_audit(svg_p)
        else:
            svg_audits[fid] = {"valid_xml": False, "error": f"Missing file: {svg_p}"}

    checks: list[dict[str, Any]] = []

    def add_check(cid: str, name: str, passed: bool, details: Any) -> None:
        checks.append(
            {
                "id": cid,
                "name": name,
                "status": "PASS" if passed else "FAIL",
                "details": details,
            }
        )

    # G1: Asset-mapping usage & exact counts
    g1_issues: list[str] = []
    declared_assets = set((assets_map.get("assets") or {}).keys())
    for fig in figures_bp:
        if fig.get("mode", "compose") != "compose":
            continue
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml"):
            g1_issues.append(f"{fid}: invalid or missing SVG")
            continue
        expected_counts = Counter(n["asset_id"] for n in fig.get("nodes", []) if n.get("asset_id"))
        for aid, exp_cnt in expected_counts.items():
            if aid not in declared_assets:
                g1_issues.append(f"{fid}: asset_id '{aid}' missing from asset_mapping.json")
            actual_real = aud["use_counts"].get(aid, 0) + aud["image_counts"].get(aid, 0)
            actual_ph = aud["placeholder_counts"].get(aid, 0)
            if actual_real == exp_cnt:
                if aud["use_counts"].get(aid, 0) > 0 and aid not in aud["symbols"]:
                    g1_issues.append(f"{fid}: <use> references '{aid}' without <defs><symbol id='{aid}'>")
            elif args.allow_placeholder_assets and (actual_real + actual_ph == exp_cnt):
                pass
            else:
                g1_issues.append(
                    f"{fid}: asset '{aid}' expected count {exp_cnt}, found real={actual_real}, placeholder={actual_ph}"
                )
    add_check("G1", "asset_mapping_usage", len(g1_issues) == 0, {"issues": g1_issues})

    # G2: Typography unity
    g2_issues: list[str] = []
    typo = style.get("typography", {})
    primary_font_token = (typo.get("font_family", "DejaVu Sans").split(",")[0]).strip().lower()
    allowed_sizes = {
        float(typo.get("title_size_px", 16)),
        float(typo.get("node_label_size_px", 12)),
        float(typo.get("sublabel_size_px", 10)),
        float(typo.get("edge_label_size_px", 10)),
    }
    for fig in figures_bp:
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml"):
            g2_issues.append(f"{fid}: invalid/missing SVG")
            continue
        for ff in aud["font_families"]:
            first_tok = ff.split(",")[0].strip().lower()
            if first_tok != primary_font_token:
                g2_issues.append(f"{fid}: off-spec font-family '{ff}' (expected prefix '{primary_font_token}')")
                break
        for fs in aud["font_sizes"]:
            if not any(abs(fs - a) <= 0.5 for a in allowed_sizes):
                g2_issues.append(f"{fid}: off-spec font-size {fs}px (allowed {sorted(allowed_sizes)})")
                break
    add_check("G2", "typography_unity", len(g2_issues) == 0, {"issues": g2_issues})

    # G3: Palette & stroke unity
    g3_issues: list[str] = []
    allowed_hexes = collect_allowed_hex_palette(style)
    geom = style.get("geometry", {})
    allowed_sws = {
        float(geom.get("node_stroke_width_px", 1.8)),
        float(geom.get("arrow_stroke_width_px", 1.8)),
    }
    for fig in figures_bp:
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml"):
            g3_issues.append(f"{fid}: invalid/missing SVG")
            continue
        rogue_colors = sorted({c for c in aud["hex_colors"] if c not in allowed_hexes})
        if rogue_colors:
            g3_issues.append(f"{fid}: rogue off-palette hex colors detected: {rogue_colors}")
        rogue_sws = sorted(
            {sw for sw in aud["non_defs_stroke_widths"] if not any(abs(sw - a) <= 0.15 for a in allowed_sws)}
        )
        if rogue_sws:
            g3_issues.append(f"{fid}: off-spec stroke-widths outside <defs>: {rogue_sws} (allowed {sorted(allowed_sws)})")
    add_check(
        "G3",
        "palette_and_stroke_unity",
        len(g3_issues) == 0,
        {"allowed_palette_size": len(allowed_hexes), "issues": g3_issues},
    )

    # G4: Verbatim scientific label preservation
    g4_issues: list[str] = []
    for fig in figures_bp:
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml"):
            g4_issues.append(f"{fid}: invalid/missing SVG")
            continue
        haystack_texts = aud["texts"] + aud["verbatim_labels"]
        combined_norm = " | ".join(haystack_texts)
        req_labels = list(fig.get("required_labels", []))
        for n in fig.get("nodes", []):
            if n.get("label") and n["label"] not in req_labels:
                req_labels.append(n["label"])
        for req in req_labels:
            req_norm = " ".join(req.split())
            found = any(req_norm == " ".join(t.split()) or req_norm in " ".join(t.split()) for t in haystack_texts)
            if not found and req_norm not in combined_norm:
                g4_issues.append(f"{fid}: missing verbatim scientific label '{req}'")
    add_check("G4", "verbatim_label_preservation", len(g4_issues) == 0, {"issues": g4_issues})

    # G5: Exact node & edge count preservation
    g5_issues: list[str] = []
    for fig in figures_bp:
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml"):
            g5_issues.append(f"{fid}: invalid/missing SVG")
            continue
        exp_n = fig.get("expected_node_count")
        if exp_n is not None and len(aud["nodes"]) != int(exp_n):
            g5_issues.append(f"{fid}: node count mismatch (expected {exp_n}, actual {len(aud['nodes'])})")
        exp_e = fig.get("expected_edge_count")
        if exp_e is not None and len(aud["edges"]) != int(exp_e):
            g5_issues.append(f"{fid}: edge count mismatch (expected {exp_e}, actual {len(aud['edges'])})")
    add_check("G5", "node_and_edge_count_preservation", len(g5_issues) == 0, {"issues": g5_issues})

    # G6: Layout orientation preservation
    g6_issues: list[str] = []
    for fig in figures_bp:
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml"):
            g6_issues.append(f"{fid}: invalid/missing SVG")
            continue
        orient = fig.get("layout_orientation", "horizontal_ltr")
        node_map = {n["id"]: n for n in aud["nodes"]}
        ordered_nodes = (
            [node_map[n["id"]] for n in fig.get("nodes", []) if n["id"] in node_map]
            if fig.get("nodes")
            else aud["nodes"]
        )
        coords = [(n["cx"], n["cy"]) for n in ordered_nodes if n["cx"] is not None and n["cy"] is not None]
        if len(coords) >= 2:
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            if orient == "horizontal_ltr":
                if not all(xs[i] < xs[i + 1] for i in range(len(xs) - 1)):
                    g6_issues.append(f"{fid}: horizontal_ltr violated (cx={xs})")
                elif (max(xs) - min(xs)) <= (max(ys) - min(ys)):
                    g6_issues.append(f"{fid}: horizontal_ltr span not horizontally dominant")
            elif orient == "vertical_ttb":
                if not all(ys[i] < ys[i + 1] for i in range(len(ys) - 1)):
                    g6_issues.append(f"{fid}: vertical_ttb violated (cy={ys})")
                elif (max(ys) - min(ys)) <= (max(xs) - min(xs)):
                    g6_issues.append(f"{fid}: vertical_ttb span not vertically dominant")
            elif orient == "grid" and fig.get("nodes"):
                bp_nodes = fig["nodes"]
                for i in range(len(bp_nodes)):
                    for j in range(i + 1, len(bp_nodes)):
                        a, b = bp_nodes[i], bp_nodes[j]
                        if a["id"] not in node_map or b["id"] not in node_map:
                            continue
                        na, nb = node_map[a["id"]], node_map[b["id"]]
                        if a.get("row") == b.get("row") and a.get("col", 0) < b.get("col", 0):
                            if not (na["cx"] < nb["cx"]):
                                g6_issues.append(f"{fid}: grid horizontal order violated for {a['id']}->{b['id']}")
                        if a.get("col") == b.get("col") and a.get("row", 0) < b.get("row", 0):
                            if not (na["cy"] < nb["cy"]):
                                g6_issues.append(f"{fid}: grid vertical order violated for {a['id']}->{b['id']}")
            elif orient == "branching":
                for e in fig.get("edges", []):
                    u, v = e.get("from"), e.get("to")
                    if u in node_map and v in node_map:
                        if not (node_map[u]["cx"] < node_map[v]["cx"]):
                            g6_issues.append(f"{fid}: branching edge {u}->{v} does not progress left-to-right")
    add_check("G6", "layout_orientation_preservation", len(g6_issues) == 0, {"issues": g6_issues})

    # G7: SVG XML + PNG binary & visual integrity
    g7_issues: list[str] = []
    g7_meta: dict[str, Any] = {}
    bg_hex = normalize_hex((style.get("canvas") or {}).get("background_hex", "#FFFFFF")) or "#FFFFFF"
    for fig in figures_bp:
        fid = fig["figure_id"]
        aud = svg_audits[fid]
        if not aud.get("valid_xml") or not aud.get("viewBox"):
            g7_issues.append(f"{fid}: invalid SVG XML or missing viewBox")
        png_p = out_dir / f"{fid}.png"
        ok_png, pmeta = check_png_integrity(png_p, bg_hex)
        g7_meta[fid] = pmeta
        if not ok_png:
            g7_issues.append(f"{fid}: PNG check failed ({pmeta.get('error', 'missing')})")
    add_check("G7", "svg_and_png_integrity", len(g7_issues) == 0, {"figures": g7_meta, "issues": g7_issues})

    # G8: Zero drift across series (especially new_addition / replacement vs baseline)
    g8_issues: list[str] = []
    baselines = [f["figure_id"] for f in figures_bp if f.get("series_role", "existing_unify") == "existing_unify"]
    added_or_rep = [f["figure_id"] for f in figures_bp if f.get("series_role") in ("new_addition", "replacement")]
    compare_pairs: list[tuple[str, str]] = []
    if baselines and added_or_rep:
        for b in baselines:
            for a in added_or_rep:
                compare_pairs.append((b, a))
    elif len(figures_bp) >= 2:
        b0 = figures_bp[0]["figure_id"]
        for f in figures_bp[1:]:
            compare_pairs.append((b0, f["figure_id"]))

    for base_id, tgt_id in compare_pairs:
        ba = svg_audits[base_id]
        ta = svg_audits[tgt_id]
        if not ba.get("valid_xml") or not ta.get("valid_xml"):
            g8_issues.append(f"{base_id} vs {tgt_id}: invalid SVG")
            continue
        if ba["canvas_bg"] != ta["canvas_bg"]:
            g8_issues.append(f"canvas_bg drift: {base_id}={ba['canvas_bg']} vs {tgt_id}={ta['canvas_bg']}")
        b_fonts = {ff.split(",")[0].strip().lower() for ff in ba["font_families"]}
        t_fonts = {ff.split(",")[0].strip().lower() for ff in ta["font_families"]}
        if b_fonts != t_fonts:
            g8_issues.append(f"font_family drift: {base_id}={sorted(b_fonts)} vs {tgt_id}={sorted(t_fonts)}")
        if ba["node_stroke_widths"] and ta["node_stroke_widths"]:
            if set(ba["node_stroke_widths"]) != set(ta["node_stroke_widths"]):
                g8_issues.append(
                    f"node stroke-width drift: {base_id}={set(ba['node_stroke_widths'])} vs {tgt_id}={set(ta['node_stroke_widths'])}"
                )
        shared_syms = set(ba["symbols"].keys()) & set(ta["symbols"].keys())
        for sid in sorted(shared_syms):
            if ba["symbols"][sid] != ta["symbols"][sid]:
                g8_issues.append(f"symbol '{sid}' definition drifted between {base_id} and {tgt_id}")
    add_check(
        "G8",
        "incremental_series_zero_drift",
        len(g8_issues) == 0,
        {"compared_pairs": compare_pairs, "issues": g8_issues},
    )

    # G9: Reusable configs + result.json output_contract compliance
    g9_issues: list[str] = []
    if not style_path.is_file() or "palette" not in style or "typography" not in style:
        g9_issues.append("Missing or incomplete reusable style_config.json in output-dir")
    if not assets_path.is_file() or "assets" not in assets_map:
        g9_issues.append("Missing or incomplete reusable asset_mapping.json in output-dir")
    if not manifest_path.is_file() or "figures" not in manifest:
        g9_issues.append("Missing or incomplete series_manifest.json in output-dir")

    if args.require_result_json:
        if not result_path.is_file():
            g9_issues.append("Missing required result.json in output-dir")
        else:
            try:
                res_json = json.loads(result_path.read_text(encoding="utf-8"))
                if not res_json.get("case_id"):
                    g9_issues.append("result.json missing non-empty case_id")
                if isinstance(case_data, dict):
                    expected_cid = case_data.get("case_id") or case_data.get("id")
                    if expected_cid and res_json.get("case_id") != expected_cid:
                        g9_issues.append(
                            f"result.json case_id '{res_json.get('case_id')}' != case.json '{expected_cid}'"
                        )
                    oc = case_data.get("output_contract")
                    if isinstance(oc, dict):
                        req_keys = oc.get("required_fields") if isinstance(oc.get("required_fields"), list) else list(oc.keys())
                        for k in req_keys:
                            if k not in res_json:
                                g9_issues.append(f"result.json missing output_contract key '{k}'")
                    elif isinstance(oc, list):
                        for k in oc:
                            if isinstance(k, str) and k not in res_json:
                                g9_issues.append(f"result.json missing output_contract key '{k}'")
            except Exception as exc:
                g9_issues.append(f"result.json parse error: {exc}")
    add_check("G9", "reusable_configs_and_contract", len(g9_issues) == 0, {"issues": g9_issues})

    # G10: Provenance SHA-256 integrity
    g10_issues: list[str] = []
    if not manifest_path.is_file():
        g10_issues.append("series_manifest.json missing")
    else:
        if style_path.is_file() and manifest.get("style_config_sha256") != sha256_file(style_path):
            g10_issues.append("style_config.json SHA-256 mismatch with series_manifest.json")
        if assets_path.is_file() and manifest.get("asset_mapping_sha256") != sha256_file(assets_path):
            g10_issues.append("asset_mapping.json SHA-256 mismatch with series_manifest.json")
        man_figs = {f["figure_id"]: f for f in manifest.get("figures", []) if "figure_id" in f}
        for fig in figures_bp:
            fid = fig["figure_id"]
            if fid not in man_figs:
                g10_issues.append(f"{fid}: missing from series_manifest.json")
                continue
            mf = man_figs[fid]
            svg_p = out_dir / f"{fid}.svg"
            png_p = out_dir / f"{fid}.png"
            if svg_p.is_file() and mf.get("svg_sha256") != sha256_file(svg_p):
                g10_issues.append(f"{fid}: SVG SHA-256 drifted from series_manifest.json")
            if png_p.is_file() and mf.get("png_sha256") and mf.get("png_sha256") != sha256_file(png_p):
                g10_issues.append(f"{fid}: PNG SHA-256 drifted from series_manifest.json")
    add_check("G10", "provenance_and_reproducibility", len(g10_issues) == 0, {"issues": g10_issues})

    passed = sum(1 for c in checks if c["status"] == "PASS")
    total = len(checks)
    overall = "PASS" if passed == total else "FAIL"

    report = {
        "schema_version": "1.0",
        "overall_status": overall,
        "passed_checks": passed,
        "total_checks": total,
        "figures_audited": [f["figure_id"] for f in figures_bp],
        "checks": checks,
    }

    report_out = Path(args.report_out) if args.report_out else (out_dir / "verification_report.json")
    report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"Series verification: {overall} ({passed}/{total} invariants passed) -> {report_out}")
    for c in checks:
        marker = "PASS" if c["status"] == "PASS" else "FAIL"
        print(f"  [{marker}] {c['id']} {c['name']}")
        if c["status"] == "FAIL":
            for iss in (c["details"].get("issues") or [])[:5]:
                print(f"         - {iss}")

    if args.strict and overall != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
