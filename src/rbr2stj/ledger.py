"""`ledger.json`: where every value of the STJ document comes from.

The rigorous-conversion rules ask that no value of a converted document lacks provenance. The ledger lists the source files
(path and SHA-256) and one entry per kind of value (a JSON pointer where `*` stands for any array index or table key):

- `extracted`: read from a source file as it is (`source`, `locator`);
- `derived`: computed from source values (`from`, `formula`);
- `assumed`: a rule of ours that the user approved (`reason`, `approval`: the row of docs/assumptions.md);
- `tool`: written by the converter itself (`reason`).

Entries come from the table below, keyed by the pattern of each value; `build` writes only the entries that match something
and `check` repeats the coverage test (every value is covered, every entry is used, every source is there and unchanged).
A verbatim `x_<engine>` block, or a numeric array, is one value: its entry covers everything inside it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

FIXED = {"/$schema", "/_metadata/specification", "/_metadata/version", "/_metadata/coordinate_system", "/_metadata/units"}
NEEDS = {"extracted": ("source", "locator"), "derived": ("from", "formula"),
         "assumed": ("reason", "approval"), "tool": ("reason",)}
LAYOUT_SECTIONS = {"race", "timing", "reference", "edges", "x_rbr"}      # a layout holds these as a stage does
COLLECTIONS = {("scenery", "prototypes"), ("surfaces", "library")}           # tables keyed by an id of ours


# ── the walk ─────────────────────────────────────────────────────────────────

def _esc(k) -> str:
    return str(k).replace("~", "~0").replace("/", "~1")


def numeric_array(v) -> bool:
    return isinstance(v, list) and all(numeric_array(x) or (isinstance(x, (int, float)) and not isinstance(x, bool)) for x in v)


def leaves(v, parts=(), anc=()):
    """(path parts, ancestors) of every value; a numeric array is one stand-in value."""
    if isinstance(v, list) and v and numeric_array(v):
        yield parts + ("0",), anc + (v,)
        return
    if isinstance(v, (dict, list)) and v:
        for k, x in (v.items() if isinstance(v, dict) else enumerate(v)):
            if k in ("_note", "_source", "_est"):
                continue
            yield from leaves(x, parts + (_esc(k),), anc + (v,))
    else:
        yield parts, anc


def pattern_of(parts: tuple, anc: tuple) -> str:
    """The entry pointer for a value: indices and table keys become `*`; inside an `x_` block or a numeric array the
    pointer stops at the block or the array."""
    out: list[str] = []
    for i, p in enumerate(parts):
        out.append("*" if (p.isdigit() or tuple(out[:i]) in COLLECTIONS) else p)
    for i, p in enumerate(parts):
        if p.startswith("x_"):
            return "/" + "/".join(out[:i + 1])
    for i in range(1, len(parts)):
        if numeric_array(anc[i]):
            return "/" + "/".join(out[:i])
    return "/" + "/".join(out)


def covers(pointer: str, parts: tuple, anc: tuple) -> bool:
    """check_ledger.py's coverage test."""
    pat = pointer.split("/")[1:]
    if len(pat) > len(parts) or any(a not in ("*", b) for a, b in zip(pat, parts)):
        return False
    if len(pat) == len(parts):
        return True
    n = len(pat)
    return n > 0 and (numeric_array(anc[n]) or parts[n - 1].startswith("x_"))


# ── the rules ────────────────────────────────────────────────────────────────

def E(source: str, locator: str) -> dict:
    return {"origin": "extracted", "source": source, "locator": locator}


def D(frm: str, formula: str) -> dict:
    return {"origin": "derived", "from": frm, "formula": formula}


def A(reason: str, approval: str) -> dict:
    return {"origin": "assumed", "reason": reason, "approval": approval}


def T(reason: str) -> dict:
    return {"origin": "tool", "reason": reason}


_PACKAGE = "the layout of the package the converter writes (mesh files, ids, references between them)"
_MIXED = ("engine-specific block: raw values copied from the stage files (so that nothing is lost) together with the "
          "converter's own diagnostics (`diagnostics`) and bookkeeping; the keys say which is which")
_TABLE = "no Physics folder was found: the id and name come from the game's surface table built into the converter (reRBR E44_TableBuild)"
_NOTES = "pace-note tag and flags table of docs/mapping.md applied to each note's tag, flags and distance"


