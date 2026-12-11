"""A classic stage and its reverse as one package, also when the reverse has a ground of its own (STJ 0.4, spec 3.5).

`layouts.reverse_layout` folds a reverse whose `.col` is byte for byte the forward one: the ground is shared and only
timing, pace notes and start differ. Many reverses are rebuilt instead (a `.col`, `.trk` and `.lbs` of their own). Those
become one package the way BTB two-direction packages do (`btb_layouts`):

- what is **identical** in both is written once, in the common meshes;
- everything else goes in each direction's own meshes: the forward ones belong to the default layout, the reverse ones are
  `layout_only` and the `reverse` layout includes them.

So each selection is exactly its source stage and no value is changed. Identical means:
- a collision triangle: the same corners as written (4 decimals), winding, and at every corner the same surface weights in
  every one of the nine wear x wetness states;
- a prop placement: the same prop (shape and settings) at the same position, heading and scale as written;
- a visual geometry block (`.lbs` view set and render chunks): the same vertex data, chunks and the same texture files
  (by content) for every texture it uses.

What the reverse stage has beyond that (object lanes, sky, water faces, animated objects, fences, puddles, sound) is the
forward stage's in the package; where the reverse's differs it is said in the layout's `x_rbr` and the source's `lost`.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

from ..errors import Rbr2StjError
from ..ir import CollisionMesh, Stage
from . import Options
from .layouts import SAME_LENGTH_M, SAME_LINE_M
from .btb_layouts import (Merge, SIDES, check_same_road, match, split_boxes, sub_mesh,
                          triangle_keys)


def _convert_reverse(forward: Stage, folder: Path, opt: Options) -> Stage:
    from .classic import convert_classic
    ropt = Options(**{**opt.__dict__, "all_variants": False})
    letter = forward.info.letter
    try:
        ropt.variant = letter
        return convert_classic(folder, ropt)
    except Rbr2StjError:
        if letter is None:
            raise
        ropt.variant = None
        return convert_classic(folder, ropt)


# ── visual blocks ────────────────────────────────────────────────────────────

class BlockKeys:
    """The identity of `.lbs` geometry blocks of one stage: the data and the content of the textures they use."""

    def __init__(self, stage: Stage):
        self.stage = stage
        self._tex: dict[int, str] = {}

    def _texture(self, index: int | None) -> str:
        if index is None:
            return "-"
        if index not in self._tex:
            raw = self.stage.texture_requests.get(index, "")
            src = self.stage.texture_source
            entry = src.find(raw) if (src is not None and raw) else None
            self._tex[index] = hashlib.sha256(src.read(entry)).hexdigest() if entry else "name:" + raw.replace("\\", "/").lower()
        return self._tex[index]

    def _extra(self, index: int | None, requests: dict) -> str:
        if index is None:
            return "-"
        raw = requests.get(index, "")
        src = self.stage.texture_source
        entry = src.find(raw) if (src is not None and raw) else None
        return hashlib.sha256(src.read(entry)).hexdigest() if entry else "name:" + raw.replace("\\", "/").lower()

    def key(self, block) -> str:
        parts = [repr(block.views)]
        for c in block.chunks:
            parts.append(repr((c.slot, c.start_index, c.triangles, c.draw_list,
                               [self._texture(t) for t in c.textures],
                               self._extra(c.shadow, self.stage.shadow_requests),
                               self._extra(c.specular, self.stage.specular_requests))))
        return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def split_blocks(a: Stage, b: Stage) -> dict[str, list]:
    """`.lbs` geometry blocks per side (common / forward / reverse), each in its stage's order."""
    ka, kb = BlockKeys(a), BlockKeys(b)
    xa = [ka.key(blk) for blk in a.lbs_visual]
    xb = [kb.key(blk) for blk in b.lbs_visual]
    common, only_a, only_b = match(xa, xb)
    return {"common": [a.lbs_visual[i] for i in common], "forward": [a.lbs_visual[i] for i in only_a],
            "reverse": [b.lbs_visual[i] for i in only_b]}


