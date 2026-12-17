#!/usr/bin/env python3
"""Phase 0 forensic inspector for scientific figure series unification tasks (G01 v2).

Snapshots /input/ read-only into <work-dir>/raw_snapshot/, parses case.json and
environment/resources.yaml, inventories existing figures and icon/object assets,
extracts baseline style tokens (dominant hex palette, background hex, fonts,
stroke widths, dimensions & aspect ratio), and recommends Track A (image-gen
Chain-of-Reference) vs Track B (editable SVG+PNG).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b")
STYLE_PROP_RE = re.compile(r"([a-zA-Z_-]+)\s*:\s*([^;]+)")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_hex(color: str) -> str | None:
    c = color.strip()
    if not c.startswith("#"):
        return None
    if len(c) == 4 and re.fullmatch(r"#[0-9a-fA-F]{3}", c):
        return "#" + "".join(ch * 2 for ch in c[1:]).upper()
    if len(c) == 7 and re.fullmatch(r"#[0-9a-fA-F]{6}", c):
        return c.upper()
    return None


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def parse_inline_style(style_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in STYLE_PROP_RE.findall(style_str or ""):
        out[k.strip().lower()] = v.strip()
    return out


def inspect_svg(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "kind": "svg",
        "valid_xml": False,
        "viewBox": None,
        "width": None,
        "height": None,
        "hex_colors": [],
        "font_families": [],
        "font_sizes": [],
        "stroke_widths": [],
        "text_strings": [],
        "symbol_ids": [],
        "use_hrefs": [],
        "element_counts": {},
    }
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except Exception as exc:
        info["error"] = str(exc)
        return info

    info["valid_xml"] = True
    info["viewBox"] = root.attrib.get("viewBox")
    info["width"] = root.attrib.get("width")
    info["height"] = root.attrib.get("height")

    colors: Counter[str] = Counter()
    fonts: Counter[str] = Counter()
    font_sizes: Counter[str] = Counter()
    stroke_widths: Counter[str] = Counter()
    elem_counts: Counter[str] = Counter()
    texts: list[str] = []
    symbols: list[str] = []
    uses: list[str] = []

    for elem in root.iter():
        tag = strip_ns(elem.tag)
        elem_counts[tag] += 1
        inline = parse_inline_style(elem.attrib.get("style", ""))
        merged = {k.lower(): v for k, v in elem.attrib.items()}
        merged.update(inline)

        for prop in ("fill", "stroke", "stop-color", "color"):
            val = merged.get(prop)
            if val:
                for m in HEX_COLOR_RE.findall(val):
                    nh = normalize_hex(m)
                    if nh:
                        colors[nh] += 1

        if "font-family" in merged:
            fonts[merged["font-family"].strip().strip("'\"")] += 1
        if "font-size" in merged:
            font_sizes[merged["font-size"].strip()] += 1
        if "stroke-width" in merged:
            stroke_widths[merged["stroke-width"].strip()] += 1

        if tag == "text":
            txt = " ".join("".join(elem.itertext()).split())
            if txt:
                texts.append(txt)
        elif tag == "symbol" and "id" in elem.attrib:
            symbols.append(elem.attrib["id"])
        elif tag == "use":
            href = elem.attrib.get("href") or elem.attrib.get("{http://www.w3.org/1999/xlink}href")
            if href:
                uses.append(href)

    info["hex_colors"] = [c for c, _ in colors.most_common(30)]
    info["font_families"] = [f for f, _ in fonts.most_common(20)]
    info["font_sizes"] = [s for s, _ in font_sizes.most_common(20)]
    info["stroke_widths"] = [w for w, _ in stroke_widths.most_common(20)]
    info["text_strings"] = texts[:80]
    info["symbol_ids"] = symbols
    info["use_hrefs"] = uses
    info["element_counts"] = dict(elem_counts)
    return info


def inspect_raster(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {
        "kind": path.suffix.lower().lstrip("."),
        "valid_image": False,
        "width_px": None,
        "height_px": None,
        "aspect_ratio": None,
        "background_hex": None,
        "dominant_colors": [],
    }
    try:
        data = path.read_bytes()
        if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            w, h = struct.unpack(">II", data[16:24])
            info["valid_image"] = True
            info["width_px"] = int(w)
            info["height_px"] = int(h)
            info["aspect_ratio"] = round(w / max(h, 1), 3)
    except Exception as exc:
        info["error"] = str(exc)

    if importlib.util.find_spec("PIL") is not None:
        try:
            from PIL import Image  # type: ignore

            with Image.open(path) as img:
                rgb = img.convert("RGB")
                info["valid_image"] = True
                info["width_px"] = rgb.width
                info["height_px"] = rgb.height
                info["aspect_ratio"] = round(rgb.width / max(rgb.height, 1), 3)
                # Median of 4 corners for robust background estimation
                corners = [
                    rgb.getpixel((0, 0)),
                    rgb.getpixel((max(0, rgb.width - 1), 0)),
                    rgb.getpixel((0, max(0, rgb.height - 1))),
                    rgb.getpixel((max(0, rgb.width - 1), max(0, rgb.height - 1))),
                ]
                med_rgb = tuple(sorted(c[i] for c in corners)[1] for i in range(3))
                info["background_hex"] = "#{:02X}{:02X}{:02X}".format(*med_rgb)
                small = rgb.resize((min(160, rgb.width), min(160, rgb.height)))
                quant = small.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
                palette = quant.getpalette() or []
                counts = quant.getcolors() or []
                counts.sort(reverse=True)
                dom: list[str] = []
                for _cnt, idx in counts[:8]:
                    base = idx * 3
                    if base + 2 < len(palette):
                        hx = "#{:02X}{:02X}{:02X}".format(palette[base], palette[base + 1], palette[base + 2])
                        if hx not in dom:
                            dom.append(hx)
                info["dominant_colors"] = dom
        except Exception as exc:
            info["pil_warning"] = str(exc)
    return info


def detect_capabilities(resources_yaml_path: Path | None) -> dict[str, Any]:
    caps: dict[str, Any] = {
        "svg_rasterizers": {
            "cairosvg": importlib.util.find_spec("cairosvg") is not None,
            "resvg_cli": shutil.which("resvg") is not None,
            "rsvg_convert_cli": shutil.which("rsvg-convert") is not None,
            "inkscape_cli": shutil.which("inkscape") is not None,
            "matplotlib": importlib.util.find_spec("matplotlib") is not None,
            "pillow": importlib.util.find_spec("PIL") is not None,
        },
        "resources_yaml_found": False,
        "resources_yaml_path": None,
        "image_generation_hints": [],
    }
    if resources_yaml_path and resources_yaml_path.is_file():
        caps["resources_yaml_found"] = True
        caps["resources_yaml_path"] = str(resources_yaml_path)
        text = resources_yaml_path.read_text(encoding="utf-8", errors="replace")
        hints: list[str] = []
        for line in text.splitlines():
            low = line.lower()
            if any(
                kw in low
                for kw in (
                    "image", "imagen", "dall", "flux", "sdxl", "diffusion",
                    "seedream", "gemini", "banana", "gpt-image", "edit",
                    "vision", "model", "endpoint", "api",
                )
            ):
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    hints.append(cleaned[:160])
        caps["image_generation_hints"] = hints[:30]
    return caps


def snapshot_input(input_dir: Path, snapshot_dir: Path) -> list[dict[str, Any]]:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for root, dirs, files in os.walk(input_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            src = Path(root) / fname
            rel = src.relative_to(input_dir)
            if src.is_symlink():
                records.append({"rel_path": rel.as_posix(), "skipped_symlink": True})
                continue
            dst = snapshot_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            ext = src.suffix.lower()
            entry: dict[str, Any] = {
                "rel_path": rel.as_posix(),
                "abs_path": str(src.resolve()),
                "size_bytes": src.stat().st_size,
                "sha256": sha256_file(src),
                "ext": ext,
            }
            rel_low = rel.as_posix().lower()
            if any(k in rel_low for k in ("asset", "icon", "material", "symbol", "element", "object")):
                entry["inferred_role"] = "asset_material"
            elif any(k in rel_low for k in ("ref", "style", "template", "baseline")):
                entry["inferred_role"] = "style_reference"
            elif ext in (".svg", ".png", ".jpg", ".jpeg", ".webp"):
                entry["inferred_role"] = "figure_or_image"
            elif ext in (".json", ".yaml", ".yml", ".md", ".txt"):
                entry["inferred_role"] = "metadata_or_spec"
            else:
                entry["inferred_role"] = "other"

            if ext == ".svg":
                entry["details"] = inspect_svg(src)
            elif ext in (".png", ".jpg", ".jpeg", ".webp"):
                entry["details"] = inspect_raster(src)
            records.append(entry)
    return records


def find_resources_yaml(input_dir: Path, explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.is_file() else None
    candidates = [
        input_dir / "environment" / "resources.yaml",
        input_dir.parent / "environment" / "resources.yaml",
        Path("/environment/resources.yaml"),
        Path("/app/environment/resources.yaml"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect scientific figure series case inputs, assets, and style baseline."
    )
    parser.add_argument("--input-dir", required=True, help="Input directory (read-only)")
    parser.add_argument("--work-dir", required=True, help="Working directory for outputs")
    parser.add_argument("--case-json", default=None, help="Path to case.json")
    parser.add_argument("--resources-yaml", default=None, help="Optional resources.yaml path")
    args = parser.parse_args()

    input_dir = Path(args.input_dir)
    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    if not input_dir.is_dir():
        print(f"ERROR: input directory does not exist: {input_dir}", file=sys.stderr)
        return 2

    snapshot_dir = work_dir / "raw_snapshot"
    inventory = snapshot_input(input_dir, snapshot_dir)

    case_path = Path(args.case_json) if args.case_json else (input_dir / "case.json")
    case_summary: dict[str, Any] = {"found": False, "case_id": None, "output_contract": None}
    contract_mentions_svg = False
    if case_path.is_file():
        try:
            case_data = json.loads(case_path.read_text(encoding="utf-8"))
            oc = case_data.get("output_contract") if isinstance(case_data, dict) else None
            contract_mentions_svg = ".svg" in json.dumps(oc or {}, ensure_ascii=False).lower()
            case_summary = {
                "found": True,
                "path": str(case_path),
                "case_id": case_data.get("case_id") or case_data.get("id") if isinstance(case_data, dict) else None,
                "top_level_keys": sorted(case_data.keys()) if isinstance(case_data, dict) else [],
                "output_contract": oc,
                "contract_mentions_svg": contract_mentions_svg,
            }
        except Exception as exc:
            case_summary["error"] = str(exc)

    res_yaml = find_resources_yaml(input_dir, args.resources_yaml)
    capabilities = detect_capabilities(res_yaml)

    agg_colors: Counter[str] = Counter()
    agg_fonts: Counter[str] = Counter()
    agg_strokes: Counter[str] = Counter()
    svg_files: list[str] = []
    raster_files: list[str] = []
    asset_candidates: list[str] = []
    style_references: list[str] = []

    for rec in inventory:
        if rec.get("skipped_symlink"):
            continue
        rel = rec["rel_path"]
        if rec.get("inferred_role") == "asset_material":
            asset_candidates.append(rel)
        elif rec.get("inferred_role") == "style_reference":
            style_references.append(rel)
        details = rec.get("details") or {}
        if rec["ext"] == ".svg":
            svg_files.append(rel)
            for c in details.get("hex_colors", []):
                agg_colors[c] += 1
            for f in details.get("font_families", []):
                agg_fonts[f] += 1
            for w in details.get("stroke_widths", []):
                agg_strokes[w] += 1
        elif rec["ext"] in (".png", ".jpg", ".jpeg", ".webp"):
            raster_files.append(rel)
            for c in details.get("dominant_colors", []):
                agg_colors[c] += 1

    has_image_gen = any(
        any(kw in h.lower() for kw in ("imagen", "dall", "flux", "diffusion", "image_gen", "seedream", "gpt-image", "gemini", "banana", "image"))
        for h in capabilities["image_generation_hints"]
    )
    if has_image_gen and not contract_mentions_svg:
        recommended_track = "track_a_image_gen_chain_of_reference"
    elif has_image_gen and contract_mentions_svg:
        recommended_track = "hybrid_track_a_image_gen_and_track_b_svg"
    else:
        recommended_track = "track_b_svg_plus_png_preview"

    report = {
        "schema_version": "1.1",
        "input_dir": str(input_dir.resolve()),
        "snapshot_dir": str(snapshot_dir.resolve()),
        "file_count": len(inventory),
        "case_summary": case_summary,
        "capabilities": capabilities,
        "recommended_track": recommended_track,
        "summary_counts": {
            "svg_files": len(svg_files),
            "raster_files": len(raster_files),
            "asset_candidates": len(asset_candidates),
            "style_references": len(style_references),
        },
        "asset_candidates": asset_candidates,
        "style_references": style_references,
        "baseline_style_signals": {
            "top_hex_colors": [c for c, _ in agg_colors.most_common(20)],
            "top_font_families": [f for f, _ in agg_fonts.most_common(10)],
            "top_stroke_widths": [w for w, _ in agg_strokes.most_common(10)],
        },
        "files_inventory": inventory,
    }

    report_path = work_dir / "inspection_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote inspection report: {report_path} ({len(inventory)} files, track={recommended_track})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