def _common(stage) -> list[tuple[str, dict]]:
    """Rules shared by the classic and the BTB converter, as (pattern prefix, entry fields)."""
    btb = stage.kind == "rbr-btb"
    f = stage.info_from
    rules: list[tuple[str, dict]] = [
        ("/_metadata/created", T("the date of the conversion")),
        ("/_metadata/description", T("a description written by the converter from the stage name")),
        ("/_metadata/source_format", T("names the source format the converter read")),
        ("/_metadata/licence", T("the converter's licence statement: the content belongs to its creators and is not redistributable")),
        ("/_metadata/provenance", T("the conversion record: tool, version, date, source and what was lost")),
        ("/track_info/type", T("every RBR stage is a point-to-point stage; no file field says otherwise")),
        ("/race/pacenotes/language", T("RBR pace notes are the game's English calls")),
        ("/race/pacenotes/scale", T("severity 1 (slowest) to 6 (fastest) as in docs/mapping.md")),
        ("/race/pacenotes/notes/*/x_rbr", E("pacenotes_ini" if btb else "dls", "the note's tag and flags as stored")),
        ("/race/pacenotes/notes", D("pacenotes_ini" if btb else "dls", _NOTES)),
        ("/reference/centerline/closed", T("an RBR stage is an open line")),
        ("/reference/centerline/chainage",
         D("driveline_ini [DRIVELINE] K<i> distance" if btb else "trk driveline (chunk 3,0x14) distance",
           "stored distance minus the first point's distance (kept in x_rbr.chainage_offset)")),
        ("/reference/centerline/points",
         E("driveline_ini" if btb else "trk", "K<i> position" if btb else "driveline (chunk 3,0x14) point positions"
           ) | {"note": "re-centred on the driveline centroid when a coordinate exceeds 10 km (environment.origin_offset)"}),
        *[(f"/reference/centerline/{k}",
           D("driveline_ini K<i> tangent", "the stored unit direction scaled to the length of its segment's chord") if btb
           else E("trk", "driveline (chunk 3,0x14) tangents, one per segment, as stored")) for k in ("tangents_out", "tangents_in")],
        ("/timing", D("pacenotes_ini keys with tags 21 start, 22 finish, 23 split, 24 end" if btb else
                      "dls markers 0x15 start, 0x17 split, 0x16 finish, 0x18 end",
                      "stored distance minus the first driveline distance")),
        ("/track_info/primary_surface",
         E("track_ini", "[INFO] physics=") if btb else
         (E("tracks_ini", "[Map<id>] Surface (0 tarmac, 1 gravel, 2 snow)") if f.get("surface") == "rsf" else
          D("col", "the surface class most collision faces are made of (first layer of the first state)"))),
        ("/track_info/length", D("track_ini and driveline_ini", "arc length of the driveline, rounded to 0.1 m") if f.get("length") == "line"
         else D("tracks_ini [Map<id>] Length", "kilometres times 1000, rounded to 0.1 m")),
        ("/track_info/country", E("track_ini", "[INFO] countrycode") if btb else E("tracks_ini", "[Map<id>] CountryCode")),
        ("/track_info/description", E("track_ini", "[INFO] comment")),
        ("/_metadata/author", E("track_ini", "[INFO] author") if btb else E("tracks_ini", "[Map<id>] Author")),
        ("/geometry/meshes", T(_PACKAGE)),
        ("/assets/*/sha256", D("the copied texture file", "SHA-256 of the file written to textures/")),
        ("/assets", T("the texture files copied unchanged from the stage's texture sets, with the converter's licence note")),
        ("/layouts/*/include_meshes", T("which of the package's meshes the layout shows")),
        ("/layouts/*/id", T("the id of the layout")),
        ("/x_rbr", T(_MIXED)),
        ("/x_btb", E("objectlist_ini", "the object list, with each object's materials from materials_ini and its models from objects_zip, "
                                       "as stored")),
        ("/variants", A("the variant letters M N E O S mean Morning, Night, Overcast...; the file field is the letter only",
                        "docs/assumptions.md #12")),
        ("/variants/*/override", T("the name of the override layer the converter writes")),
        ("/variants/*/id", T("an id derived from the variant letter")),
        ("/surfaces/library/*/class",
         A("tyre class from the game's surface Type, from the surface name where Type has none", "docs/assumptions.md #2")),
        ("/surfaces/library/*/impact", A("impact response from the surface name", "docs/assumptions.md #10")),
        ("/surfaces/library/*/by_tyre_class",
         D("physics_lsp surface row and tyres_lsp tyre rows",
           "SFric_T<Type> + WetSlope_T<Type> * abs(WetnessDesign - WaterFactor) for a new tyre (docs/assumptions.md #6a, #6b)")),
        ("/surfaces/library/*/name", E("physics_lsp", "the surface row's name for the id (docs/mapping.md, collision)")
         | {"_else": T(_TABLE)}),
        ("/surfaces/library/*/x_rbr", E("physics_lsp", "the surface row as stored") | {"_else": T(_TABLE)}),
        ("/surfaces/reference_mu", D("physics_lsp and tyres_lsp", "each tyre's mu on surface Type 2 (docs/assumptions.md #6c)")),
        ("/surfaces/maps/*/when", T("the wear and wetness bands of a surface state: converter's cuts (< 0.25 new, < 0.75 normal; "
                                    "the same for wetness), docs/mapping.md")),
        ("/surfaces/maps/*/contact", T("every classic and BTB surface is blended per vertex; the contact mode names that")),
        ("/surfaces/maps/*/material", T("names the ground material of the mesh")),
        ("/surfaces/maps/*/mesh_ref", T(_PACKAGE)),
        ("/surfaces/maps/*/weights/encoding", T("how the per-face weights are stored in the mesh file")),
        ("/surfaces/maps/*/palette", D("col cells and mat runs" if not btb else "mat_ini maps and materials_ini",
                                       "the surface ids used in the state, in order of first use")),
        ("/surfaces/maps/*/weights", D("col cells and mat runs" if not btb else "mat_ini maps, materials_ini and the .x UVs",
                                       "the three strongest surfaces per face and their per-corner weights (docs/mapping.md, collision)")),
        ("/surfaces/x_rbr", E("physics_lsp", "the tyre types and physics source named in x_rbr")),
        ("/scenery/prototypes/*/mesh", T(_PACKAGE)),
        ("/scenery/instances/*/usd", T(_PACKAGE)),
        ("/scenery/instances/*/with_mesh", T(_PACKAGE)),
        ("/scenery/instances/*/prototype", T("the prototype the placement refers to")),
        ("/scenery/prototypes/*/wind/amplitude", T("a placeholder in metres: the shader scale is not in the stage files (marked _est)")),
        ("/scenery/prototypes/*/wind/frequency", E("lbs", "the median of the lane vertices' stored sway frequency")),
        ("/scenery/prototypes/*/wind", T("names the per-vertex weight and phase primvars the converter writes")),
        ("/scenery/prototypes/*/physics/mass", T("an estimated mass (marked _est): the files hold no mass")),
        ("/scenery/prototypes/*/name", E("objectlist_ini and objects_zip" if btb else "trk", "the object's name")),
        ("/edges/*/x_rbr", E("fnc and col", "the posts and wall items as stored")),
        ("/edges/*/drag_coefficient", T("a placeholder (marked _est): the files hold no number")),
        ("/edges", D("fnc fence groups and the col brake wall",
                     "type table gives style, height and tearable; s and t by projection of the posts onto the reference line")),
        ("/environment/lighting/x_rbr", E("settings_ini", "the weather section's keys as stored")),
        ("/environment/lighting", D("settings_ini SunDir, Diffuse, Ambient",
                                    "SunDir negated and axes swapped; Diffuse as the sun colour and Ambient as the ambient colour "
                                    "(docs/assumptions.md #11)")),
        ("/environment/sky/x_rbr", E("settings_ini", "the weather section's keys as stored")),
        ("/environment/sky/fog", D("settings_ini Fog, FogEnd", "colour as stored; visibility = FogEnd (docs/assumptions.md #5a)")),
        ("/environment/sky/model", T("names the sky model the converter writes")),
        ("/environment/weather_options/*/x_rbr", E("settings_ini", "the weather section's keys as stored")),
        ("/environment/weather_options/*/weather/condition",
         A("the weather condition from the words of the section name", "docs/assumptions.md #5b")),
        ("/environment/weather_options/*/weather/visibility", D("settings_ini FogEnd", "as stored (docs/assumptions.md #5a)")),
        ("/environment/weather_options/*/weight", T("equal weights: the game gives none")),
        ("/environment/weather_options/*/variant", T("the id of the weather variant layer the converter writes")),
    ]
    return rules