# ── the merge ────────────────────────────────────────────────────────────────

def merge_classic_reverse(forward: Stage, folder: Path, opt: Options):
    """Convert `folder` and return (Merge, None), or (None, why it stays a separate stage). On success `forward.layouts`
    holds the `reverse` entry (without `include_meshes`: the writer knows the mesh ids)."""
    from ..writers.stj_doc import layout_entry
    folder = Path(folder)
    try:
        rev = _convert_reverse(forward, folder, opt)
    except Rbr2StjError as e:
        return None, f"{folder.name}: {e}"
    if forward.origin_offset != rev.origin_offset:
        return None, f"{folder.name}: re-centred on another origin"
    ground = None
    if forward.collision is not None and rev.collision is not None:
        ground = match(triangle_keys(forward.collision), triangle_keys(rev.collision))
    why = check_same_road(forward, rev, ground)
    if why:
        return None, f"{folder.name}: {why}"
    m = Merge(rev)
    common, only_a, only_b = ground
    m.collision = {"common": sub_mesh(forward.collision, common), "forward": sub_mesh(forward.collision, only_a),
                   "reverse": sub_mesh(rev.collision, only_b)}
    m.box_protos, m.box_sets = split_boxes(forward, rev)
    m.lbs = split_blocks(forward, rev) if (forward.lbs_visual or rev.lbs_visual) else {}

    def blocks(side):
        return len(m.lbs.get(side, []))

    m.stats = {
        "collision_triangles": {"common": len(common), "forward": len(only_a), "reverse": len(only_b)},
        "prop_placements": {s: sum(len(r) for _p, side, r, _raw in m.box_sets if side == s) for s in SIDES},
        "visual_blocks": {s: blocks(s) for s in SIDES},
    }
    forward.diagnostics["layout_merge"] = m.stats
    rx = rev.x_rbr
    x = {"source": rev.source,
         **{k: rx.get(k) for k in ("track", "variant", "chainage_offset", "tangents_raw") if rx.get(k) is not None},
         }
    # the reverse stage's own lanes, sky dome and water faces are written as its own meshes; what has no per-layout slot in
    # the document is the forward stage's and is said
    kept_forward = {}
    for what, a, b in (("fences", forward.fences, rev.fences), ("water", forward.water, rev.water),
                       ("marshals", forward.marshals, rev.marshals), ("sky_files", forward.sky_files, rev.sky_files),
                       ("animation_objects", forward.x_rbr.get("animation_objects"), rx.get("animation_objects")),
                       ("lane_wind_and_interactive_objects", forward.lbs_extras, rev.lbs_extras)):
        if what == "lane_wind_and_interactive_objects":
            if not any(i.group in ("lanes", "interactive") for i in rev.lbs_extras):
                continue
        elif repr(a) == repr(b):
            continue
        kept_forward[what] = len(b) if hasattr(b, "__len__") else (1 if b else 0)
    if kept_forward:
        x["not_in_package"] = {
            "note": "the reverse stage has its own copy of these; the package holds the forward stage's (its wind, "
                    "interactive objects and water bodies have no per-layout slot), and the numbers say how many entries "
                    "the reverse stage's own list has", **kept_forward}
        rev.lost.append("these parts of the reverse stage differ from the forward stage's and are not written for the "
                        "reverse layout (the package holds the forward stage's): " + ", ".join(sorted(kept_forward)))
    fp, rp = forward.line.points, rev.line.points
    same = (len(fp) == len(rp) and abs(forward.line.chainage[-1] - rev.line.chainage[-1]) <= SAME_LENGTH_M
            and all(math.dist(p, q) <= SAME_LINE_M for p, q in zip(fp[::-1], rp)))
    x["line"] = "the base line backwards" if same else "the stage's own line (not exactly the base line backwards)"
    forward.layouts = [layout_entry("reverse", rev.info.name, rev, same, x)]
    return m, None
