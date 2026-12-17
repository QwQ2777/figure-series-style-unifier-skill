#!/usr/bin/env python3
"""Offline 8-case self-test suite for figure-series-style-unifier (G01 v2).

Tests on synthetic data only (outside the submission directory):
  1. Track B end-to-end 4-figure SVG+PNG series + incremental --only-figure add -> 10/10 PASS.
  2. Track B legacy messy SVG normalization (rogue fonts & neon colors eliminated; content/orientation preserved).
  3. Track A 6-block Chain-of-Reference prompt compiler (--reference-figure + --anchor-figure + visual_aesthetic).
  4. Edge cases: missing asset file graceful placeholder + CJK bilingual labels + PNG rendering.
  5. Track B adversarial SVG tamper detection (G2, G3, G4, G5, G8, G10 caught).
  6. Track A --only-figure + --failed-audit + --repair-notes Round-2 surgical repair prompt compilation.
  7. Track A pure raster PNG series verification (--mode auto --require-result-json --strict -> 10/10 PASS with zero SVGs!).
  8. Track A adversarial raster style/background drift catch (dark off-palette added PNG -> G3, G7, G8, G10 FAIL!).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_py(script: Path, args: list[str], expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", str(script), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if expect_ok and proc.returncode != 0:
        raise AssertionError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def main() -> int:
    parser = argparse.ArgumentParser(description="Run offline self-tests for figure-series-style-unifier (G01 v2).")
    parser.add_argument(
        "--keep-demo-dir",
        default=None,
        help="Optional directory outside submission/ to copy rendered synthetic demo PNGs/SVGs for visual inspection.",
    )
    args = parser.parse_args()

    skill_dir = Path(__file__).resolve().parent.parent
    scripts_dir = skill_dir / "scripts"
    example_dir = skill_dir / "examples" / "synthetic_series_case"

    inspect_py = scripts_dir / "inspect_series_case.py"
    engine_py = scripts_dir / "svg_series_engine.py"
    prompt_py = scripts_dir / "prompt_lock_builder.py"
    verify_py = scripts_dir / "verify_series.py"

    with tempfile.TemporaryDirectory(prefix="g01_series_selftest_") as tmp:
        root = Path(tmp)
        in_dir = root / "input"
        work_dir = root / "work"
        out_dir = root / "output"
        shutil.copytree(example_dir, in_dir)

        case_json_path = in_dir / "case.json"
        case_payload = {
            "case_id": "synthetic-g01-case-001",
            "title": "Synthetic 4-figure series unification test",
            "output_contract": {
                "required_fields": [
                    "case_id",
                    "status",
                    "style_config_path",
                    "asset_mapping_path",
                    "series_manifest_path",
                    "figures",
                ]
            },
        }
        case_json_path.write_text(json.dumps(case_payload, indent=2), encoding="utf-8")

        # ------------------------------------------------------------------
        # Test 1: Track B end-to-end 4-figure SVG+PNG + incremental addition
        # ------------------------------------------------------------------
        run_py(
            inspect_py,
            ["--input-dir", str(in_dir), "--work-dir", str(work_dir), "--case-json", str(case_json_path)],
        )
        insp = json.loads((work_dir / "inspection_report.json").read_text(encoding="utf-8"))
        assert insp["case_summary"]["case_id"] == "synthetic-g01-case-001"
        assert insp["summary_counts"]["svg_files"] >= 5

        full_bp = json.loads((in_dir / "series_blueprint.json").read_text(encoding="utf-8"))
        base_bp = {**full_bp, "figures": [f for f in full_bp["figures"] if f["figure_id"] != "fig3_added"]}
        base_bp_path = work_dir / "baseline_blueprint.json"
        base_bp_path.write_text(json.dumps(base_bp, indent=2, ensure_ascii=False), encoding="utf-8")

        run_py(
            engine_py,
            [
                "--blueprint", str(base_bp_path),
                "--style", str(in_dir / "style_config.json"),
                "--assets", str(in_dir / "asset_mapping.json"),
                "--asset-base-dir", str(in_dir),
                "--out-dir", str(out_dir),
                "--work-dir", str(work_dir),
            ],
        )

        run_py(
            engine_py,
            [
                "--blueprint", str(in_dir / "series_blueprint.json"),
                "--style", str(out_dir / "style_config.json"),
                "--assets", str(out_dir / "asset_mapping.json"),
                "--asset-base-dir", str(in_dir),
                "--out-dir", str(out_dir),
                "--work-dir", str(work_dir),
                "--only-figure", "fig3_added",
            ],
        )

        manifest = json.loads((out_dir / "series_manifest.json").read_text(encoding="utf-8"))
        assert manifest["figure_count"] == 4
        result_payload = {
            "case_id": "synthetic-g01-case-001",
            "status": "completed",
            "style_config_path": str(out_dir / "style_config.json"),
            "asset_mapping_path": str(out_dir / "asset_mapping.json"),
            "series_manifest_path": str(out_dir / "series_manifest.json"),
            "figures": manifest["figures"],
        }
        (out_dir / "result.json").write_text(json.dumps(result_payload, indent=2), encoding="utf-8")

        run_py(
            verify_py,
            [
                "--mode", "auto",
                "--output-dir", str(out_dir),
                "--work-dir", str(work_dir),
                "--blueprint", str(in_dir / "series_blueprint.json"),
                "--case-json", str(case_json_path),
                "--require-result-json",
                "--strict",
            ],
        )
        vrep = json.loads((out_dir / "verification_report.json").read_text(encoding="utf-8"))
        assert vrep["audit_mode"] == "svg"
        assert vrep["overall_status"] == "PASS" and vrep["passed_checks"] == 10
        print("[PASS] Test 1: Track B 4-figure SVG+PNG series + incremental --only-figure add (10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 2: Legacy messy SVG normalization assertions
        # ------------------------------------------------------------------
        legacy_svg_txt = (out_dir / "fig4_legacy_unified.svg").read_text(encoding="utf-8")
        for forbidden in ("Comic Sans", "Times New Roman", "#FF00FF", "#00CC00", "#FFCCFF"):
            assert forbidden not in legacy_svg_txt, f"Legacy artifact '{forbidden}' survived unification!"
        for preserved in ("Raw Lysate", "Column Elution", "UV-Vis Quant", "DejaVu Sans"):
            assert preserved in legacy_svg_txt, f"Expected preserved token '{preserved}' missing!"
        print("[PASS] Test 2: Track B legacy messy SVG normalized with zero content/orientation loss")

        # ------------------------------------------------------------------
        # Test 3: Track A 6-block Chain-of-Reference prompt compiler
        # ------------------------------------------------------------------
        custom_style = json.loads((out_dir / "style_config.json").read_text(encoding="utf-8"))
        custom_style["visual_aesthetic"] = "Clean BioRender-style soft-shaded cellular scientific illustration with crisp 1.5px dark outlines."
        custom_style_p = work_dir / "illustrated_style.json"
        custom_style_p.write_text(json.dumps(custom_style, indent=2), encoding="utf-8")

        prompts_out = work_dir / "image_gen_prompts.json"
        run_py(
            prompt_py,
            [
                "--blueprint", str(in_dir / "series_blueprint.json"),
                "--style", str(custom_style_p),
                "--assets", str(out_dir / "asset_mapping.json"),
                "--out", str(prompts_out),
                "--reference-figure", str(out_dir / "fig1_horizontal.png"),
                "--anchor-figure", str(out_dir / "fig1_horizontal.png"),
            ],
        )
        prompts_data = json.loads(prompts_out.read_text(encoding="utf-8"))
        assert prompts_data["figure_count"] == 4
        for fig_p in prompts_data["figures"]:
            for blk in ("STYLE_LOCK", "ASSET_LOCK", "LAYOUT_LOCK", "TEXT_PRESERVATION_LOCK", "CHAIN_OF_REFERENCE_LOCK", "NEGATIVE_CONSTRAINTS"):
                assert blk in fig_p["blocks"] and f"[{blk}]" in fig_p["compiled_prompt"]
            assert "BioRender-style soft-shaded" in fig_p["compiled_prompt"]
        # fig2/fig3/fig4 must carry fig1_horizontal.png as anchor_figure
        fig3_prompt = [f for f in prompts_data["figures"] if f["figure_id"] == "fig3_added"][0]
        assert fig3_prompt["anchor_figure"] == str(out_dir / "fig1_horizontal.png")
        print("[PASS] Test 3: Track A 6-block Chain-of-Reference prompt compiler + custom visual_aesthetic verified")

        if args.keep_demo_dir:
            demo_dst = Path(args.keep_demo_dir)
            if demo_dst.exists():
                shutil.rmtree(demo_dst)
            shutil.copytree(out_dir, demo_dst)
            print(f"Copied rendered synthetic demo outputs to: {demo_dst}")

        # ------------------------------------------------------------------
        # Test 4: Edge cases (missing asset file + CJK bilingual labels)
        # ------------------------------------------------------------------
        edge_out = root / "edge_out"
        edge_assets = json.loads((in_dir / "asset_mapping.json").read_text(encoding="utf-8"))
        edge_assets["assets"]["asset_missing"] = {
            "object_name": "Missing Cryo-EM Icon",
            "source_path": "assets/nonexistent_icon.svg",
            "asset_type": "svg",
            "default_role": "detect",
            "recolor_mode": "apply_role_tint",
        }
        edge_assets_path = work_dir / "edge_assets.json"
        edge_assets_path.write_text(json.dumps(edge_assets, indent=2, ensure_ascii=False), encoding="utf-8")

        edge_bp = {
            "schema_version": "1.0",
            "series_id": "edge_cjk_missing",
            "figures": [
                {
                    "figure_id": "fig_cjk_edge",
                    "mode": "compose",
                    "series_role": "existing_unify",
                    "title": "图 1：中文标签与缺失素材容错测试",
                    "layout_orientation": "horizontal_ltr",
                    "expected_node_count": 2,
                    "expected_edge_count": 1,
                    "required_labels": ["样品前处理模块", "缺失图标占位验证"],
                    "nodes": [
                        {"id": "c1", "label": "样品前处理模块", "sublabel": "PBS 缓冲液", "asset_id": "asset_sample", "role": "input"},
                        {"id": "c2", "label": "缺失图标占位验证", "sublabel": "显式记录异常", "asset_id": "asset_missing", "role": "detect"},
                    ],
                    "edges": [{"id": "ce1", "from": "c1", "to": "c2", "label": "流转"}],
                }
            ],
        }
        edge_bp_path = work_dir / "edge_bp.json"
        edge_bp_path.write_text(json.dumps(edge_bp, indent=2, ensure_ascii=False), encoding="utf-8")

        run_py(
            engine_py,
            [
                "--blueprint", str(edge_bp_path),
                "--style", str(in_dir / "style_config.json"),
                "--assets", str(edge_assets_path),
                "--asset-base-dir", str(in_dir),
                "--out-dir", str(edge_out),
            ],
        )
        edge_excs = json.loads((edge_out / "exceptions.json").read_text(encoding="utf-8"))
        assert any(e.get("code") == "missing_asset_file" for e in edge_excs)
        assert 'data-placeholder="true"' in (edge_out / "fig_cjk_edge.svg").read_text(encoding="utf-8")

        proc_strict = run_py(
            verify_py,
            ["--output-dir", str(edge_out), "--blueprint", str(edge_bp_path), "--strict"],
            expect_ok=False,
        )
        assert proc_strict.returncode != 0
        run_py(
            verify_py,
            ["--output-dir", str(edge_out), "--blueprint", str(edge_bp_path), "--allow-placeholder-assets", "--strict"],
        )
        print("[PASS] Test 4: Missing-asset placeholder logging & CJK bilingual rendering verified")

        # ------------------------------------------------------------------
        # Test 5: Track B adversarial SVG tamper detection
        # ------------------------------------------------------------------
        tamper_out = root / "tamper_out"
        shutil.copytree(out_dir, tamper_out)
        f1 = tamper_out / "fig1_horizontal.svg"
        txt1 = f1.read_text(encoding="utf-8")
        txt1 = txt1.replace("#E8F1FA", "#FF00AA", 1)
        txt1 = txt1.replace("UV-Vis Readout", "Mutated Label")
        txt1 = txt1.replace('data-node-id="n3"', 'data-broken-node="n3"', 1)
        f1.write_text(txt1, encoding="utf-8")

        f3 = tamper_out / "fig3_added.svg"
        f3.write_text(f3.read_text(encoding="utf-8").replace("DejaVu Sans, Arial, sans-serif", "Comic Sans MS"), encoding="utf-8")

        t_proc = run_py(
            verify_py,
            ["--output-dir", str(tamper_out), "--blueprint", str(in_dir / "series_blueprint.json"), "--strict"],
            expect_ok=False,
        )
        assert t_proc.returncode != 0
        trep = json.loads((tamper_out / "verification_report.json").read_text(encoding="utf-8"))
        statuses = {c["id"]: c["status"] for c in trep["checks"]}
        for expected_fail in ("G2", "G3", "G4", "G5", "G8", "G10"):
            assert statuses[expected_fail] == "FAIL", f"Expected {expected_fail} FAIL, got {statuses}"
        print("[PASS] Test 5: Track B adversarial SVG tamper detection caught G2, G3, G4, G5, G8, G10")

        # ------------------------------------------------------------------
        # Test 6: Track A Round-2 targeted repair prompt (--only-figure + --failed-audit + --repair-notes)
        # ------------------------------------------------------------------
        repair_out = work_dir / "repair_prompt_fig3.json"
        run_py(
            prompt_py,
            [
                "--blueprint", str(in_dir / "series_blueprint.json"),
                "--style", str(custom_style_p),
                "--assets", str(out_dir / "asset_mapping.json"),
                "--out", str(repair_out),
                "--reference-figure", str(out_dir / "fig1_horizontal.png"),
                "--anchor-figure", str(out_dir / "fig1_horizontal.png"),
                "--only-figure", "fig3_added",
                "--failed-audit", str(tamper_out / "verification_report.json"),
                "--repair-notes", "Fix font drift on fig3_added to match fig1_horizontal exactly.",
            ],
        )
        rdata = json.loads(repair_out.read_text(encoding="utf-8"))
        assert rdata["figure_count"] == 1
        rf = rdata["figures"][0]
        assert rf["repair_mode"] is True
        assert "[ITERATIVE_REPAIR_PATCH_MODE]" in rf["compiled_prompt"]
        assert "Fix font drift on fig3_added" in rf["compiled_prompt"]
        print("[PASS] Test 6: Track A Round-2 --only-figure + --failed-audit repair prompt verified")

        # ------------------------------------------------------------------
        # Test 7: Track A Pure Raster PNG Series Verification (--mode auto -> raster 10/10 PASS)
        # ------------------------------------------------------------------
        raster_out = root / "raster_only_out"
        raster_out.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_dir / "style_config.json", raster_out / "style_config.json")
        shutil.copy2(out_dir / "asset_mapping.json", raster_out / "asset_mapping.json")

        raster_man_figs = []
        for fig in full_bp["figures"]:
            fid = fig["figure_id"]
            src_png = out_dir / f"{fid}.png"
            dst_png = raster_out / f"{fid}.png"
            shutil.copy2(src_png, dst_png)
            acounts: dict[str, int] = {}
            for n in fig.get("nodes", []):
                if n.get("asset_id"):
                    acounts[n["asset_id"]] = acounts.get(n["asset_id"], 0) + 1
            raster_man_figs.append(
                {
                    "figure_id": fid,
                    "series_role": fig.get("series_role", "existing_unify"),
                    "png_path": str(dst_png),
                    "png_sha256": sha256_file(dst_png),
                    "asset_counts": acounts,
                    "visual_audit": {
                        "typography_unified": True,
                        "labels_verified": True,
                        "node_count_verified": True,
                        "orientation_verified": True,
                    },
                }
            )
        raster_manifest = {
            "schema_version": "1.1",
            "mode": "raster",
            "style_config_sha256": sha256_file(raster_out / "style_config.json"),
            "asset_mapping_sha256": sha256_file(raster_out / "asset_mapping.json"),
            "figure_count": len(raster_man_figs),
            "figures": raster_man_figs,
        }
        (raster_out / "series_manifest.json").write_text(json.dumps(raster_manifest, indent=2), encoding="utf-8")
        raster_res = {
            "case_id": "synthetic-g01-case-001",
            "status": "completed",
            "style_config_path": str(raster_out / "style_config.json"),
            "asset_mapping_path": str(raster_out / "asset_mapping.json"),
            "series_manifest_path": str(raster_out / "series_manifest.json"),
            "figures": raster_man_figs,
        }
        (raster_out / "result.json").write_text(json.dumps(raster_res, indent=2), encoding="utf-8")

        run_py(
            verify_py,
            [
                "--mode", "auto",
                "--output-dir", str(raster_out),
                "--blueprint", str(in_dir / "series_blueprint.json"),
                "--case-json", str(case_json_path),
                "--require-result-json",
                "--strict",
            ],
        )
        rrep = json.loads((raster_out / "verification_report.json").read_text(encoding="utf-8"))
        assert rrep["audit_mode"] == "raster"
        assert rrep["overall_status"] == "PASS" and rrep["passed_checks"] == 10
        print("[PASS] Test 7: Track A pure raster PNG series verification (--mode auto -> raster 10/10 PASS)")

        # ------------------------------------------------------------------
        # Test 8: Track A adversarial raster style/background drift detection
        # ------------------------------------------------------------------
        from PIL import Image, ImageDraw  # type: ignore

        drift_out = root / "raster_drift_out"
        shutil.copytree(raster_out, drift_out)
        # Replace newly added fig3_added.png with a dark neon off-palette image (drifting background & palette!)
        bad_im = Image.new("RGB", (800, 450), (15, 10, 40))
        drw = ImageDraw.Draw(bad_im)
        drw.rectangle([40, 40, 350, 220], fill=(255, 0, 180), outline=(0, 255, 100), width=6)
        drw.rectangle([420, 120, 740, 380], fill=(255, 255, 0), outline=(255, 50, 0), width=6)
        bad_im.save(drift_out / "fig3_added.png", format="PNG")

        d_proc = run_py(
            verify_py,
            ["--mode", "auto", "--output-dir", str(drift_out), "--blueprint", str(in_dir / "series_blueprint.json"), "--strict"],
            expect_ok=False,
        )
        assert d_proc.returncode != 0
        drep = json.loads((drift_out / "verification_report.json").read_text(encoding="utf-8"))
        d_statuses = {c["id"]: c["status"] for c in drep["checks"]}
        for ef in ("G3", "G7", "G8", "G10"):
            assert d_statuses[ef] == "FAIL", f"Expected raster drift to fail {ef}, got {d_statuses}"
        print("[PASS] Test 8: Track A adversarial raster background/palette drift caught (G3, G7, G8, G10 FAIL)")

    print("\nALL 8 G01 SELF-TESTS PASSED SUCCESSFULLY.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