def _classic(stage) -> list[tuple[str, dict]]:
    return [
        ("/track_info/name",
         {"rsf": E("tracks_ini", "[Map<id>] StageName"), "retail": E("maps_tracks_ini", "[Map<id>] TrackName")}.get(
             stage.info_from.get("name"), T("the stage file name: no name is stored"))),
        ("/race/spawns/*/id", T("the id of the start pose")),
        ("/race/spawns/*/pose/heading", D("lbs (2,11) rotation", "pi/2 - yaw about the lbs Y axis")),
        ("/race/spawns/*/pose/position", E("lbs", "(2,11) start location position, axes swapped (x, z, y)")),
        ("/audio/emitters/*/position", E("dls", "sound sphere centre")),
        ("/audio/emitters/*/max_distance", E("dls", "sound sphere radius word")),
        ("/audio/emitters", T("emitter ids and kind: the event name is not in the stage files")),
        ("/marshals", D("lbs scripted objects (animation objects)", "the load script's name says what the object is (docs/mapping.md)")),
        ("/animated_objects/*/target", T(_PACKAGE)),
        ("/animated_objects", D("lbs (1,6) objects named CLOCK or FLAG", "kind from the name; the game's script moves them")),
        ("/scenery/prototypes/*/x_rbr", E("trk", "the prop mesh's kind, material, dynamic flag and shape as stored")),
        ("/scenery/prototypes", D("trk (3,0x16) prop meshes", "class, collision, physics mode and shape from the kind and surface id "
                                                           "(docs/mapping.md, scenery)")),
        ("/scenery/instances/*/x_rbr", E("trk", "the placements' keys, scales and quaternions as stored")),
        ("/scenery/instances/*/transforms", D("trk (3,0x16) placements", "position as stored; heading from the quaternion's yaw; "
                                                                         "scale averaged; shifted by the origin offset")),
        ("/water", D("col puddles and deep water quads", "list A quads are puddles, list B quads fords or ponds (docs/mapping.md)")),
        ("/layouts/*/name", E("tracks_ini", "[Map<id>] StageName of the reverse stage")),
        ("/layouts/*/direction", D("the two driveline sets", "reverse when the second line is the first backwards")),
    ]


