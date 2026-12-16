# Scientific Figure Series Unification & Asset-Reuse Specification

This reference supplements `SKILL.md` with exact technical rules for unifying
existing figures, adding/replacing figures with zero style drift, preserving
scientific content, and compiling locked prompts for image-generation models.

---

## 1. Visual Style Token Hierarchy (`style_config.json`)

Every visual decision across a figure series must flow from one canonical
`style_config.json` rather than per-figure ad-hoc overrides:

1. **Palette Tokens**:
   - `canvas_bg`: Unified background hex across all figures (e.g., `#FFFFFF`).
   - `role_fills` / `role_strokes`: Semantic fill & stroke pairs per stage/role
     (e.g., `input`, `process`, `analysis`, `output`, `highlight`) using
     colorblind-friendly, low-glare fills paired with high-contrast borders.
   - `text_primary` (`#1F2937` / `#111827`), `text_secondary` (`#4B5563`),
     `arrow_stroke` (`#334155`), `group_box_fill` / `group_box_stroke`.
2. **Typography Tokens**:
   - Single `font_family` across the entire series (e.g., `"DejaVu Sans, Arial, sans-serif"`, prepending an installed CJK font when Chinese text appears).
   - Fixed role sizes: `title_size_px`, `node_label_size_px`, `sublabel_size_px`, `edge_label_size_px`.
3. **Geometry & Stroke Tokens**:
   - Fixed `node_stroke_width_px`, `arrow_stroke_width_px`, `corner_radius_px`,
     `icon_box_px`, `node_width_px`, `node_height_px`, `gap_x_px`, `gap_y_px`,
     and uniform arrowhead `<marker id="series_arrow">`.

---

## 2. Asset-to-Object Mapping & `<defs><symbol>` Reuse (`asset_mapping.json`)

- Register every provided icon/asset once in `asset_mapping.json` with:
  - `asset_id`: Stable canonical key (e.g., `asset_sample`, `asset_reactor`).
  - `object_name`: Scientific entity represented.
  - `source_path`: Exact relative/absolute path to the provided SVG or PNG icon.
  - `source_sha256`: Checksum proving exact reuse of the provided material.
  - `recolor_mode`: `"apply_role_stroke"` | `"preserve_original"` | `"monochrome_accent"`.
- In editable SVGs, embed each SVG asset inside `<defs><symbol id="asset_..." viewBox="...">...</symbol></defs>` and instantiate it via `<use href="#asset_..." x="..." y="..." width="..." height="..."/>` (and for raster PNG icons, embed cleanly via `<image href="data:image/png;base64,..."/>` preserving aspect ratio).
- Never duplicate subtly different hand-drawn variants of the same object across Figure 1, Figure 2, and Figure 3!

---

## 3. Content, Node-Count & Orientation Preservation Contract

For every existing figure being unified (and every specified new/replaced figure):
1. **Exact node count**: `len(actual_nodes) == expected_node_count`. Never merge two distinct scientific stages into one box or split one stage into two unrequested boxes.
2. **Verbatim scientific labels**: Every `required_labels` string must appear intact without typos, dropped units/subscripts, or paraphrased chemical/biological terms.
3. **Layout orientation lock**:
   - `horizontal_ltr`: Stage centers progress monotonically left-to-right ($x_1 < x_2 < \dots < x_n$).
   - `vertical_ttb`: Stage centers progress monotonically top-to-bottom ($y_1 < y_2 < \dots < y_n$).
   - `grid`: Preserves exact declared `(row, col)` matrix coordinates.
   - `branching`: Preserves exact declared `(col, row)` tree/DAG coordinates and edge topology.

---

## 4. Reference-Locked Prompt Specification (Image-Generation Track)

When the runtime container exposes an image-generation model (`environment/resources.yaml`), `scripts/prompt_lock_builder.py` compiles a structured prompt containing five mandatory blocks:
1. **STYLE_LOCK**: Exact hex palette, flat/vector illustration aesthetic, uniform line weight, corner radius, background hex, and font style—conditioned on the confirmed reference figure.
2. **ASSET_LOCK**: Explicit enumeration of each `asset_id`, which provided reference icon image it binds to, its exact occurrence count, and its stage binding.
3. **LAYOUT_LOCK**: Explicit orientation (`left-to-right` / `top-to-bottom` / `grid`), exact node count, and exact directed arrow connections.
4. **TEXT_PRESERVATION_LOCK**: Verbatim quoted list of all scientific labels that must be rendered accurately.
5. **NEGATIVE_CONSTRAINTS**: Explicitly forbid altering node count, rotating orientation, inventing extra icons/labels, introducing unapproved rainbow/neon colors, or mutating scientific terms.
