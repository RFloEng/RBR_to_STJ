"""A classic stage and its reverse, with a ground and geometry of their own, as one package."""
import json

import pytest

from rbr2stj.convert import Options
from rbr2stj.convert.classic import convert_classic
from rbr2stj.convert.classic_layouts import merge_classic_reverse, split_blocks
from rbr2stj.convert.btb_layouts import triangle_keys
from rbr2stj.ir import CollisionMesh, SurfaceState
from rbr2stj.writers import package
from tests.fixtures import build


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    maps = tmp_path_factory.mktemp("maps")
    fwd = build.build_classic_stage(maps / "101-Test Stage")
    build.build_classic_stage(maps / "102-Test Stage Reverse", reverse_line=True)
    return maps, fwd


def test_a_reverse_with_the_same_files_shares_everything(pair):
    maps, _ = pair
    opt = Options()
    st = convert_classic(maps / "101-Test Stage", opt)
    merge, why = merge_classic_reverse(st, maps / "102-Test Stage Reverse", opt)
    assert why is None
    n = len(st.collision.faces)
    assert merge.stats["collision_triangles"] == {"common": n, "forward": 0, "reverse": 0}
    assert merge.stats["visual_blocks"]["forward"] == merge.stats["visual_blocks"]["reverse"] == 0
    assert merge.stats["prop_placements"]["common"] == 5 and merge.stats["prop_placements"]["reverse"] == 0
    assert st.layouts[0]["id"] == "reverse"


def test_a_reverse_on_other_ground_stays_separate(tmp_path):
    build.build_classic_stage(tmp_path / "101-Test Stage")
    build.build_classic_stage(tmp_path / "102-Test Stage Reverse", translate=(1.0, 0.0), reverse_line=True)
    opt = Options()
    st = convert_classic(tmp_path / "101-Test Stage", opt)
    merge, why = merge_classic_reverse(st, tmp_path / "102-Test Stage Reverse", opt)
    assert merge is None and "identical" in why


def test_collision_keys_tell_surfaces_in_every_state_apart():
    def mesh(weights_new):
        s0 = SurfaceState("a", "new", "dry", [1, 2], [(0, 1, 1)], [(1.0, 0.0)] * 3)
        s1 = SurfaceState("b", "worn", "dry", [1, 2], [(0, 1, 1)], [weights_new] * 3)
        return CollisionMesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], [s0, s1])
    assert triangle_keys(mesh((1.0, 0.0))) == triangle_keys(mesh((1.0, 0.0)))
    assert triangle_keys(mesh((1.0, 0.0))) != triangle_keys(mesh((0.0, 1.0)))     # same first state, other second state


def test_package_has_one_set_of_common_meshes_and_a_reverse_layout(pair, tmp_path):
    maps, _ = pair
    opt = Options()
    st = convert_classic(maps / "101-Test Stage", opt)
    merge, _why = merge_classic_reverse(st, maps / "102-Test Stage Reverse", opt)
    st.merge = merge
    pkg = package.write_package([st], tmp_path / "out", opt, validate=False)
    doc = json.loads(pkg.json_path.read_text(encoding="utf-8"))
    ids = {m["id"] for m in doc["geometry"]["meshes"]}
    assert "collision" in ids and not any(i.endswith("_forward") or i == "collision_reverse" for i in ids if i.startswith("collision"))
    assert not any(m.get("layout_only") and m["id"].startswith("collision") for m in doc["geometry"]["meshes"])
    lay = doc["layouts"][0]
    assert lay["id"] == "reverse" and "collision" in lay["include_meshes"]
    assert doc["_metadata"]["version"] == "0.4" and len(doc["_metadata"]["provenance"]["converted_from"]) == 2
    assert {m["id"] for m in doc["geometry"]["meshes"] if m["id"].endswith("_reverse")} <= set(lay["include_meshes"])


def test_variants_of_a_merged_package_share_its_meshes(tmp_path):
    maps = tmp_path / "maps"
    build.build_classic_stage(maps / "101-Test Stage", letters=("M", "N"), night_differs=False)
    build.build_classic_stage(maps / "102-Test Stage Reverse", letters=("M", "N"), night_differs=False, reverse_line=True)
    opt = Options(variant="M")
    base = convert_classic(maps / "101-Test Stage", opt)
    other = convert_classic(maps / "101-Test Stage", Options(variant="N"))
    merge, why = merge_classic_reverse(base, maps / "102-Test Stage Reverse", opt)
    assert why is None
    base.merge = merge
    pkg = package.write_package([base, other], tmp_path / "out", opt, validate=False)
    assert pkg.json_path.exists()


def test_a_variant_with_files_of_its_own_is_a_single_direction_stage(tmp_path):
    maps = tmp_path / "maps"
    build.build_classic_stage(maps / "101-Test Stage", letters=("M", "N"))             # N has a .mat of its own
    build.build_classic_stage(maps / "102-Test Stage Reverse", letters=("M", "N"), reverse_line=True)
    opt = Options(variant="M")
    base = convert_classic(maps / "101-Test Stage", opt)
    other = convert_classic(maps / "101-Test Stage", Options(variant="N"))
    base.merge, why = merge_classic_reverse(base, maps / "102-Test Stage Reverse", opt)
    assert why is None
    pkg = package.write_package([base, other], tmp_path / "out", opt, validate=False)
    doc = json.loads(pkg.json_path.read_text(encoding="utf-8"))
    assert doc["layouts"][0]["id"] == "reverse"
    assert (tmp_path / "out" / "test_stage_n.usda").exists()                     # the variant layer was written