def _btb(stage) -> list[tuple[str, dict]]:
    return [
        ("/track_info/name", E("track_ini", "[INFO] name; the folder name when empty")),
        ("/race/spawns/*/id", T("the id of the start pose")),
        ("/race/spawns/*/pose/heading", D("spawn_ini angleZ", "pi/2 - angleZ")),
        ("/race/spawns/*/pose/position", E("spawn_ini", "[SPAWN] m12 m13 m14, Direct3D axes swapped (x, z, y)")),
        ("/scenery/prototypes/*/x_btb", E("objectlist_ini and objects_zip", "the object's index, material and collision model as stored")),
        ("/scenery/prototypes/*/x_rbr", E("objectlist_ini", "the object's entries as stored")),
        ("/scenery/prototypes", D("objectlist_ini and objects_zip", "box colliders sized by colBox (docs/mapping.md, BTB)")),
        ("/scenery/instances/*/x_rbr", E("objects_zip", "the placements as stored in the .xform files")),
        ("/scenery/instances/*/transforms", D("objects_zip .xform matrices", "position, heading and scale of each matrix, axes swapped")),
        ("/layouts/*/name", E("track_ini", "[INFO] name of the reverse stage")),
        ("/layouts/*/direction", D("the two driveline sets", "reverse when the second line is the first backwards")),
    ]


def rules_for(stage) -> list[tuple[list[str], dict]]:
    table = _common(stage) + (_btb(stage) if stage.kind == "rbr-btb" else _classic(stage))
    return [(p.split("/")[1:], spec) for p, spec in table]


