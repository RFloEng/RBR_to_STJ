"""Write an STJ folder package: root `.usda` (STJ document embedded in `customLayerData["stj"]`, spec §7.8), mesh
layers, variant layers and an extracted `<name>.stj.json` for diffing. Optionally a `.usdz` through STJ's own tool.

The STJ tools (`stj_core`, `stj_usd`, `validate`) are used when found (env STJ_TOOLS, `reference/STJ/tools`, or a
sibling `STJ-Standard-Track-Json/tools`); the embedding itself is the 6-line recipe the spec defines, so a package can
be written without them.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..convert import Options
from ..errors import Rbr2StjError
from ..ir import Stage
from .. import textures
from . import lbs_extras
from . import lbs_visual, stj_doc, usd_mesh
from .stj_doc import slug

FACE_LIMIT_USDA = 50_000


def find_stj_tools() -> Path | None:
    cands = []
    if os.environ.get("STJ_TOOLS"):
        cands.append(Path(os.environ["STJ_TOOLS"]))
    here = Path(__file__).resolve()
    for up in (here.parents[3], here.parents[4] if len(here.parents) > 4 else here.parents[3], Path.cwd()):
        cands += [up.parent / "STJ repo" / "tools", up / "reference" / "STJ" / "tools", up.parent / "STJ-Standard-Track-Json" / "tools"]
    for c in cands:
        if (c / "validate.py").is_file():
            return c
    return None


def merge_diff(base, other):
    """RFC 7396 merge patch that turns `base` into `other`: {} when equal; None marks a deleted key."""
    if not isinstance(base, dict) or not isinstance(other, dict):
        return other
    patch = {}
    for k in base:
        if k not in other:
            patch[k] = None
    for k, v in other.items():
        if k not in base:
            patch[k] = v
        elif base[k] != v:
            patch[k] = merge_diff(base[k], v) if isinstance(base[k], dict) and isinstance(v, dict) else v
    return patch


def embed(doc: dict, layer_path: Path):
    from pxr import Sdf
    layer = Sdf.Layer.FindOrOpen(str(layer_path))
    data = dict(layer.customLayerData or {})
    data["stj"] = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    layer.customLayerData = data
    layer.Save()


@dataclass
class Package:
    folder: Path
    root: Path
    json_path: Path
    files: list[Path] = field(default_factory=list)
    usdz: Path | None = None
    validation: tuple[int, str] | None = None
    blend: tuple[int, str, Path | None] | None = None
    ledger: tuple[Path, int, list[str]] | None = None      # ledger.json, its entries, problems found by the check


def _baked(info: dict) -> dict:
    """`baked` of a classic visual layer: the vertex light, and the game's shadow and specular maps. A material carries
    one map of each (a render chunk names its own), so the entry lists the first and all of them in `_uris`."""
    out = {"vertex_colour": {"primvar": "displayColor", "role": "light"}}
    for key, label, tc in (("shadow_maps", "shadow_map", "st_shadow"), ("specular_maps", "specular_map", "st_specular")):
        uris = info.get(key) or []
        if uris:
            out[label] = {"uri": uris[0], "texcoord": tc,
                          "_uris": uris, "_note": "one map per render chunk: each material names its own (stj:shadowMap / "
                                                  "stj:specularMap); the uri is the first of _uris"}
    return out


def _mesh_ext(opt: Options, faces: int) -> str:
    if opt.mesh_format in ("usda", "usdc"):
        return opt.mesh_format
    return "usda" if faces <= FACE_LIMIT_USDA else "usdc"


def _same(a: Stage, b: Stage, *exts: str) -> bool:
    return all(a.file_hashes.get(k) is not None and a.file_hashes.get(k) == b.file_hashes.get(k) for k in exts)


def _stem(name: str) -> str:
    return name.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()


def _chosen_sky(stage: Stage, fname: str, items):
    """Names of the dome meshes the first weather selects (`CloudName` for Clouds.lbs, `SkyboxName` for skyboxes.lbs),
    or None to show everything when no weather names one."""
    if not stage.weathers:
        return None
    key = "cloudname" if fname.lower().startswith("clouds") else "skyboxname"
    want = next((v for k, v in stage.weathers[0].settings.items() if k.lower() == key), None)
    if not want:
        return None
    stems = {_stem(i.name) for i in items}
    w = want.lower()
    best = max((s for s in stems if w == s or w.startswith(s)), key=len, default=None)
    return {best} if best else None


_VEG = (("tree", re.compile(r"vege|tree|arbol|birch|pine|oak|encina|eucal|poplar|palm", re.I)),
        ("bush", re.compile(r"bush|arbust|shrub|hedge", re.I)),
        ("grass", re.compile(r"grass|hierba|pasto|cesped|weed|fern|flower", re.I)))


def _first_material(item) -> str:
    names = item["mesh"].material_names
    return names[0] if names else ""


def _vegetation_class(item, track) -> str | None:
    """STJ prototype class (tree / bush / grass) from the material and texture names of a BTB object, or None.
    Names are all BTB carries: there is no vegetation flag in the format."""
    name = _first_material(item)
    if not name:
        return None
    sec = track.materials.get(name.lower()) if track is not None else None
    text = f"{name} {getattr(sec, 'diffuse', '') or ''}"
    for cls, rx in _VEG:
        if rx.search(text):
            return cls
    return None


def _asset_manifest(folder: Path, rels: list[str], stage: Stage) -> list[dict]:
    """`assets[]` (spec 5.3): every texture copied into the package, with its hash and the licence it came with."""
    import hashlib
    src = "Richard Burns Rally / RallySimFans stage content" if stage.kind == "rbr-classic" else "BTB track archive"
    out = []
    for rel in rels:
        f = folder / rel
        if not f.is_file():
            continue
        out.append({"id": stj_doc.slug(Path(rel).stem, "texture"), "uri": rel, "role": "texture",
                    "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                    "licence": {"redistributable": False, "notes": "Copied unchanged from content the user owns; not for redistribution."},
                    "source": src})
    seen: dict = {}
    for a in out:                              # ids must be unique
        n = seen[a["id"]] = seen.get(a["id"], 0) + 1
        if n > 1:
            a["id"] = f"{a['id']}_{n}"
    return out


def _split_vegetation(items: list, track):
    """(vegetation [(item, class)], other [(item, None or class)]) of BTB visual items."""
    veg, rest = [], []
    for it in items:
        cls = _vegetation_class(it, track)
        many = len(it["matrices"]) > 1 or it.get("instancer")
        (veg if cls and many else rest).append((it, cls))
    return veg, rest


def _vegetation_entries(veg: list, objs: dict, mesh_id: str) -> list[dict]:
    return [{"class": cls, "name": it["object"].file, "index": it["object"].index, "material": _first_material(it),
             "mesh_ref": mesh_id, **objs[it["object"].index]}
            for it, cls in veg if it["object"].index in objs]


def _prop_ids(props: list) -> dict:
    """{prototype id: Prop}; ids are derived exactly as stj_doc.prototypes_and_instances does."""
    out: dict = {}
    for i, p in enumerate(props):
        b0 = slug(p.name.rsplit(".", 1)[0] if "." in p.name else p.name, f"prop_{i}")
        pid, k = b0, 2
        while pid in out:
            pid, k = f"{b0}_{k}", k + 1
        out[pid] = p
    return out


def _write_layout_meshes(stage: Stage, folder: Path, stem: str, opt: Options):
    """The mesh layers of a two-direction BTB package: `<kind>` for what both directions share, `<kind>_forward` for the
    default layout's own and `<kind>_reverse` (`layout_only`) for the reverse layout's."""
    merge = stage.merge
    rev = merge.reverse
    mesh_files: dict = {"collisions": [], "extra": [], "vegetation": []}
    written: list[Path] = []
    ids: dict[str, list[str]] = {"common": [], "forward": [], "reverse": []}
    inactive: set[str] = set()
    exporters = {}
    if stage.texture_source is not None and opt.textures:
        exporters["forward"] = textures.TextureExporter(stage.texture_source, folder / "textures")
        exporters["reverse"] = textures.TextureExporter(rev.texture_source, folder / "textures")
        exporters["reverse"]._names = exporters["forward"]._names       # one folder: the same bytes share a file
        exporters["common"] = exporters["forward"]

    def name(kind, side):
        return kind if side == "common" else f"{kind}_{side}"

    def add(side, mid, rel):
        ids[side].append(mid)
        written.append(folder / rel)
        if side == "reverse":
            inactive.add(rel)

    def only(side):
        return {"layout_only": True} if side == "reverse" else {}

    for side in ids:
        mesh = merge.collision.get(side)
        if mesh is None:
            continue
        mid = name("collision", side)
        rel = f"meshes/{stem}_{mid}.{_mesh_ext(opt, len(mesh.faces))}"
        used = usd_mesh.write_collision(folder / rel, mesh)
        mesh_files["collisions"].append((mid, rel, used, mesh, side == "reverse"))
        add(side, mid, rel)

    for side in ids:
        source = rev if side == "reverse" else stage
        veg, rest = _split_vegetation(merge.visual.get(side, []), source.btb_track)
        for kind, part in (("visual", rest), ("vegetation", veg)):
            if not part:
                continue
            mid = name(kind, side)
            rel = f"meshes/{stem}_{mid}.usda"
            info = usd_mesh.write_visual(folder / rel, [i for i, _c in part], source.btb_track, source.shift,
                                         exporters.get(side))
            objs = info.pop("objects")
            stage.diagnostics[mid] = info
            mesh_files["extra"].append({"id": mid, "uri": rel, "roles": ["visual"], **only(side)})
            add(side, mid, rel)
            if kind == "vegetation":
                mesh_files["vegetation"] += _vegetation_entries(part, objs, mid)

    if merge.box_protos:
        protos = [replace(p, transforms=[]) for p in merge.box_protos]
        rel = f"meshes/{stem}_props.usda"
        by_id = _prop_ids(protos)
        mesh_files["props"] = (rel, usd_mesh.write_props(folder / rel, by_id))
        mesh_files["box_props"] = protos
        add("common", "props", rel)
        anchors: dict = {"common": None}
        for side in ("forward", "reverse"):
            used = {i for i, s, _rows, _raw in merge.box_sets if s == side}
            if not used:
                continue
            if ids[side]:                      # `with_mesh`: these placements exist when the side's own meshes do
                anchors[side] = ids[side][0]
                continue
            mid = name("props", side)          # the direction differs in box placements only: a layer to hang them on
            rel = f"meshes/{stem}_{mid}.usda"
            usd_mesh.write_props(folder / rel, {k: v for n, (k, v) in enumerate(by_id.items()) if n in used})
            mesh_files["extra"].append({"id": mid, "uri": rel, "roles": ["collision"], **only(side)})
            add(side, mid, rel)
            anchors[side] = mid
        mesh_files["box_sets"] = [(i, anchors[s], rows, raw) for i, s, rows, raw in merge.box_sets]

    if exporters:
        fwd, back = exporters["forward"], exporters["reverse"]
        done = {v[0] for e in (fwd, back) for v in e.done.values() if v}
        if done:
            stage.diagnostics["textures"] = fwd.summary()
            stage.x_rbr["texture_files"] = {k: v[0] for k, v in fwd.done.items() if v}
            mesh_files["assets"] = _asset_manifest(folder, sorted(done), stage)
        base_files = stage.x_rbr.get("texture_files", {})
        other = {k: v[0] for k, v in back.done.items() if v and base_files.get(k) != v[0]}
        mesh_files["reverse_x"] = {"texture_files": other} if other else {}
        if back.failed:
            stage.diagnostics["textures_reverse"] = back.summary()
    mesh_files["reverse_include"] = ids["common"] + ids["reverse"]
    mesh_files["inactive"] = inactive
    return mesh_files, written


def _write_extras(stage: Stage, folder: Path, stem: str, opt: Options, exporter, mesh_files: dict, written: list,
                  side: str = "") -> list[str]:
    """The classic `.lbs` parts that are not the stage geometry (lanes, sky, reflection, water faces) and the global sky
    files. `side="reverse"`: the reverse stage's own parts of a two-direction package: `layout_only` meshes with a
    `_reverse` id (its sky files, wind, animated objects and water body are the forward stage's). Returns the mesh ids."""
    made: list[str] = []
    suffix = f"_{side}" if side else ""
    flag = {"layout_only": True} if side == "reverse" else {}
    if stage.lbs_extras:
        groups = [("visual_extras", {"lanes", "interactive", "clouds"}, {}),
                  ("visual_sky_dome", {"sky"}, {}),
                  ("visual_reflection", {"reflection"}, {"reflective": True}),
                  ("visual_water", {"water"}, {})]
        for mid, names, flags in groups:
            items = [i for i in stage.lbs_extras if i.group in names]
            if not items:
                continue
            rel = f"meshes/{stem}_{mid.split('visual_')[-1] if mid != 'visual_extras' else 'extras'}{suffix}.{_mesh_ext(opt, sum(len(i.indices) // 3 for i in items))}"
            info = lbs_extras.write_extras(folder / rel, items, stage.texture_requests, stage.shift, exporter)
            paths = info.pop("placement_paths", {})
            mid = mid + suffix
            stage.diagnostics.setdefault("visual_extras", {})[mid] = info
            mesh_files.setdefault("extra", []).append({"id": mid, "uri": rel, "roles": ["visual"], **flags, **flag})
            written.append(folder / rel)
            made.append(mid)
            if side == "reverse":
                continue
            if mid == "visual_extras":
                mesh_files["interactive_paths"] = paths
                if info.get("wind"):
                    mesh_files["wind"] = {**info["wind"], "mesh_ref": mid}
            if mid == "visual_water":
                mesh_files["visual_water"] = mid
    for fname, tex, items in ([] if side == "reverse" else stage.sky_files):
        rel = f"meshes/{stem}_{fname.rsplit('.', 1)[0].lower()}.{_mesh_ext(opt, sum(len(i.indices) // 3 for i in items))}"
        sky_exp = (textures.TextureExporter(stage.texture_source, folder / 'textures')
                   if exporter is not None else None)
        if sky_exp is not None:
            sky_exp.done, sky_exp._names = exporter.done, exporter._names      # one shared texture folder and cache
            sky_exp.failed = exporter.failed
            sky_exp.report_borrowed = False
        chosen = _chosen_sky(stage, fname, items)
        stage.diagnostics.setdefault("sky_files", {})[fname] = lbs_extras.write_extras(
            folder / rel, items, tex, (0.0, 0.0), sky_exp,
            visible=lambda it, c=chosen: c is None or _stem(it.name) in c)
        mesh_files.setdefault("extra", []).append({"id": rel.rsplit('/', 1)[-1].rsplit('.', 1)[0], "uri": rel,
                                                    "roles": ["visual"]})
        written.append(folder / rel)
        made.append(rel.rsplit('/', 1)[-1].rsplit('.', 1)[0])
    return made


def _write_classic_layout_meshes(stage: Stage, folder: Path, stem: str, opt: Options):
    """The mesh layers of a two-direction classic package: `<kind>` for what both directions share, `<kind>_forward` for the
    default layout's own and `<kind>_reverse` (`layout_only`) for the reverse layout's. Lanes, sky and water faces are the
    forward stage's (see convert.classic_layouts)."""
    merge = stage.merge
    rev = merge.reverse
    mesh_files: dict = {"collisions": [], "extra": []}
    written: list[Path] = []
    ids: dict[str, list[str]] = {"common": [], "forward": [], "reverse": []}
    inactive: set[str] = set()
    exporters = {}
    if stage.texture_source is not None and opt.textures:
        exporters["forward"] = textures.TextureExporter(stage.texture_source, folder / "textures")
        exporters["forward"]._names = stage.texture_names
        exporters["common"] = exporters["forward"]
        if rev.texture_source is not None:
            exporters["reverse"] = textures.TextureExporter(rev.texture_source, folder / "textures")
            exporters["reverse"]._names = exporters["forward"]._names       # one folder: the same bytes share a file

    def name(kind, side):
        return kind if side == "common" else f"{kind}_{side}"

    def add(side, mid, rel):
        ids[side].append(mid)
        written.append(folder / rel)
        if side == "reverse":
            inactive.add(rel)

    def only(side):
        return {"layout_only": True} if side == "reverse" else {}

    for side in ids:
        mesh = merge.collision.get(side)
        if mesh is None:
            continue
        mid = name("collision", side)
        rel = f"meshes/{stem}_{mid}.{_mesh_ext(opt, len(mesh.faces))}"
        used = usd_mesh.write_collision(folder / rel, mesh)
        mesh_files["collisions"].append((mid, rel, used, mesh, side == "reverse"))
        add(side, mid, rel)

    for side in ids:
        blocks = merge.lbs.get(side)
        if not blocks:
            continue
        source = rev if side == "reverse" else stage
        exporter = exporters.get(side)
        tris = sum(c.triangles for b in blocks for c in b.chunks if c.draw_list != 3)
        kw = dict(shadow_requests=source.shadow_requests, specular_requests=source.specular_requests)
        mid = name("visual", side)
        rel = f"meshes/{stem}_{mid}.{_mesh_ext(opt, tris)}"
        info = lbs_visual.write_lbs_visual(folder / rel, blocks, source.texture_requests, stage.shift, exporter, **kw)
        stage.diagnostics[mid] = info
        mesh_files["extra"].append({"id": mid, "uri": rel, "roles": ["visual"], **only(side), "baked": _baked(info)})
        add(side, mid, rel)
        far_tris = sum(c.triangles for b in blocks for c in b.chunks if c.draw_list == 3)
        if far_tris:
            lid = name("visual_lod1", side)
            rel = f"meshes/{stem}_{lid}.{_mesh_ext(opt, far_tris)}"
            far = lbs_visual.write_lbs_visual(folder / rel, blocks, source.texture_requests, stage.shift, exporter,
                                              far=True, **kw)
            stage.diagnostics[lid] = far
            mesh_files["extra"].append({
                "id": lid, "uri": rel, "roles": ["lod"], **only(side),
                "lod": {"of": mid, "level": 1, "switch_distance": 600.0,
                        "_est": True, "_note": "RBR draw list 3 (far); the switch distance is the ~600 m the game's "
                                               "renderer is documented to use, not a stored value"},
                "baked": _baked(far)})
            add(side, lid, rel)

    if merge.box_protos:
        protos = [replace(p, transforms=[]) for p in merge.box_protos]
        rel = f"meshes/{stem}_props.usda"
        by_id = _prop_ids(protos)
        mesh_files["props"] = (rel, usd_mesh.write_props(folder / rel, by_id))
        mesh_files["box_props"] = protos
        add("common", "props", rel)
        anchors: dict = {"common": None}
        for side in ("forward", "reverse"):
            used = {i for i, s, _rows, _raw in merge.box_sets if s == side}
            if not used:
                continue
            if ids[side]:                      # `with_mesh`: these placements exist when the side's own meshes do
                anchors[side] = ids[side][0]
                continue
            mid = name("props", side)          # the direction differs in prop placements only: a layer to hang them on
            rel = f"meshes/{stem}_{mid}.usda"
            usd_mesh.write_props(folder / rel, {k: v for n, (k, v) in enumerate(by_id.items()) if n in used})
            mesh_files["extra"].append({"id": mid, "uri": rel, "roles": ["collision"], **only(side)})
            add(side, mid, rel)
            anchors[side] = mid
        mesh_files["box_sets"] = [(i, anchors[s], rows, raw) for i, s, rows, raw in merge.box_sets]

    for mid in _write_extras(stage, folder, stem, opt, exporters.get("forward"), mesh_files, written):
        # the forward lanes, sky dome and water faces belong to the default layout; the global sky files are shared
        ids["forward" if mid.startswith("visual_") else "common"].append(mid)
    before = len(written)
    ids["reverse"] += _write_extras(rev, folder, stem, opt, exporters.get("reverse"), mesh_files, written, side="reverse")
    inactive.update(str(w.relative_to(folder)).replace("\\", "/") for w in written[before:])
    if exporters:
        fwd = exporters["forward"]
        back = exporters.get("reverse")
        done = {v[0] for e in (fwd, back) if e for v in e.done.values() if v}
        if done:
            stage.diagnostics["textures"] = fwd.summary()
            stage.x_rbr["texture_files"] = {k: v[0] for k, v in fwd.done.items() if v}
            mesh_files["assets"] = _asset_manifest(folder, sorted(done), stage)
        base_files = stage.x_rbr.get("texture_files", {})
        other = {k: v[0] for k, v in back.done.items() if v and base_files.get(k) != v[0]} if back else {}
        mesh_files["reverse_x"] = {"texture_files": other} if other else {}
        if back and back.failed:
            stage.diagnostics["textures_reverse"] = back.summary()
    mesh_files["reverse_include"] = ids["common"] + ids["reverse"]
    mesh_files["inactive"] = inactive
    return mesh_files, written


def _write_meshes(stage: Stage, folder: Path, stem: str, opt: Options, base: tuple[Stage, dict] | None = None,
                  names: dict | None = None):
    """Write the stage's mesh layers (reusing the base stage's when the source files are byte-identical, which
    answers PLAN open question 7 per stage); returns (`mesh_files` for build_document, layers written)."""
    if stage.merge is not None:
        return (_write_classic_layout_meshes if stage.kind == "rbr-classic" else _write_layout_meshes)(stage, folder, stem, opt)
    if base and base[0].merge is not None:
        # the base is a two-direction package and this variant has the same files: it shares the package's meshes
        stage.x_rbr["texture_files"] = base[0].x_rbr.get("texture_files", {})
        return {k: base[1][k] for k in base[1] if k not in ("inactive", "reverse_include", "reverse_x")}, []
    mesh_files: dict = {}
    written: list[Path] = []
    exporter = (textures.TextureExporter(stage.texture_source, folder / 'textures')
                if stage.texture_source is not None and opt.textures else None)
    if exporter is not None:                       # a variant's textures never overwrite a file of another source
        exporter._names = names if names is not None else stage.texture_names
    if stage.collision is not None:
        if base and _same(stage, base[0], "col", "mat") and "collision" in base[1]:
            mesh_files["collision"] = base[1]["collision"]
        else:
            ext = _mesh_ext(opt, len(stage.collision.faces))
            rel = f"meshes/{stem}_collision.{ext}"
            names = usd_mesh.write_collision(folder / rel, stage.collision)
            mesh_files["collision"] = (rel, names)
            written.append(folder / rel)
    if stage.props:
        if base and _same(stage, base[0], "trk") and "props" in base[1]:
            mesh_files["props"] = base[1]["props"]
        else:
            rel = f"meshes/{stem}_props.usda"
            prims = usd_mesh.write_props(folder / rel, _prop_ids(stage.props))
            mesh_files["props"] = (rel, prims)
            written.append(folder / rel)
    if stage.visual:
        veg, rest = _split_vegetation(stage.visual, stage.btb_track)
        rel = f"meshes/{stem}_visual.usda"
        info = usd_mesh.write_visual(folder / rel, [i for i, _c in rest], stage.btb_track, stage.shift, exporter)
        info.pop("objects", None)
        stage.diagnostics["visual"] = info
        mesh_files.setdefault("extra", []).append({"id": "visual", "uri": rel, "roles": ["visual"]})
        written.append(folder / rel)
        if veg:
            rel = f"meshes/{stem}_vegetation.usda"
            vinfo = usd_mesh.write_visual(folder / rel, [i for i, _c in veg], stage.btb_track, stage.shift, exporter)
            objs = vinfo.pop("objects")
            stage.diagnostics["vegetation"] = vinfo
            mesh_files.setdefault("extra", []).append({"id": "vegetation", "uri": rel, "roles": ["visual"]})
            written.append(folder / rel)
            mesh_files["vegetation"] = _vegetation_entries(veg, objs, "vegetation")
    if stage.lbs_visual:
        shared = []
        if base and _same(stage, base[0], "lbs", "ini"):
            shared = [e for e in base[1].get("extra", []) if e["id"] in ("visual", "visual_lod1")]
        if shared:
            mesh_files.setdefault("extra", []).extend(shared)
            if base[0].x_rbr.get("texture_files") is not None:
                stage.x_rbr["texture_files"] = base[0].x_rbr["texture_files"]
        else:
            tris = sum(c.triangles for b in stage.lbs_visual for c in b.chunks if c.draw_list != 3)
            rel = f"meshes/{stem}_visual.{_mesh_ext(opt, tris)}"
            info = lbs_visual.write_lbs_visual(folder / rel, stage.lbs_visual, stage.texture_requests, stage.shift, exporter,
                                               shadow_requests=stage.shadow_requests, specular_requests=stage.specular_requests)
            stage.diagnostics["visual"] = info
            # vertex colour is the game's baked light: said so (spec 7.2 `baked`), never multiplied into the materials
            mesh_files.setdefault("extra", []).append({
                "id": "visual", "uri": rel, "roles": ["visual"],
                "baked": _baked(info)})
            written.append(folder / rel)
            far_tris = sum(c.triangles for b in stage.lbs_visual for c in b.chunks if c.draw_list == 3)
            if far_tris:
                rel = f"meshes/{stem}_visual_lod1.{_mesh_ext(opt, far_tris)}"
                stage.diagnostics["visual_lod1"] = lbs_visual.write_lbs_visual(
                    folder / rel, stage.lbs_visual, stage.texture_requests, stage.shift, exporter, far=True,
                    shadow_requests=stage.shadow_requests, specular_requests=stage.specular_requests)
                mesh_files["extra"].append({
                    "id": "visual_lod1", "uri": rel, "roles": ["lod"],
                    "lod": {"of": "visual", "level": 1, "switch_distance": 600.0,
                            "_est": True, "_note": "RBR draw list 3 (far); the switch distance is the ~600 m the game's "
                                                   "renderer is documented to use, not a stored value"},
                    "baked": _baked(stage.diagnostics["visual_lod1"])})
                written.append(folder / rel)
    _write_extras(stage, folder, stem, opt, exporter, mesh_files, written)
    if exporter is not None and exporter.done:
        stage.diagnostics["textures"] = exporter.summary()
        stage.x_rbr["texture_files"] = {k: v[0] for k, v in exporter.done.items() if v}
        mesh_files["assets"] = _asset_manifest(folder, sorted({v[0] for v in exporter.done.values() if v}), stage)
    return mesh_files, written


def _root_layer(path: Path, mesh_rels: list[str], name: str, inactive: set = frozenset()):
    """The root layer: a /track Xform that references the mesh layers, so the stage opens in any USD viewer. The prims
    of `layout_only` layers are inactive (spec 7.8), so a plain viewer shows the default layout."""
    from pxr import UsdGeom
    stage = usd_mesh.new_stage(path, "track")
    for rel in mesh_rels:
        prim = stage.DefinePrim(f"/track/{Path(rel).stem}", "Xform")
        prim.GetReferences().AddReference("./" + rel)
        if rel in inactive:
            prim.SetActive(False)
    stage.GetRootLayer().documentation = f"STJ track package for {name}. The STJ document is in customLayerData['stj']."
    stage.GetRootLayer().Save()


def write_package(stages: list[Stage], out: Path, opt: Options | None = None, user_table: dict | None = None,
                  usdz: bool = False, validate: bool = False,
                  blend: bool = False, blend_background: bool = False) -> Package:
    """stages[0] is the base document; the others become variant override layers."""
    opt = opt or Options()
    base = stages[0]
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    stem = slug(base.info.name)
    root = folder / f"{stem}.usda"
    pkg = Package(folder, root, folder / f"{stem}.stj.json")

    base_letter = base.info.letter
    variants_meta = [{"letter": s.info.letter, "override": f"{stem}_{s.info.letter.lower()}.usda"}
                     for s in stages[1:]]
    mesh_files, written = _write_meshes(base, folder, stem, opt)
    # one weather variant per further weather of the base letter: a patch of the sky (fog) and lighting
    wx_meta, wx_patches, wx_ids = [], {}, {}
    first_w = stj_doc.base_weather(base, base_letter)
    for w in base.weathers:
        if first_w is None or w is first_w or w.letter != base_letter:
            continue
        patch = merge_diff(stj_doc.weather_env(first_w), stj_doc.weather_env(w))
        if not patch:
            continue
        vid = f"weather_{slug(w.section, 'w')}"
        wx_ids[w.section] = vid
        wx_patches[vid] = {"environment": patch}
        wx_meta.append({"id": vid, "name": w.section, "override": f"{stem}_wx_{len(wx_meta) + 1}.usda"})
    all_variants = variants_meta + wx_meta
    doc = stj_doc.build_document(base, mesh_files=mesh_files, user_table=user_table, variants=all_variants,
                                 base_letter=base_letter, source_files=(), wx_ids=wx_ids)
    mesh_rels = [str(p.relative_to(folder)).replace("\\", "/") for p in written]
    if base.merge is not None:
        stj_doc.add_reverse_source(doc, base.merge.reverse, mesh_files["reverse_include"], mesh_files.get("reverse_x", {}))
    _root_layer(root, mesh_rels, base.info.name, mesh_files.get("inactive", frozenset()))
    embed(doc, root)
    pkg.files += [root] + written

    for st, vm in zip(stages[1:], variants_meta):
        vstem = f"{stem}_{st.info.letter.lower()}"
        shares = base.merge is None or _same(st, base, "col", "mat", "trk", "lbs", "ini")
        if base.merge is not None:
            # a variant with the same files is the same package (and keeps the reverse layout); one with files of its own
            # is a single-direction stage whose meshes replace the package's, so it has no reverse layout
            st.layouts = base.layouts if shares else []
        v_files, v_written = _write_meshes(st, folder, vstem, opt, (base, mesh_files) if shares else None, base.texture_names)
        vdoc = stj_doc.build_document(st, mesh_files=v_files, user_table=user_table, variants=all_variants,
                                      base_letter=base_letter, wx_ids=wx_ids)
        vdoc.pop("variants", None)
        d = dict(doc)
        d.pop("variants", None)
        for dd in (d, vdoc):                  # diagnostics describe a run, not the stage: never part of a variant patch
            if "x_rbr" in dd:
                dd["x_rbr"] = {k: v for k, v in dd["x_rbr"].items() if k != "diagnostics"}
        patch = merge_diff(d, vdoc)
        patch.pop("_metadata", None)          # provenance stays the base's; the variant only changes the stage
        _variant_layer(folder / vm["override"], root.name, st.info.letter, patch)
        pkg.files += [folder / vm["override"]] + v_written

    for vm in wx_meta:
        _variant_layer(folder / vm["override"], root.name, "", wx_patches[vm["id"]], kind="weather",
                       description=f"RBR weather {vm['name']}: sky and lighting differences from the base weather")
        pkg.files.append(folder / vm["override"])

    pkg.json_path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pkg.files.append(pkg.json_path)
    from .. import ledger
    led, unexplained = ledger.build(doc, base)
    problems = [f"no rule explains {p}" for p in unexplained] + ledger.check(doc, led)
    ledger.write(folder / "ledger.json", led)
    pkg.files.append(folder / "ledger.json")
    pkg.ledger = (folder / "ledger.json", len(led["entries"]), problems)

    tools = find_stj_tools()
    if usdz:
        if tools is None:
            raise Rbr2StjError("--usdz needs the STJ tools (set STJ_TOOLS or clone STJ into reference/STJ)")
        out_z = folder / f"{stem}.usdz"
        r = subprocess.run([sys.executable, str(tools / "stj_usd.py"), "package", str(root), "-o", str(out_z)],
                           capture_output=True, text=True)
        if r.returncode:
            raise Rbr2StjError(f"usdz packaging failed: {(r.stdout + r.stderr).strip()}")
        pkg.usdz = out_z
    if validate:
        pkg.validation = run_validate(root, tools)
    if blend:
        from .blend import write_blend
        pkg.blend = write_blend(root, tools, background=blend_background)
        if pkg.blend[2]:
            pkg.files.append(pkg.blend[2])
    return pkg


def _variant_layer(path: Path, base_name: str, letter: str, patch: dict, kind: str | None = None, description: str | None = None):
    from pxr import Sdf
    if path.exists():
        path.unlink()
    layer = Sdf.Layer.CreateNew(str(path))
    layer.subLayerPaths.append(f"./{base_name}")
    layer.Save()
    kind = kind or stj_doc.VARIANT_KIND.get(letter, "other")
    kind = kind if kind in ("weather", "time_of_day", "season", "other") else "other"
    embed({"_metadata": {"specification": "STJ-OVERRIDE", "version": stj_doc.VERSION, "base": f"./{base_name}",
                         "variant": kind,
                         "description": description or f"RBR variant letter {letter}: only what differs from the base stage."},
           "patch": patch}, path)


def run_validate(root: Path, tools: Path | None, strict: bool = True) -> tuple[int, str]:
    if tools is None:
        return (-1, "STJ validator not found (set STJ_TOOLS or clone STJ into reference/STJ); skipped")
    cmd = [sys.executable, str(tools / "validate.py"), str(root)] + (["--strict"] if strict else [])
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()
