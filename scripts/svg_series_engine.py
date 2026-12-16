#!/usr/bin/env python3
"""Track A engine: editable SVG figure series composer, legacy SVG unifier, and PNG preview renderer.

Features:
  - Composes multi-figure scientific series (horizontal_ltr, vertical_ttb, grid, branching)
    from reusable style_config.json + asset_mapping.json + series_blueprint.json.
  - Embeds SVG assets once via <defs><symbol id="..."> and reuses them via <use href="#..."/>
    (and PNG assets via base64 <image>), guaranteeing identical object representation across
    all existing, newly added, and replaced figures.
  - Supports incremental `--only-figure <figure_id>` regeneration without modifying other figures
    in series_manifest.json.
  - Supports `mode: "unify_svg"` to normalize messy legacy SVGs to style_config.json tokens while
    strictly preserving original verbatim text, node count, and layout orientation.
  - Automatically renders high-resolution PNG previews using native SVG rasterizers when present
    (cairosvg / resvg / rsvg-convert / inkscape) or a built-in faithful Matplotlib schematic
    renderer fallback (including parsed SVG vector icons!).
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)

HEX_RE = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
STYLE_PROP_RE = re.compile(r"([a-zA-Z_-]+)\s*:\s*([^;]+)")
PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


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
    nh = normalize_hex(hx) or "#000000"
    return int(nh[1:3], 16), int(nh[3:5], 16), int(nh[5:7], 16)


def rgb_luminance(r: int, g: int, b: int) -> float:
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def rgb_saturation(r: int, g: int, b: int) -> float:
    mx, mn = max(r, g, b), min(r, g, b)
    if mx == 0:
        return 0.0
    return (mx - mn) / mx


def color_dist(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    return math.sqrt(
        2.0 * (c1[0] - c2[0]) ** 2
        + 4.0 * (c1[1] - c2[1]) ** 2
        + 3.0 * (c1[2] - c2[2]) ** 2
    )


def has_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (0x4E00 <= code <= 0x9FFF) or (0x3400 <= code <= 0x4DBF) or (0x3000 <= code <= 0x303F):
            return True
    return False


def char_visual_width(ch: str) -> float:
    code = ord(ch)
    if (0x4E00 <= code <= 0x9FFF) or (0x3400 <= code <= 0x4DBF) or (0xFF00 <= code <= 0xFFEF):
        return 1.72
    if ch in "ilI1.,;:'|! ":
        return 0.52
    if ch in "MWmw@#%&":
        return 1.28
    if ch.isupper():
        return 1.12
    return 0.96


def estimate_text_px(text: str, font_size_px: float) -> float:
    return sum(char_visual_width(ch) for ch in text) * font_size_px * 0.58


def wrap_text(text: str, max_px: float, font_size_px: float) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    if estimate_text_px(text, font_size_px) <= max_px:
        return [text]

    lines: list[str] = []
    if has_cjk(text) and " " not in text:
        cur = ""
        for ch in text:
            if cur and estimate_text_px(cur + ch, font_size_px) > max_px:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        if cur:
            lines.append(cur)
        return lines

    words = text.split()
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if cur and estimate_text_px(cand, font_size_px) > max_px:
            lines.append(cur)
            if estimate_text_px(w, font_size_px) > max_px:
                sub = ""
                for ch in w:
                    if sub and estimate_text_px(sub + ch, font_size_px) > max_px:
                        lines.append(sub)
                        sub = ch
                    else:
                        sub += ch
                cur = sub
            else:
                cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def parse_inline_style(style_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in STYLE_PROP_RE.findall(style_str or ""):
        out[k.strip().lower()] = v.strip()
    return out


def resolve_path(rel_or_abs: str, search_dirs: list[Path]) -> Path | None:
    p = Path(rel_or_abs)
    if p.is_absolute() and p.is_file():
        return p
    for d in search_dirs:
        cand = d / rel_or_abs
        if cand.is_file():
            return cand
    return None


def get_font_family_for_figure(style: dict[str, Any], all_texts: list[str]) -> str:
    typo = style.get("typography", {})
    base_ff = typo.get("font_family", "DejaVu Sans, Arial, sans-serif")
    cjk_fb = typo.get("cjk_fallback", "Noto Sans CJK SC")
    if any(has_cjk(t) for t in all_texts) and cjk_fb and cjk_fb not in base_ff:
        return f"{base_ff}, {cjk_fb}"
    return base_ff


def parse_viewbox(vb_str: str | None, fallback_w: float = 64.0, fallback_h: float = 64.0) -> tuple[float, float, float, float]:
    if vb_str:
        parts = re.split(r"[\s,]+", vb_str.strip())
        if len(parts) == 4:
            try:
                return tuple(float(x) for x in parts)  # type: ignore[return-value]
            except ValueError:
                pass
    return (0.0, 0.0, fallback_w, fallback_h)


def parse_float_attr(val: str | None, default: float) -> float:
    if val is None:
        return default
    m = re.search(r"[-+]?(?:\d*\.\d+|\d+)", str(val))
    return float(m.group(0)) if m else default


def clone_symbol_element(
    elem: ET.Element,
    recolor_mode: str,
    canvas_bg_hex: str,
) -> ET.Element:
    tag = strip_ns(elem.tag)
    new_el = ET.Element(f"{{{SVG_NS}}}{tag}")

    inline = parse_inline_style(elem.attrib.get("style", ""))
    attrs = {k: v for k, v in elem.attrib.items() if k != "style"}
    for k, v in inline.items():
        if k not in attrs:
            attrs[k] = v

    for k, v in attrs.items():
        kl = k.lower()
        if recolor_mode != "preserve_original" and kl in ("fill", "stroke"):
            vlow = v.strip().lower()
            if vlow in ("none", "transparent"):
                new_el.set(k, "none")
            elif normalize_hex(v) in ("#FFFFFF", normalize_hex(canvas_bg_hex)):
                new_el.set(k, normalize_hex(canvas_bg_hex) or "#FFFFFF")
            else:
                new_el.set(k, "currentColor")
        else:
            new_el.set(k, v)

    if elem.text and elem.text.strip():
        new_el.text = elem.text
    for child in elem:
        ctag = strip_ns(child.tag)
        if ctag in ("metadata", "title", "desc"):
            continue
        new_el.append(clone_symbol_element(child, recolor_mode, canvas_bg_hex))
    return new_el


def load_svg_asset_symbol(
    asset_id: str,
    asset_path: Path,
    recolor_mode: str,
    canvas_bg_hex: str,
) -> tuple[ET.Element, tuple[float, float, float, float]]:
    tree = ET.parse(asset_path)
    root = tree.getroot()
    w = parse_float_attr(root.attrib.get("width"), 64.0)
    h = parse_float_attr(root.attrib.get("height"), 64.0)
    vb = parse_viewbox(root.attrib.get("viewBox"), w, h)

    sym = ET.Element(
        f"{{{SVG_NS}}}symbol",
        {
            "id": asset_id,
            "viewBox": f"{vb[0]:g} {vb[1]:g} {vb[2]:g} {vb[3]:g}",
            "data-asset-id": asset_id,
            "data-recolor-mode": recolor_mode,
        },
    )
    for child in root:
        ctag = strip_ns(child.tag)
        if ctag in ("defs", "metadata", "title", "desc", "style"):
            continue
        sym.append(clone_symbol_element(child, recolor_mode, canvas_bg_hex))
    return sym, vb


def compute_branching_coords(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    id_list = [n["id"] for n in nodes]
    explicit = all("col" in n and "row" in n for n in nodes)
    if explicit:
        return {n["id"]: (int(n["col"]), int(n["row"])) for n in nodes}

    preds: dict[str, list[str]] = {nid: [] for nid in id_list}
    for e in edges:
        u, v = e.get("from"), e.get("to")
        if u in preds and v in preds:
            preds[v].append(u)

    depth: dict[str, int] = {}
    for nid in id_list:
        depth[nid] = int(next((n["col"] for n in nodes if n["id"] == nid and "col" in n), 0))
    for _ in range(len(id_list)):
        changed = False
        for e in edges:
            u, v = e.get("from"), e.get("to")
            if u in depth and v in depth and depth[v] <= depth[u]:
                depth[v] = depth[u] + 1
                changed = True
        if not changed:
            break

    col_buckets: dict[int, list[str]] = {}
    for n in nodes:
        c = int(n["col"]) if "col" in n else depth[n["id"]]
        col_buckets.setdefault(c, []).append(n["id"])

    coords: dict[str, tuple[int, int]] = {}
    for c, nids in sorted(col_buckets.items()):
        for r_idx, nid in enumerate(nids):
            node_obj = next(n for n in nodes if n["id"] == nid)
            r = int(node_obj["row"]) if "row" in node_obj else r_idx
            coords[nid] = (c, r)
    return coords


def compose_figure(
    fig: dict[str, Any],
    style: dict[str, Any],
    assets_map: dict[str, Any],
    search_dirs: list[Path],
    exceptions: list[dict[str, Any]],
    asset_sha_cache: dict[str, str],
) -> tuple[ET.Element, dict[str, Any]]:
    canvas = style.get("canvas", {})
    typo = style.get("typography", {})
    pal = style.get("palette", {})
    geom = style.get("geometry", {})

    bg_hex = normalize_hex(canvas.get("background_hex", "#FFFFFF")) or "#FFFFFF"
    pad = float(canvas.get("padding_px", 36))
    title_sz = float(typo.get("title_size_px", 16))
    lbl_sz = float(typo.get("node_label_size_px", 12))
    sub_sz = float(typo.get("sublabel_size_px", 10))
    edge_sz = float(typo.get("edge_label_size_px", 10))
    txt_pri = normalize_hex(typo.get("text_primary_hex", "#1F2937")) or "#1F2937"
    txt_sec = normalize_hex(typo.get("text_secondary_hex", "#4B5563")) or "#4B5563"
    arrow_hex = normalize_hex(pal.get("arrow_stroke_hex", "#334155")) or "#334155"
    grp_fill = normalize_hex(pal.get("group_box_fill_hex", "#F8FAFC")) or "#F8FAFC"
    grp_stroke = normalize_hex(pal.get("group_box_stroke_hex", "#CBD5E1")) or "#CBD5E1"
    roles_pal = pal.get("roles", {})
    default_role_pal = roles_pal.get(
        "neutral", {"fill": "#F3F4F6", "stroke": "#4B5563", "icon_tint": "#374151"}
    )

    node_w = float(geom.get("node_width_px", 176))
    base_node_h = float(geom.get("node_height_px", 112))
    rx = float(geom.get("corner_radius_px", 10))
    node_sw = float(geom.get("node_stroke_width_px", 1.8))
    arrow_sw = float(geom.get("arrow_stroke_width_px", 1.8))
    icon_box = float(geom.get("icon_box_px", 36))
    gap_x = float(geom.get("gap_x_px", 56))
    gap_y = float(geom.get("gap_y_px", 48))

    fig_id = fig["figure_id"]
    series_role = fig.get("series_role", "existing_unify")
    orient = fig.get("layout_orientation", "horizontal_ltr")
    title = fig.get("title", "")
    nodes = fig.get("nodes", [])
    edges = fig.get("edges", [])
    groups = fig.get("groups", [])

    all_texts = [title] + [n.get("label", "") for n in nodes] + [n.get("sublabel", "") for n in nodes] + [e.get("label", "") for e in edges] + [g.get("label", "") for g in groups]
    font_family = get_font_family_for_figure(style, all_texts)

    # Pre-wrap node labels and determine uniform node height
    wrapped_labels: dict[str, list[str]] = {}
    wrapped_subs: dict[str, list[str]] = {}
    max_needed_h = base_node_h
    text_max_w = node_w - 22.0
    for n in nodes:
        nid = n["id"]
        l_lines = wrap_text(n.get("label", ""), text_max_w, lbl_sz)
        s_lines = wrap_text(n.get("sublabel", ""), text_max_w, sub_sz) if n.get("sublabel") else []
        wrapped_labels[nid] = l_lines
        wrapped_subs[nid] = s_lines
        needed = 12.0 + icon_box + 12.0 + len(l_lines) * (lbl_sz * 1.32)
        if s_lines:
            needed += 6.0 + len(s_lines) * (sub_sz * 1.32)
        needed += 12.0
        max_needed_h = max(max_needed_h, needed)
    node_h = round(max_needed_h, 1)

    has_groups = bool(groups)
    grp_top_pad = 30.0 if has_groups else 0.0
    grp_side_pad = 18.0 if has_groups else 0.0
    grp_bot_pad = 16.0 if has_groups else 0.0

    title_band = (title_sz * 2.1 + 14.0) if title else 0.0
    content_top = pad + title_band + grp_top_pad

    # Compute node positions (top-left x, y)
    node_pos: dict[str, tuple[float, float]] = {}
    if orient == "horizontal_ltr":
        for idx, n in enumerate(nodes):
            x = pad + grp_side_pad + idx * (node_w + gap_x)
            y = content_top
            node_pos[n["id"]] = (x, y)
    elif orient == "vertical_ttb":
        # Give generous horizontal margin for title & right-side edge labels
        title_min_w = estimate_text_px(title, title_sz) + 2 * pad if title else 0.0
        edge_lbl_extra = max((estimate_text_px(e.get("label", ""), edge_sz) for e in edges), default=0.0)
        canvas_min_inner = max(node_w + 2 * grp_side_pad + edge_lbl_extra + 40.0, title_min_w - 2 * pad, 360.0)
        center_x = pad + canvas_min_inner / 2.0
        for idx, n in enumerate(nodes):
            x = center_x - node_w / 2.0
            y = content_top + idx * (node_h + gap_y)
            node_pos[n["id"]] = (x, y)
    elif orient == "grid":
        cols = int(fig.get("grid_cols", max(1, math.ceil(math.sqrt(max(1, len(nodes)))))))
        for idx, n in enumerate(nodes):
            r = int(n.get("row", idx // cols))
            c = int(n.get("col", idx % cols))
            x = pad + grp_side_pad + c * (node_w + gap_x)
            y = content_top + r * (node_h + gap_y)
            node_pos[n["id"]] = (x, y)
    elif orient == "branching":
        coords = compute_branching_coords(nodes, edges)
        col_rows: dict[int, list[int]] = {}
        for c, r in coords.values():
            col_rows.setdefault(c, []).append(r)
        max_rows = max((max(rs) - min(rs) + 1 for rs in col_rows.values()), default=1)
        total_h = max_rows * node_h + max(0, max_rows - 1) * gap_y
        for n in nodes:
            c, r = coords[n["id"]]
            rs = sorted(set(col_rows[c]))
            col_span = len(rs) * node_h + max(0, len(rs) - 1) * gap_y
            y_offset = (total_h - col_span) / 2.0
            r_pos = rs.index(r)
            x = pad + grp_side_pad + c * (node_w + gap_x)
            y = content_top + y_offset + r_pos * (node_h + gap_y)
            node_pos[n["id"]] = (x, y)
    else:
        for idx, n in enumerate(nodes):
            x = pad + grp_side_pad + idx * (node_w + gap_x)
            y = content_top
            node_pos[n["id"]] = (x, y)

    # Determine canvas bounds cleanly
    if node_pos:
        max_x = max(x + node_w for x, _ in node_pos.values())
        max_y = max(y + node_h for _, y in node_pos.values())
    else:
        max_x = pad + node_w
        max_y = content_top + node_h

    title_w_needed = estimate_text_px(title, title_sz) + 2.0 * pad + 24.0 if title else 0.0
    extra_right = 0.0
    if orient == "vertical_ttb":
        extra_right = max((estimate_text_px(e.get("label", ""), edge_sz) + 24.0 for e in edges), default=0.0)
    canvas_w = round(max(max_x + grp_side_pad + pad, title_w_needed, max_x + extra_right * 0.5 + pad), 1)
    canvas_h = round(max_y + grp_bot_pad + pad, 1)

    # Center horizontally if canvas widened for title
    if node_pos:
        cur_min_x = min(x for x, _ in node_pos.values())
        cur_max_x = max(x + node_w for x, _ in node_pos.values())
        content_w = cur_max_x - cur_min_x
        desired_left = (canvas_w - content_w) / 2.0
        shift_x = desired_left - cur_min_x
        if abs(shift_x) > 1.0:
            node_pos = {nid: (round(x + shift_x, 1), round(y, 1)) for nid, (x, y) in node_pos.items()}

    # Build root SVG
    svg = ET.Element(
        f"{{{SVG_NS}}}svg",
        {
            "width": f"{canvas_w:g}",
            "height": f"{canvas_h:g}",
            "viewBox": f"0 0 {canvas_w:g} {canvas_h:g}",
            "data-figure-id": fig_id,
            "data-series-role": series_role,
            "data-layout-orientation": orient,
            "data-style-name": style.get("style_name", "scientific_series_unified"),
            "data-engine-mode": "compose",
        },
    )

    defs = ET.SubElement(svg, f"{{{SVG_NS}}}defs")
    # Uniform arrowhead marker
    marker = ET.SubElement(
        defs,
        f"{{{SVG_NS}}}marker",
        {
            "id": "series_arrow",
            "viewBox": "0 0 10 10",
            "refX": "8.5",
            "refY": "5",
            "markerWidth": "7",
            "markerHeight": "7",
            "orient": "auto-start-reverse",
        },
    )
    ET.SubElement(
        marker,
        f"{{{SVG_NS}}}path",
        {"d": "M 0 1.2 L 9 5 L 0 8.8 z", "fill": arrow_hex},
    )

    # Load and embed referenced SVG symbols once inside <defs>
    asset_defs = assets_map.get("assets", {})
    loaded_symbols: dict[str, tuple[ET.Element, tuple[float, float, float, float]]] = {}
    png_assets_b64: dict[str, tuple[str, Path]] = {}
    missing_assets: set[str] = set()

    for n in nodes:
        aid = n.get("asset_id")
        if not aid or aid in loaded_symbols or aid in png_assets_b64 or aid in missing_assets:
            continue
        meta = asset_defs.get(aid)
        if not meta:
            missing_assets.add(aid)
            exceptions.append(
                {
                    "code": "missing_asset_mapping",
                    "figure_id": fig_id,
                    "asset_id": aid,
                    "detail": f"asset_id '{aid}' not declared in asset_mapping.json; rendered explicit placeholder.",
                }
            )
            continue
        src_rel = meta.get("source_path", "")
        resolved = resolve_path(src_rel, search_dirs)
        if not resolved:
            missing_assets.add(aid)
            exceptions.append(
                {
                    "code": "missing_asset_file",
                    "figure_id": fig_id,
                    "asset_id": aid,
                    "source_path": src_rel,
                    "detail": f"Asset source file '{src_rel}' not found; rendered explicit placeholder frame.",
                }
            )
            continue

        asset_sha_cache[aid] = sha256_file(resolved)
        atype = (meta.get("asset_type") or resolved.suffix.lstrip(".")).lower()
        recolor_mode = meta.get("recolor_mode", "apply_role_tint")
        if atype == "svg" or resolved.suffix.lower() == ".svg":
            try:
                sym_el, vb = load_svg_asset_symbol(aid, resolved, recolor_mode, bg_hex)
                defs.append(sym_el)
                loaded_symbols[aid] = (sym_el, vb)
            except Exception as exc:
                missing_assets.add(aid)
                exceptions.append(
                    {
                        "code": "corrupted_asset_svg",
                        "figure_id": fig_id,
                        "asset_id": aid,
                        "source_path": str(resolved),
                        "detail": str(exc),
                    }
                )
        elif atype in ("png", "jpg", "jpeg") or resolved.suffix.lower() in (".png", ".jpg", ".jpeg"):
            b64 = base64.b64encode(resolved.read_bytes()).decode("ascii")
            png_assets_b64[aid] = (b64, resolved)
        else:
            missing_assets.add(aid)
            exceptions.append(
                {
                    "code": "unsupported_asset_type",
                    "figure_id": fig_id,
                    "asset_id": aid,
                    "source_path": str(resolved),
                    "detail": f"Unsupported asset extension: {resolved.suffix}",
                }
            )

    # Background rect
    ET.SubElement(
        svg,
        f"{{{SVG_NS}}}rect",
        {
            "id": "canvas_bg",
            "x": "0",
            "y": "0",
            "width": f"{canvas_w:g}",
            "height": f"{canvas_h:g}",
            "fill": bg_hex,
        },
    )

    # Figure title
    if title:
        t_el = ET.SubElement(
            svg,
            f"{{{SVG_NS}}}text",
            {
                "class": "figure-title",
                "x": f"{canvas_w / 2.0:g}",
                "y": f"{pad + title_sz * 0.95:g}",
                "text-anchor": "middle",
                "font-family": font_family,
                "font-size": f"{title_sz:g}",
                "font-weight": "700",
                "fill": txt_pri,
                "data-verbatim-label": title,
            },
        )
        t_el.text = title

    # Optional group boxes (behind edges & nodes)
    render_groups: list[dict[str, Any]] = []
    for grp in groups:
        mids = [nid for nid in grp.get("node_ids", []) if nid in node_pos]
        if not mids:
            continue
        gx1 = min(node_pos[nid][0] for nid in mids) - grp_side_pad
        gy1 = min(node_pos[nid][1] for nid in mids) - grp_top_pad
        gx2 = max(node_pos[nid][0] + node_w for nid in mids) + grp_side_pad
        gy2 = max(node_pos[nid][1] + node_h for nid in mids) + grp_bot_pad
        g_el = ET.SubElement(
            svg,
            f"{{{SVG_NS}}}g",
            {"class": "series-group", "data-group-id": grp.get("id", "")},
        )
        ET.SubElement(
            g_el,
            f"{{{SVG_NS}}}rect",
            {
                "x": f"{gx1:g}",
                "y": f"{gy1:g}",
                "width": f"{gx2 - gx1:g}",
                "height": f"{gy2 - gy1:g}",
                "rx": f"{rx:g}",
                "ry": f"{rx:g}",
                "fill": grp_fill,
                "stroke": grp_stroke,
                "stroke-width": f"{node_sw:g}",
                "stroke-dasharray": "6 4",
            },
        )
        if grp.get("label"):
            gl_el = ET.SubElement(
                g_el,
                f"{{{SVG_NS}}}text",
                {
                    "class": "group-label",
                    "x": f"{gx1 + 12:g}",
                    "y": f"{gy1 + 18:g}",
                    "text-anchor": "start",
                    "font-family": font_family,
                    "font-size": f"{sub_sz:g}",
                    "font-weight": "700",
                    "fill": txt_sec,
                    "data-verbatim-label": grp["label"],
                },
            )
            gl_el.text = grp["label"]
        render_groups.append(
            {
                "x": gx1,
                "y": gy1,
                "w": gx2 - gx1,
                "h": gy2 - gy1,
                "label": grp.get("label", ""),
            }
        )

    # Render directed edges
    render_edges: list[dict[str, Any]] = []
    for e in edges:
        u, v = e.get("from"), e.get("to")
        if u not in node_pos or v not in node_pos:
            continue
        ux, uy = node_pos[u]
        vx, vy = node_pos[v]
        ucx, ucy = ux + node_w / 2.0, uy + node_h / 2.0
        vcx, vcy = vx + node_w / 2.0, vy + node_h / 2.0
        dx, dy = vcx - ucx, vcy - ucy

        if abs(dx) >= abs(dy):
            if dx >= 0:
                x1, y1 = ux + node_w, ucy
                x2, y2 = vx - 3.0, vcy
            else:
                x1, y1 = ux, ucy
                x2, y2 = vx + node_w + 3.0, vcy
            if abs(dy) < 2.0:
                d_str = f"M {x1:g} {y1:g} L {x2:g} {y2:g}"
                ctrl = None
                lx, ly, anchor = (x1 + x2) / 2.0, y1 - 10.0, "middle"
            else:
                mx = (x1 + x2) / 2.0
                d_str = f"M {x1:g} {y1:g} C {mx:g} {y1:g}, {mx:g} {y2:g}, {x2:g} {y2:g}"
                ctrl = (mx, y1, mx, y2)
                lx, ly, anchor = mx, (y1 + y2) / 2.0 - 8.0, "middle"
        else:
            if dy >= 0:
                x1, y1 = ucx, uy + node_h
                x2, y2 = vcx, vy - 3.0
            else:
                x1, y1 = ucx, uy
                x2, y2 = vcx, vy + node_h + 3.0
            if abs(dx) < 2.0:
                d_str = f"M {x1:g} {y1:g} L {x2:g} {y2:g}"
                ctrl = None
                lx, ly, anchor = x1 + 12.0, (y1 + y2) / 2.0 + edge_sz * 0.35, "start"
            else:
                my = (y1 + y2) / 2.0
                d_str = f"M {x1:g} {y1:g} C {x1:g} {my:g}, {x2:g} {my:g}, {x2:g} {y2:g}"
                ctrl = (x1, my, x2, my)
                lx, ly, anchor = (x1 + x2) / 2.0 + 10.0, my, "start"

        eg = ET.SubElement(
            svg,
            f"{{{SVG_NS}}}g",
            {
                "class": "series-edge",
                "data-edge-id": e.get("id", f"{u}_{v}"),
                "data-from": u,
                "data-to": v,
            },
        )
        ET.SubElement(
            eg,
            f"{{{SVG_NS}}}path",
            {
                "d": d_str,
                "fill": "none",
                "stroke": arrow_hex,
                "stroke-width": f"{arrow_sw:g}",
                "marker-end": "url(#series_arrow)",
            },
        )
        elbl = (e.get("label") or "").strip()
        if elbl:
            pill_w = estimate_text_px(elbl, edge_sz) + 10.0
            pill_h = edge_sz + 6.0
            px = lx - pill_w / 2.0 if anchor == "middle" else lx - 4.0
            py = ly - edge_sz * 0.85 - 2.0
            ET.SubElement(
                eg,
                f"{{{SVG_NS}}}rect",
                {
                    "x": f"{px:g}",
                    "y": f"{py:g}",
                    "width": f"{pill_w:g}",
                    "height": f"{pill_h:g}",
                    "rx": "4",
                    "ry": "4",
                    "fill": bg_hex,
                    "stroke": "none",
                },
            )
            et = ET.SubElement(
                eg,
                f"{{{SVG_NS}}}text",
                {
                    "class": "edge-label",
                    "x": f"{lx:g}",
                    "y": f"{ly:g}",
                    "text-anchor": anchor,
                    "font-family": font_family,
                    "font-size": f"{edge_sz:g}",
                    "fill": txt_sec,
                    "data-verbatim-label": elbl,
                },
            )
            et.text = elbl

        render_edges.append(
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "ctrl": ctrl,
                "label": elbl,
                "lx": lx,
                "ly": ly,
                "anchor": anchor,
            }
        )

    # Render nodes
    render_nodes: list[dict[str, Any]] = []
    for n in nodes:
        nid = n["id"]
        nx, ny = node_pos[nid]
        ncx, ncy = round(nx + node_w / 2.0, 2), round(ny + node_h / 2.0, 2)
        role = n.get("role") or asset_defs.get(n.get("asset_id", ""), {}).get("default_role", "neutral")
        rpal = roles_pal.get(role, default_role_pal)
        fill_hex = normalize_hex(rpal.get("fill")) or "#F3F4F6"
        stroke_hex = normalize_hex(rpal.get("stroke")) or "#4B5563"
        tint_hex = normalize_hex(rpal.get("icon_tint") or rpal.get("stroke")) or stroke_hex
        aid = n.get("asset_id", "")

        ng_attrs = {
            "class": "series-node",
            "data-node-id": nid,
            "data-role": role,
            "data-cx": f"{ncx:g}",
            "data-cy": f"{ncy:g}",
        }
        if aid:
            ng_attrs["data-asset-id"] = aid
        ng = ET.SubElement(svg, f"{{{SVG_NS}}}g", ng_attrs)

        ET.SubElement(
            ng,
            f"{{{SVG_NS}}}rect",
            {
                "x": f"{nx:g}",
                "y": f"{ny:g}",
                "width": f"{node_w:g}",
                "height": f"{node_h:g}",
                "rx": f"{rx:g}",
                "ry": f"{rx:g}",
                "fill": fill_hex,
                "stroke": stroke_hex,
                "stroke-width": f"{node_sw:g}",
            },
        )

        ix = nx + (node_w - icon_box) / 2.0
        iy = ny + 12.0
        icon_kind = "none"
        icon_sym_el: ET.Element | None = None
        icon_vb: tuple[float, float, float, float] | None = None
        icon_png_path: Path | None = None

        if aid in loaded_symbols:
            icon_kind = "svg_symbol"
            icon_sym_el, icon_vb = loaded_symbols[aid]
            ET.SubElement(
                ng,
                f"{{{SVG_NS}}}use",
                {
                    "href": f"#{aid}",
                    "x": f"{ix:g}",
                    "y": f"{iy:g}",
                    "width": f"{icon_box:g}",
                    "height": f"{icon_box:g}",
                    "color": tint_hex,
                    "data-asset-id": aid,
                },
            )
        elif aid in png_assets_b64:
            icon_kind = "png_image"
            b64_data, icon_png_path = png_assets_b64[aid]
            mime = "image/jpeg" if icon_png_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
            ET.SubElement(
                ng,
                f"{{{SVG_NS}}}image",
                {
                    "href": f"data:{mime};base64,{b64_data}",
                    "x": f"{ix:g}",
                    "y": f"{iy:g}",
                    "width": f"{icon_box:g}",
                    "height": f"{icon_box:g}",
                    "preserveAspectRatio": "xMidYMid meet",
                    "data-asset-id": aid,
                },
            )
        elif aid:
            icon_kind = "placeholder"
            ET.SubElement(
                ng,
                f"{{{SVG_NS}}}rect",
                {
                    "x": f"{ix:g}",
                    "y": f"{iy:g}",
                    "width": f"{icon_box:g}",
                    "height": f"{icon_box:g}",
                    "rx": "4",
                    "ry": "4",
                    "fill": bg_hex,
                    "stroke": stroke_hex,
                    "stroke-width": f"{node_sw:g}",
                    "stroke-dasharray": "4 3",
                    "data-asset-id": aid,
                    "data-placeholder": "true",
                },
            )
            pt = ET.SubElement(
                ng,
                f"{{{SVG_NS}}}text",
                {
                    "class": "placeholder-label",
                    "x": f"{ix + icon_box / 2.0:g}",
                    "y": f"{iy + icon_box / 2.0 + 3.5:g}",
                    "text-anchor": "middle",
                    "font-family": font_family,
                    "font-size": f"{sub_sz:g}",
                    "fill": txt_sec,
                    "data-placeholder-asset": aid,
                },
            )
            pt.text = "?"

        # Node primary label
        l_lines = wrapped_labels[nid]
        cur_y = iy + icon_box + 12.0 + lbl_sz * 0.85
        if l_lines:
            lt = ET.SubElement(
                ng,
                f"{{{SVG_NS}}}text",
                {
                    "class": "node-label",
                    "x": f"{ncx:g}",
                    "y": f"{cur_y:g}",
                    "text-anchor": "middle",
                    "font-family": font_family,
                    "font-size": f"{lbl_sz:g}",
                    "font-weight": "700",
                    "fill": txt_pri,
                    "data-verbatim-label": n.get("label", ""),
                },
            )
            for li, line_txt in enumerate(l_lines):
                if li == 0:
                    ts = ET.SubElement(lt, f"{{{SVG_NS}}}tspan", {"x": f"{ncx:g}", "dy": "0"})
                else:
                    ts = ET.SubElement(
                        lt, f"{{{SVG_NS}}}tspan", {"x": f"{ncx:g}", "dy": f"{lbl_sz * 1.32:g}"}
                    )
                ts.text = line_txt
            cur_y += (len(l_lines) - 1) * (lbl_sz * 1.32)

        # Node sublabel
        s_lines = wrapped_subs[nid]
        sub_start_y = cur_y + 6.0 + sub_sz * 0.85
        if s_lines:
            st = ET.SubElement(
                ng,
                f"{{{SVG_NS}}}text",
                {
                    "class": "node-sublabel",
                    "x": f"{ncx:g}",
                    "y": f"{sub_start_y:g}",
                    "text-anchor": "middle",
                    "font-family": font_family,
                    "font-size": f"{sub_sz:g}",
                    "fill": txt_sec,
                    "data-verbatim-label": n.get("sublabel", ""),
                },
            )
            for si, s_txt in enumerate(s_lines):
                if si == 0:
                    ts = ET.SubElement(st, f"{{{SVG_NS}}}tspan", {"x": f"{ncx:g}", "dy": "0"})
                else:
                    ts = ET.SubElement(
                        st, f"{{{SVG_NS}}}tspan", {"x": f"{ncx:g}", "dy": f"{sub_sz * 1.32:g}"}
                    )
                ts.text = s_txt

        render_nodes.append(
            {
                "id": nid,
                "x": nx,
                "y": ny,
                "w": node_w,
                "h": node_h,
                "cx": ncx,
                "cy": ncy,
                "rx": rx,
                "fill": fill_hex,
                "stroke": stroke_hex,
                "tint": tint_hex,
                "ix": ix,
                "iy": iy,
                "icon_box": icon_box,
                "icon_kind": icon_kind,
                "icon_sym_el": icon_sym_el,
                "icon_vb": icon_vb,
                "icon_png_path": icon_png_path,
                "label_lines": l_lines,
                "label_y0": iy + icon_box + 12.0 + lbl_sz * 0.85,
                "sub_lines": s_lines,
                "sub_y0": sub_start_y,
            }
        )

    render_model = {
        "mode": "compose",
        "width": canvas_w,
        "height": canvas_h,
        "bg_hex": bg_hex,
        "title": title,
        "title_y": pad + title_sz * 0.95,
        "title_sz": title_sz,
        "lbl_sz": lbl_sz,
        "sub_sz": sub_sz,
        "edge_sz": edge_sz,
        "txt_pri": txt_pri,
        "txt_sec": txt_sec,
        "arrow_hex": arrow_hex,
        "grp_fill": grp_fill,
        "grp_stroke": grp_stroke,
        "node_sw": node_sw,
        "arrow_sw": arrow_sw,
        "rx": rx,
        "has_cjk": any(has_cjk(t) for t in all_texts),
        "groups": render_groups,
        "edges": render_edges,
        "nodes": render_nodes,
    }
    return svg, render_model


def map_legacy_color_to_style(
    orig_hex: str,
    prop: str,
    tag: str,
    style: dict[str, Any],
    explicit_map: dict[str, str],
) -> str:
    nh = normalize_hex(orig_hex)
    if not nh:
        return orig_hex
    if nh in explicit_map:
        return normalize_hex(explicit_map[nh]) or explicit_map[nh]

    canvas = style.get("canvas", {})
    typo = style.get("typography", {})
    pal = style.get("palette", {})
    roles = pal.get("roles", {})

    bg_hex = normalize_hex(canvas.get("background_hex", "#FFFFFF")) or "#FFFFFF"
    txt_pri = normalize_hex(typo.get("text_primary_hex", "#1F2937")) or "#1F2937"
    txt_sec = normalize_hex(typo.get("text_secondary_hex", "#4B5563")) or "#4B5563"
    arrow_hex = normalize_hex(pal.get("arrow_stroke_hex", "#334155")) or "#334155"

    r, g, b = hex_to_rgb(nh)
    lum = rgb_luminance(r, g, b)
    sat = rgb_saturation(r, g, b)

    if tag in ("text", "tspan"):
        return txt_pri if lum < 0.45 else txt_sec
    if tag in ("line", "polyline", "path") and prop == "stroke":
        return arrow_hex
    if lum > 0.94 and sat < 0.08:
        return bg_hex
    if lum < 0.25 and sat < 0.2:
        return arrow_hex if prop == "stroke" else txt_pri

    if prop == "fill":
        candidates = [normalize_hex(spec.get("fill")) for spec in roles.values() if spec.get("fill")]
        candidates = [c for c in candidates if c]
    else:
        candidates = [normalize_hex(spec.get("stroke")) for spec in roles.values() if spec.get("stroke")]
        candidates = [c for c in candidates if c]

    if not candidates:
        return bg_hex if prop == "fill" else arrow_hex
    return min(candidates, key=lambda c: color_dist((r, g, b), hex_to_rgb(c)))


def snap_font_size(orig_sz: float, style: dict[str, Any]) -> float:
    typo = style.get("typography", {})
    tiers = [
        float(typo.get("title_size_px", 16)),
        float(typo.get("node_label_size_px", 12)),
        float(typo.get("sublabel_size_px", 10)),
        float(typo.get("edge_label_size_px", 10)),
    ]
    return min(tiers, key=lambda t: abs(t - orig_sz))


def unify_existing_svg(
    fig: dict[str, Any],
    style: dict[str, Any],
    search_dirs: list[Path],
    exceptions: list[dict[str, Any]],
) -> tuple[ET.Element, dict[str, Any]]:
    src_rel = fig.get("source_svg_path", "")
    src_path = resolve_path(src_rel, search_dirs)
    if not src_path:
        raise FileNotFoundError(f"source_svg_path not found for figure '{fig['figure_id']}': {src_rel}")

    tree = ET.parse(src_path)
    root = tree.getroot()

    canvas = style.get("canvas", {})
    typo = style.get("typography", {})
    pal = style.get("palette", {})
    geom = style.get("geometry", {})
    bg_hex = normalize_hex(canvas.get("background_hex", "#FFFFFF")) or "#FFFFFF"
    node_sw = float(geom.get("node_stroke_width_px", 1.8))
    arrow_sw = float(geom.get("arrow_stroke_width_px", 1.8))
    rx = float(geom.get("corner_radius_px", 10))
    explicit_map = {
        normalize_hex(k) or k: v for k, v in (fig.get("color_map") or {}).items()
    }

    w = parse_float_attr(root.attrib.get("width"), 640.0)
    h = parse_float_attr(root.attrib.get("height"), 260.0)
    vb = parse_viewbox(root.attrib.get("viewBox"), w, h)
    canvas_w, canvas_h = vb[2], vb[3]

    all_texts = [" ".join("".join(el.itertext()).split()) for el in root.iter() if strip_ns(el.tag) == "text"]
    font_family = get_font_family_for_figure(style, all_texts)

    # Rebuild cleanly under canonical SVG namespace
    new_root = ET.Element(
        f"{{{SVG_NS}}}svg",
        {
            "width": f"{canvas_w:g}",
            "height": f"{canvas_h:g}",
            "viewBox": f"{vb[0]:g} {vb[1]:g} {vb[2]:g} {vb[3]:g}",
            "data-figure-id": fig["figure_id"],
            "data-series-role": fig.get("series_role", "existing_unify"),
            "data-layout-orientation": fig.get("layout_orientation", "horizontal_ltr"),
            "data-style-name": style.get("style_name", "scientific_series_unified"),
            "data-engine-mode": "unify_svg",
        },
    )

    ET.SubElement(
        new_root,
        f"{{{SVG_NS}}}rect",
        {
            "id": "canvas_bg",
            "x": f"{vb[0]:g}",
            "y": f"{vb[1]:g}",
            "width": f"{vb[2]:g}",
            "height": f"{vb[3]:g}",
            "fill": bg_hex,
        },
    )

    node_counter = 0
    edge_counter = 0

    def transform_elem(el: ET.Element, inside_defs: bool = False) -> ET.Element | None:
        nonlocal node_counter, edge_counter
        tag = strip_ns(el.tag)
        if tag in ("metadata", "title", "desc", "style"):
            return None

        inline = parse_inline_style(el.attrib.get("style", ""))
        attrs = {k: v for k, v in el.attrib.items() if k != "style"}
        attrs.update(inline)

        # Skip full-canvas legacy background rect (we already inserted clean canvas_bg)
        if tag == "rect" and not inside_defs:
            rw = parse_float_attr(attrs.get("width"), 0.0)
            rh = parse_float_attr(attrs.get("height"), 0.0)
            if rw >= canvas_w * 0.95 and rh >= canvas_h * 0.95:
                return None

        ne = ET.Element(f"{{{SVG_NS}}}{tag}")
        for k, v in attrs.items():
            kl = k.lower()
            if kl in ("fill", "stroke", "color"):
                if v.strip().lower() in ("none", "transparent", "currentcolor"):
                    ne.set(kl, v.strip())
                elif HEX_RE.fullmatch(v.strip()):
                    mapped = map_legacy_color_to_style(v.strip(), kl, tag, style, explicit_map)
                    ne.set(kl, mapped)
                else:
                    # Named CSS colors -> map cleanly
                    named_fallback = (
                        typo.get("text_primary_hex", "#1F2937")
                        if tag in ("text", "tspan")
                        else (pal.get("arrow_stroke_hex", "#334155") if kl == "stroke" else bg_hex)
                    )
                    ne.set(kl, normalize_hex(named_fallback) or "#1F2937")
            elif kl == "font-family":
                ne.set("font-family", font_family)
            elif kl == "font-size":
                orig_sz = parse_float_attr(v, float(typo.get("node_label_size_px", 12)))
                ne.set("font-size", f"{snap_font_size(orig_sz, style):g}")
            elif kl == "stroke-width" and not inside_defs:
                sw = arrow_sw if tag in ("line", "polyline", "path") else node_sw
                ne.set("stroke-width", f"{sw:g}")
            elif kl in ("rx", "ry") and tag == "rect" and not inside_defs:
                ne.set(kl, f"{rx:g}")
            else:
                ne.set(k, v)

        if tag in ("text", "tspan"):
            ne.set("font-family", font_family)
            if "font-size" not in ne.attrib:
                ne.set("font-size", f"{float(typo.get('node_label_size_px', 12)):g}")
            if "fill" not in ne.attrib:
                ne.set("fill", normalize_hex(typo.get("text_primary_hex", "#1F2937")) or "#1F2937")

        if tag == "rect" and not inside_defs:
            ne.set("rx", f"{rx:g}")
            ne.set("ry", f"{rx:g}")
            if "stroke" in ne.attrib and ne.attrib["stroke"].lower() != "none":
                ne.set("stroke-width", f"{node_sw:g}")

        if tag in ("line", "polyline", "path") and not inside_defs:
            if "stroke" in ne.attrib and ne.attrib["stroke"].lower() != "none":
                ne.set("stroke-width", f"{arrow_sw:g}")
                if "data-edge-id" not in ne.attrib:
                    edge_counter += 1
                    ne.set("data-edge-id", f"legacy_e{edge_counter}")

        # Preserve/tag node group coordinates for verification
        if tag == "g" and not inside_defs:
            is_node_g = (
                "data-node-id" in ne.attrib
                or "node" in (ne.attrib.get("class", "").lower())
                or "node" in (ne.attrib.get("id", "").lower())
            )
            if is_node_g:
                if "data-node-id" not in ne.attrib:
                    node_counter += 1
                    ne.set("data-node-id", ne.attrib.get("id", f"legacy_n{node_counter}"))
                # Derive center from first child rect if data-cx/data-cy missing
                if "data-cx" not in ne.attrib or "data-cy" not in ne.attrib:
                    for ch in el:
                        if strip_ns(ch.tag) == "rect":
                            cx = parse_float_attr(ch.attrib.get("x"), 0.0) + parse_float_attr(ch.attrib.get("width"), 0.0) / 2.0
                            cy = parse_float_attr(ch.attrib.get("y"), 0.0) + parse_float_attr(ch.attrib.get("height"), 0.0) / 2.0
                            ne.set("data-cx", f"{cx:g}")
                            ne.set("data-cy", f"{cy:g}")
                            break

        if el.text:
            ne.text = el.text
        if el.tail:
            ne.tail = el.tail

        child_defs = inside_defs or (tag == "defs")
        for ch in el:
            transformed = transform_elem(ch, inside_defs=child_defs)
            if transformed is not None:
                ne.append(transformed)
        return ne

    for child in root:
        t = transform_elem(child, inside_defs=False)
        if t is not None:
            new_root.append(t)

    # If legacy SVG had bare <rect> boxes without <g class="node">, tag non-bg rects
    if not any("data-node-id" in e.attrib for e in new_root.iter()):
        for e in new_root.iter():
            if strip_ns(e.tag) == "rect" and e.attrib.get("id") != "canvas_bg":
                node_counter += 1
                e.set("data-node-id", f"legacy_n{node_counter}")
                cx = parse_float_attr(e.attrib.get("x"), 0.0) + parse_float_attr(e.attrib.get("width"), 0.0) / 2.0
                cy = parse_float_attr(e.attrib.get("y"), 0.0) + parse_float_attr(e.attrib.get("height"), 0.0) / 2.0
                e.set("data-cx", f"{cx:g}")
                e.set("data-cy", f"{cy:g}")

    exceptions.append(
        {
            "code": "legacy_svg_unified",
            "figure_id": fig["figure_id"],
            "source_svg_path": str(src_path),
            "detail": "Normalized legacy inline fills, strokes, fonts, and corner radii to style_config.json while preserving original text and layout.",
        }
    )

    render_model = {
        "mode": "unify_svg",
        "svg_root": new_root,
        "width": canvas_w,
        "height": canvas_h,
        "vb": vb,
        "bg_hex": bg_hex,
        "has_cjk": any(has_cjk(t) for t in all_texts),
    }
    return new_root, render_model


def _svg_path_to_mpl(d_str: str) -> tuple[list[tuple[float, float]], list[int]] | None:
    """Parse common SVG path commands (M/L/H/V/C/Q/Z, absolute & relative) into Matplotlib Path verts/codes."""
    from matplotlib.path import Path as MplPath  # type: ignore

    tokens = PATH_TOKEN_RE.findall(d_str or "")
    if not tokens:
        return None
    verts: list[tuple[float, float]] = []
    codes: list[int] = []
    idx = 0
    cmd = ""
    cx, cy = 0.0, 0.0
    sx, sy = 0.0, 0.0

    def is_cmd(tok: str) -> bool:
        return len(tok) == 1 and tok.isalpha()

    while idx < len(tokens):
        if is_cmd(tokens[idx]):
            cmd = tokens[idx]
            idx += 1
            if cmd in ("Z", "z"):
                verts.append((sx, sy))
                codes.append(MplPath.CLOSEPOLY)
                cx, cy = sx, sy
                continue
        if not cmd:
            break
        try:
            if cmd in ("M", "m"):
                x, y = float(tokens[idx]), float(tokens[idx + 1])
                idx += 2
                if cmd == "m":
                    x, y = cx + x, cy + y
                cx, cy = x, y
                sx, sy = x, y
                verts.append((cx, cy))
                codes.append(MplPath.MOVETO)
                cmd = "L" if cmd == "M" else "l"
            elif cmd in ("L", "l"):
                x, y = float(tokens[idx]), float(tokens[idx + 1])
                idx += 2
                if cmd == "l":
                    x, y = cx + x, cy + y
                cx, cy = x, y
                verts.append((cx, cy))
                codes.append(MplPath.LINETO)
            elif cmd in ("H", "h"):
                x = float(tokens[idx])
                idx += 1
                cx = cx + x if cmd == "h" else x
                verts.append((cx, cy))
                codes.append(MplPath.LINETO)
            elif cmd in ("V", "v"):
                y = float(tokens[idx])
                idx += 1
                cy = cy + y if cmd == "v" else y
                verts.append((cx, cy))
                codes.append(MplPath.LINETO)
            elif cmd in ("C", "c"):
                x1, y1, x2, y2, x, y = (float(tokens[idx + i]) for i in range(6))
                idx += 6
                if cmd == "c":
                    x1, y1 = cx + x1, cy + y1
                    x2, y2 = cx + x2, cy + y2
                    x, y = cx + x, cy + y
                verts.extend([(x1, y1), (x2, y2), (x, y)])
                codes.extend([MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4])
                cx, cy = x, y
            elif cmd in ("Q", "q"):
                x1, y1, x, y = (float(tokens[idx + i]) for i in range(4))
                idx += 4
                if cmd == "q":
                    x1, y1 = cx + x1, cy + y1
                    x, y = cx + x, cy + y
                verts.extend([(x1, y1), (x, y)])
                codes.extend([MplPath.CURVE3, MplPath.CURVE3])
                cx, cy = x, y
            else:
                # Skip unsupported command params safely
                idx += 1
        except (IndexError, ValueError):
            break
    if not verts:
        return None
    return verts, codes


def _draw_svg_primitives_on_ax(
    ax: Any,
    parent_el: ET.Element,
    tx_fn: Any,
    ty_fn: Any,
    sx: float,
    sy: float,
    current_color: str,
    zorder: float = 5.0,
) -> None:
    import matplotlib.patches as patches  # type: ignore
    from matplotlib.path import Path as MplPath  # type: ignore

    for elem in parent_el:
        tag = strip_ns(elem.tag)
        if tag in ("defs", "metadata", "title", "desc", "marker"):
            continue
        if tag == "g":
            _draw_svg_primitives_on_ax(ax, elem, tx_fn, ty_fn, sx, sy, current_color, zorder=zorder)
            continue

        def resolve_col(attr_val: str | None, default_none: bool = True) -> str:
            if not attr_val:
                return "none" if default_none else current_color
            v = attr_val.strip()
            if v.lower() in ("none", "transparent"):
                return "none"
            if v.lower() == "currentcolor":
                return current_color
            return v

        fc = resolve_col(elem.attrib.get("fill"), default_none=True)
        ec = resolve_col(elem.attrib.get("stroke"), default_none=True)
        sw = parse_float_attr(elem.attrib.get("stroke-width"), 1.6) * ((sx + sy) / 2.0)
        lw = max(0.8, sw * 0.72)

        if tag == "rect":
            x = parse_float_attr(elem.attrib.get("x"), 0.0)
            y = parse_float_attr(elem.attrib.get("y"), 0.0)
            w = parse_float_attr(elem.attrib.get("width"), 0.0)
            h = parse_float_attr(elem.attrib.get("height"), 0.0)
            rx = parse_float_attr(elem.attrib.get("rx"), 0.0) * sx
            if rx > 0.5:
                p = patches.FancyBboxPatch(
                    (tx_fn(x), ty_fn(y)),
                    w * sx,
                    h * sy,
                    boxstyle=f"round,pad=0,rounding_size={rx}",
                    facecolor=fc,
                    edgecolor=ec,
                    linewidth=lw if ec != "none" else 0.0,
                    zorder=zorder,
                )
            else:
                p = patches.Rectangle(
                    (tx_fn(x), ty_fn(y)),
                    w * sx,
                    h * sy,
                    facecolor=fc,
                    edgecolor=ec,
                    linewidth=lw if ec != "none" else 0.0,
                    zorder=zorder,
                )
            ax.add_patch(p)
        elif tag == "circle":
            cx = parse_float_attr(elem.attrib.get("cx"), 0.0)
            cy = parse_float_attr(elem.attrib.get("cy"), 0.0)
            r = parse_float_attr(elem.attrib.get("r"), 0.0)
            p = patches.Ellipse(
                (tx_fn(cx), ty_fn(cy)),
                width=2.0 * r * sx,
                height=2.0 * r * sy,
                facecolor=fc,
                edgecolor=ec,
                linewidth=lw if ec != "none" else 0.0,
                zorder=zorder,
            )
            ax.add_patch(p)
        elif tag == "ellipse":
            cx = parse_float_attr(elem.attrib.get("cx"), 0.0)
            cy = parse_float_attr(elem.attrib.get("cy"), 0.0)
            erx = parse_float_attr(elem.attrib.get("rx"), 0.0)
            ery = parse_float_attr(elem.attrib.get("ry"), 0.0)
            p = patches.Ellipse(
                (tx_fn(cx), ty_fn(cy)),
                width=2.0 * erx * sx,
                height=2.0 * ery * sy,
                facecolor=fc,
                edgecolor=ec,
                linewidth=lw if ec != "none" else 0.0,
                zorder=zorder,
            )
            ax.add_patch(p)
        elif tag == "line":
            x1 = parse_float_attr(elem.attrib.get("x1"), 0.0)
            y1 = parse_float_attr(elem.attrib.get("y1"), 0.0)
            x2 = parse_float_attr(elem.attrib.get("x2"), 0.0)
            y2 = parse_float_attr(elem.attrib.get("y2"), 0.0)
            if ec != "none":
                ax.plot(
                    [tx_fn(x1), tx_fn(x2)],
                    [ty_fn(y1), ty_fn(y2)],
                    color=ec,
                    linewidth=lw,
                    solid_capstyle="round",
                    zorder=zorder,
                )
        elif tag in ("polygon", "polyline"):
            pts_raw = re.findall(r"[-+]?(?:\d*\.\d+|\d+)", elem.attrib.get("points", ""))
            pts = [
                (tx_fn(float(pts_raw[i])), ty_fn(float(pts_raw[i + 1])))
                for i in range(0, len(pts_raw) - 1, 2)
            ]
            if len(pts) >= 2:
                if tag == "polygon":
                    p = patches.Polygon(
                        pts,
                        closed=True,
                        facecolor=fc,
                        edgecolor=ec,
                        linewidth=lw if ec != "none" else 0.0,
                        zorder=zorder,
                    )
                    ax.add_patch(p)
                else:
                    xs, ys = zip(*pts)
                    if ec != "none":
                        ax.plot(xs, ys, color=ec, linewidth=lw, solid_capstyle="round", zorder=zorder)
        elif tag == "path":
            parsed = _svg_path_to_mpl(elem.attrib.get("d", ""))
            if parsed:
                verts, codes = parsed
                tverts = [(tx_fn(x), ty_fn(y)) for x, y in verts]
                p = patches.PathPatch(
                    MplPath(tverts, codes),
                    facecolor=fc,
                    edgecolor=ec,
                    linewidth=lw if ec != "none" else 0.0,
                    capstyle="round",
                    joinstyle="round",
                    zorder=zorder,
                )
                ax.add_patch(p)
        elif tag == "text":
            txt = " ".join("".join(elem.itertext()).split())
            if txt:
                x = parse_float_attr(elem.attrib.get("x"), 0.0)
                y = parse_float_attr(elem.attrib.get("y"), 0.0)
                fs = parse_float_attr(elem.attrib.get("font-size"), 12.0) * 0.75
                anchor = elem.attrib.get("text-anchor", "start")
                ha = {"middle": "center", "end": "right"}.get(anchor, "left")
                fw = "bold" if str(elem.attrib.get("font-weight", "")).lower() in ("bold", "700", "600") else "normal"
                col = resolve_col(elem.attrib.get("fill"), default_none=False)
                ax.text(
                    tx_fn(x),
                    ty_fn(y),
                    txt,
                    fontsize=fs,
                    fontweight=fw,
                    color=col,
                    ha=ha,
                    va="baseline",
                    zorder=zorder + 1.0,
                )


def _configure_mpl_fonts(has_cjk_text: bool) -> None:
    import matplotlib  # type: ignore
    from matplotlib import font_manager  # type: ignore

    if has_cjk_text:
        installed = {f.name for f in font_manager.fontManager.ttflist}
        preferred = [
            "Microsoft YaHei",
            "SimHei",
            "Noto Sans CJK SC",
            "WenQuanYi Micro Hei",
            "Source Han Sans SC",
            "PingFang SC",
            "DejaVu Sans",
        ]
        chosen = [f for f in preferred if f in installed] + ["DejaVu Sans"]
        matplotlib.rcParams["font.sans-serif"] = chosen
    else:
        matplotlib.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Helvetica"]
    matplotlib.rcParams["axes.unicode_minus"] = False


def render_png_via_matplotlib(
    render_model: dict[str, Any],
    png_path: Path,
    dpi: int = 300,
) -> str:
    import matplotlib  # type: ignore

    matplotlib.use("Agg")
    import matplotlib.patches as patches  # type: ignore
    import matplotlib.pyplot as plt  # type: ignore
    from matplotlib.path import Path as MplPath  # type: ignore

    _configure_mpl_fonts(bool(render_model.get("has_cjk")))

    w_px = float(render_model["width"])
    h_px = float(render_model["height"])
    px_per_in = 96.0
    fig_w_in = max(2.0, w_px / px_per_in)
    fig_h_in = max(1.6, h_px / px_per_in)

    fig = plt.figure(figsize=(fig_w_in, fig_h_in), dpi=dpi, facecolor=render_model["bg_hex"])
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor=render_model["bg_hex"])

    if render_model["mode"] == "unify_svg":
        vb = render_model["vb"]
        ax.set_xlim(vb[0], vb[0] + vb[2])
        ax.set_ylim(vb[1] + vb[3], vb[1])
        ax.axis("off")
        _draw_svg_primitives_on_ax(
            ax,
            render_model["svg_root"],
            lambda x: x,
            lambda y: y,
            1.0,
            1.0,
            "#1F2937",
            zorder=3.0,
        )
        fig.savefig(png_path, dpi=dpi, facecolor=render_model["bg_hex"])
        plt.close(fig)
        return "matplotlib_fallback"

    ax.set_xlim(0.0, w_px)
    ax.set_ylim(h_px, 0.0)
    ax.axis("off")

    pt_scale = 72.0 / 96.0

    # Title
    if render_model["title"]:
        ax.text(
            w_px / 2.0,
            render_model["title_y"],
            render_model["title"],
            fontsize=render_model["title_sz"] * pt_scale,
            fontweight="bold",
            color=render_model["txt_pri"],
            ha="center",
            va="baseline",
            zorder=8,
        )

    # Groups
    for g in render_model["groups"]:
        gp = patches.FancyBboxPatch(
            (g["x"], g["y"]),
            g["w"],
            g["h"],
            boxstyle=f"round,pad=0,rounding_size={render_model['rx']}",
            facecolor=render_model["grp_fill"],
            edgecolor=render_model["grp_stroke"],
            linewidth=render_model["node_sw"] * pt_scale,
            linestyle=(0, (5, 3)),
            zorder=1,
        )
        ax.add_patch(gp)
        if g["label"]:
            ax.text(
                g["x"] + 12.0,
                g["y"] + 18.0,
                g["label"],
                fontsize=render_model["sub_sz"] * pt_scale,
                fontweight="bold",
                color=render_model["txt_sec"],
                ha="left",
                va="baseline",
                zorder=2,
            )

    # Edges
    for e in render_model["edges"]:
        if e["ctrl"] is None:
            arr = patches.FancyArrowPatch(
                (e["x1"], e["y1"]),
                (e["x2"], e["y2"]),
                arrowstyle="-|>,head_length=6.5,head_width=3.8",
                color=render_model["arrow_hex"],
                linewidth=render_model["arrow_sw"] * pt_scale,
                shrinkA=0,
                shrinkB=0,
                zorder=3,
            )
            ax.add_patch(arr)
        else:
            cx1, cy1, cx2, cy2 = e["ctrl"]
            curve_path = MplPath(
                [(e["x1"], e["y1"]), (cx1, cy1), (cx2, cy2), (e["x2"], e["y2"])],
                [MplPath.MOVETO, MplPath.CURVE4, MplPath.CURVE4, MplPath.CURVE4],
            )
            arr = patches.FancyArrowPatch(
                path=curve_path,
                arrowstyle="-|>,head_length=6.5,head_width=3.8",
                color=render_model["arrow_hex"],
                linewidth=render_model["arrow_sw"] * pt_scale,
                shrinkA=0,
                shrinkB=0,
                zorder=3,
            )
            ax.add_patch(arr)
        if e["label"]:
            ha = {"middle": "center", "start": "left", "end": "right"}.get(e["anchor"], "center")
            ax.text(
                e["lx"],
                e["ly"],
                e["label"],
                fontsize=render_model["edge_sz"] * pt_scale,
                color=render_model["txt_sec"],
                ha=ha,
                va="baseline",
                bbox={"facecolor": render_model["bg_hex"], "edgecolor": "none", "pad": 1.6},
                zorder=6,
            )

    # Nodes
    for nd in render_model["nodes"]:
        box = patches.FancyBboxPatch(
            (nd["x"], nd["y"]),
            nd["w"],
            nd["h"],
            boxstyle=f"round,pad=0,rounding_size={nd['rx']}",
            facecolor=nd["fill"],
            edgecolor=nd["stroke"],
            linewidth=nd["node_sw"] * pt_scale if "node_sw" in nd else render_model["node_sw"] * pt_scale,
            zorder=4,
        )
        ax.add_patch(box)

        if nd["icon_kind"] == "svg_symbol" and nd["icon_sym_el"] is not None and nd["icon_vb"] is not None:
            vbx, vby, vbw, vbh = nd["icon_vb"]
            sx = nd["icon_box"] / max(1e-6, vbw)
            sy = nd["icon_box"] / max(1e-6, vbh)
            _draw_svg_primitives_on_ax(
                ax,
                nd["icon_sym_el"],
                lambda x, _vbx=vbx, _ix=nd["ix"], _sx=sx: _ix + (x - _vbx) * _sx,
                lambda y, _vby=vby, _iy=nd["iy"], _sy=sy: _iy + (y - _vby) * _sy,
                sx,
                sy,
                nd["tint"],
                zorder=6.0,
            )
        elif nd["icon_kind"] == "png_image" and nd["icon_png_path"] is not None:
            try:
                img = plt.imread(str(nd["icon_png_path"]))
                ax.imshow(
                    img,
                    extent=(nd["ix"], nd["ix"] + nd["icon_box"], nd["iy"] + nd["icon_box"], nd["iy"]),
                    zorder=6,
                )
            except Exception:
                pass
        elif nd["icon_kind"] == "placeholder":
            ph = patches.FancyBboxPatch(
                (nd["ix"], nd["iy"]),
                nd["icon_box"],
                nd["icon_box"],
                boxstyle="round,pad=0,rounding_size=4",
                facecolor=render_model["bg_hex"],
                edgecolor=nd["stroke"],
                linewidth=render_model["node_sw"] * pt_scale,
                linestyle=(0, (3, 2)),
                zorder=6,
            )
            ax.add_patch(ph)
            ax.text(
                nd["ix"] + nd["icon_box"] / 2.0,
                nd["iy"] + nd["icon_box"] / 2.0 + 3.5,
                "?",
                fontsize=render_model["sub_sz"] * pt_scale,
                color=render_model["txt_sec"],
                ha="center",
                va="baseline",
                zorder=7,
            )

        for li, ltxt in enumerate(nd["label_lines"]):
            ax.text(
                nd["cx"],
                nd["label_y0"] + li * (render_model["lbl_sz"] * 1.32),
                ltxt,
                fontsize=render_model["lbl_sz"] * pt_scale,
                fontweight="bold",
                color=render_model["txt_pri"],
                ha="center",
                va="baseline",
                zorder=7,
            )
        for si, stxt in enumerate(nd["sub_lines"]):
            ax.text(
                nd["cx"],
                nd["sub_y0"] + si * (render_model["sub_sz"] * 1.32),
                stxt,
                fontsize=render_model["sub_sz"] * pt_scale,
                color=render_model["txt_sec"],
                ha="center",
                va="baseline",
                zorder=7,
            )

    fig.savefig(png_path, dpi=dpi, facecolor=render_model["bg_hex"])
    plt.close(fig)
    return "matplotlib_fallback"


def render_png_preview(
    svg_path: Path,
    png_path: Path,
    render_model: dict[str, Any],
    style: dict[str, Any],
) -> str:
    canvas = style.get("canvas", {})
    scale = float(canvas.get("png_scale", 2.0))
    dpi = int(canvas.get("png_dpi", 300))

    # 1. cairosvg
    if importlib.util.find_spec("cairosvg") is not None:
        try:
            import cairosvg  # type: ignore

            cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), scale=scale)
            return "cairosvg"
        except Exception:
            pass

    # 2. resvg CLI
    if shutil.which("resvg"):
        res = subprocess.run(
            ["resvg", "--zoom", str(scale), str(svg_path), str(png_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and png_path.is_file():
            return "resvg"

    # 3. rsvg-convert CLI
    if shutil.which("rsvg-convert"):
        res = subprocess.run(
            ["rsvg-convert", "-z", str(scale), "-o", str(png_path), str(svg_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and png_path.is_file():
            return "rsvg-convert"

    # 4. inkscape CLI
    if shutil.which("inkscape"):
        res = subprocess.run(
            ["inkscape", str(svg_path), f"--export-dpi={dpi}", f"--export-filename={png_path}"],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and png_path.is_file():
            return "inkscape"

    # 5. Built-in Matplotlib faithful schematic renderer
    if importlib.util.find_spec("matplotlib") is not None:
        return render_png_via_matplotlib(render_model, png_path, dpi=dpi)

    raise RuntimeError(
        "No SVG-to-PNG renderer available (tried cairosvg, resvg, rsvg-convert, inkscape, matplotlib)."
    )


def write_svg_file(svg_root: ET.Element, out_path: Path) -> None:
    try:
        ET.indent(svg_root, space="  ")
    except AttributeError:
        pass
    xml_bytes = ET.tostring(svg_root, encoding="utf-8", xml_declaration=True)
    out_path.write_bytes(xml_bytes + b"\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compose or unify a scientific figure series with reusable style_config.json and asset_mapping.json."
    )
    parser.add_argument("--blueprint", required=True, help="Path to series_blueprint.json")
    parser.add_argument("--style", required=True, help="Path to style_config.json")
    parser.add_argument("--assets", required=True, help="Path to asset_mapping.json")
    parser.add_argument("--out-dir", required=True, help="Output directory for figures and configs")
    parser.add_argument("--work-dir", default=None, help="Working directory (defaults to out-dir)")
    parser.add_argument("--asset-base-dir", default=None, help="Optional base directory to resolve asset paths")
    parser.add_argument(
        "--only-figure",
        default=None,
        help="Incrementally render/replace only this figure_id while keeping existing manifest entries",
    )
    parser.add_argument("--skip-png", action="store_true", help="Skip PNG preview rendering")
    args = parser.parse_args()

    bp_path = Path(args.blueprint)
    style_path = Path(args.style)
    assets_path = Path(args.assets)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
    style = json.loads(style_path.read_text(encoding="utf-8"))
    assets_map = json.loads(assets_path.read_text(encoding="utf-8"))

    search_dirs: list[Path] = []
    if args.asset_base_dir:
        search_dirs.append(Path(args.asset_base_dir))
    search_dirs.extend([assets_path.parent, bp_path.parent, Path.cwd()])

    figures = blueprint.get("figures", [])
    if args.only_figure:
        figures = [f for f in figures if f.get("figure_id") == args.only_figure]
        if not figures:
            print(f"ERROR: figure_id '{args.only_figure}' not found in {bp_path}", file=sys.stderr)
            return 2

    manifest_path = out_dir / "series_manifest.json"
    existing_figs: dict[str, dict[str, Any]] = {}
    if args.only_figure and manifest_path.is_file():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            for entry in prev.get("figures", []):
                if "figure_id" in entry:
                    existing_figs[entry["figure_id"]] = entry
        except Exception:
            pass

    exceptions: list[dict[str, Any]] = []
    asset_sha_cache: dict[str, str] = {}

    for fig in figures:
        fid = fig["figure_id"]
        mode = fig.get("mode", "compose")
        if mode == "unify_svg":
            svg_root, render_model = unify_existing_svg(fig, style, search_dirs, exceptions)
        else:
            svg_root, render_model = compose_figure(
                fig, style, assets_map, search_dirs, exceptions, asset_sha_cache
            )

        svg_path = out_dir / f"{fid}.svg"
        write_svg_file(svg_root, svg_path)
        svg_sha = sha256_file(svg_path)

        png_path = out_dir / f"{fid}.png"
        png_renderer = None
        png_sha = None
        if not args.skip_png:
            png_renderer = render_png_preview(svg_path, png_path, render_model, style)
            png_sha = sha256_file(png_path)
            if png_renderer == "matplotlib_fallback":
                exceptions.append(
                    {
                        "code": "png_fallback_renderer",
                        "figure_id": fid,
                        "detail": "Rendered PNG preview using built-in Matplotlib schematic renderer (native SVG rasterizer unavailable).",
                    }
                )

        existing_figs[fid] = {
            "figure_id": fid,
            "mode": mode,
            "series_role": fig.get("series_role", "existing_unify"),
            "layout_orientation": fig.get("layout_orientation", "horizontal_ltr"),
            "svg_file": svg_path.name,
            "svg_path": str(svg_path.resolve()),
            "svg_sha256": svg_sha,
            "png_file": png_path.name if png_sha else None,
            "png_path": str(png_path.resolve()) if png_sha else None,
            "png_sha256": png_sha,
            "png_renderer": png_renderer,
        }
        print(f"Rendered {fid} [{mode}] -> {svg_path.name}" + (f" + {png_path.name} ({png_renderer})" if png_sha else ""))

    # Populate resolved asset source_sha256 into reusable output configs
    enriched_assets = json.loads(json.dumps(assets_map))
    for aid, meta in enriched_assets.get("assets", {}).items():
        if aid in asset_sha_cache:
            meta["source_sha256"] = asset_sha_cache[aid]
        elif meta.get("source_path") and not meta.get("source_sha256"):
            resolved = resolve_path(meta["source_path"], search_dirs)
            if resolved:
                meta["source_sha256"] = sha256_file(resolved)

    out_style_path = out_dir / "style_config.json"
    out_style_path.write_text(json.dumps(style, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    out_assets_path = out_dir / "asset_mapping.json"
    out_assets_path.write_text(
        json.dumps(enriched_assets, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # Order manifest figures to match blueprint order
    ordered_ids = [f["figure_id"] for f in blueprint.get("figures", []) if f["figure_id"] in existing_figs]
    for fid in existing_figs:
        if fid not in ordered_ids:
            ordered_ids.append(fid)

    manifest = {
        "schema_version": "1.0",
        "series_id": blueprint.get("series_id", "series_main"),
        "style_name": style.get("style_name"),
        "style_config_file": out_style_path.name,
        "style_config_sha256": sha256_file(out_style_path),
        "asset_mapping_file": out_assets_path.name,
        "asset_mapping_sha256": sha256_file(out_assets_path),
        "figure_count": len(ordered_ids),
        "figures": [existing_figs[fid] for fid in ordered_ids],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    exc_path = out_dir / "exceptions.json"
    exc_path.write_text(json.dumps(exceptions, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote manifest: {manifest_path} ({len(ordered_ids)} figures, {len(exceptions)} notes/exceptions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