def _matches(rule: list[str], pat: list[str]) -> bool:
    return len(rule) <= len(pat) and all(a == b for a, b in zip(rule, pat))


# ── building and checking ────────────────────────────────────────────────────

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sources_of(stage, prefix: str = "") -> list[dict]:
    out, seen = [], {}
    for sid, path in stage.source_files.items():
        path = Path(path)
        if not path.is_file():
            continue
        key = str(path)
        if key not in seen:
            seen[key] = sha256_file(path)
        out.append({"id": prefix + sid, "file": str(path), "sha256": seen[key]})
    return out


def build(doc: dict, stage) -> tuple[dict, list[str]]:
    """(ledger, patterns of the values that no rule explains)."""
    reverse = stage.merge.reverse if getattr(stage, "merge", None) is not None else None
    sources = sources_of(stage) + (sources_of(reverse, "rev_") if reverse is not None else [])
    known = {s["id"] for s in sources}
    rules = rules_for(stage)
    entries: dict[str, dict] = {}
    missing: list[str] = []
    for parts, anc in leaves(doc):
        ptr = "/" + "/".join(parts)
        if ptr in FIXED:
            continue
        pat = pattern_of(parts, anc)
        if pat in entries:
            continue
        segs = pat.split("/")[1:]
        look = segs[2:] if (segs[0] == "layouts" and len(segs) > 2 and segs[2] in LAYOUT_SECTIONS) else segs
        best = None
        for rule, spec in rules:
            if _matches(rule, look) and (best is None or len(rule) > len(best[0])):
                best = (rule, spec)
        if best is None:
            missing.append(pat)
            continue
        spec = dict(best[1])
        if reverse is not None and segs[0] == "layouts":        # a layout's values come from the reverse stage's own files
            for k in ("source", "from"):
                if k in spec:
                    spec[k] = _prefixed(spec[k], known)
        fallback = spec.pop("_else", None)
        if spec["origin"] == "extracted" and fallback is not None and spec["source"] not in known:
            spec = dict(fallback)
        if spec["origin"] == "extracted":
            spec["source"] = _first_known(spec["source"], known)
        entries[pat] = {"pointer": pat, **spec}
    return {"_note": "Where every value of the STJ document comes from; checked by rbr2stj and by check_ledger.py.",
            "sources": sources, "entries": list(entries.values())}, missing


def _prefixed(text: str, known: set[str]) -> str:
    return " ".join(("rev_" + w) if ("rev_" + w) in known else w for w in text.split(" "))


def _first_known(source: str, known: set[str]) -> str:
    """A rule may name several sources (`a and b`): an entry has one `source`, so the first one that exists."""
    for w in source.replace(" and ", " ").split():
        if w in known:
            return w
    return source.split()[0]


def check(doc: dict, ledger: dict) -> list[str]:
    """The test of tools/check_ledger.py (without re-hashing): an empty list means every value has provenance."""
    errors: list[str] = []
    sources = {s["id"]: s for s in ledger.get("sources", [])}
    for s in sources.values():
        p = Path(s["file"])
        if not p.is_file():
            errors.append(f"source {s['id']}: file not found: {p}")
    entries = ledger.get("entries", [])
    for e in entries:
        o = e.get("origin")
        if o not in NEEDS:
            errors.append(f"{e.get('pointer')}: unknown origin {o!r}")
            continue
        for k in NEEDS[o]:
            if not e.get(k):
                errors.append(f"{e.get('pointer')}: origin '{o}' needs '{k}'")
        if o == "extracted" and e.get("source") not in sources:
            errors.append(f"{e.get('pointer')}: undeclared source {e.get('source')!r}")
    used: set[int] = set()
    for parts, anc in leaves(doc):
        if "/" + "/".join(parts) in FIXED:
            continue
        hits = [i for i, e in enumerate(entries) if covers(e.get("pointer", ""), parts, anc)]
        if not hits:
            errors.append("no provenance: /" + "/".join(parts))
            continue
        used.add(max(hits, key=lambda i: (len(entries[i]["pointer"].split("/")), -entries[i]["pointer"].count("*"))))
    errors += [f"entry matches nothing: {e.get('pointer')}" for i, e in enumerate(entries) if i not in used]
    return errors


def write(path: Path, ledger: dict) -> None:
    Path(path).write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
