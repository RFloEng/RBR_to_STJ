<p align="center">
  <img src="docs/logo/rbr2stj_logo.svg" alt="rbr2stj: Richard Burns Rally to STJ" width="260">
</p>

<h1 align="center">rbr2stj</h1>

Convert **Richard Burns Rally** stages to **[STJ — Standard Track JSON](https://github.com/RFloEng/STJ-Standard-Track-Json)**
v0.3 packages (v0.4 when a BTB package holds both directions): classic stages (`track-NN_<L>.*`, retail and RallySimFans) and BTB stages
(`RX_CONTENT/Tracks/<folder>/`).

The output is a folder package. Its root layer is an OpenUSD `.usda` whose `customLayerData["stj"]` holds the STJ
document (spec §7.8), next to USD mesh layers, variant override layers and an extracted `<name>.stj.json` for diffing.

```
out/<name>/
  <name>.usda                  root layer + embedded STJ document
  <name>.stj.json              the same document as plain JSON
  ledger.json                  where every value of the document comes from (checked after each run)
  meshes/<name>_collision.*    ground collision mesh with surface-map primvars (stj_surf_*)
  meshes/<name>_props.usda     collision shapes of cones, signs, bushes ... (classic) and box colliders (BTB)
  meshes/<name>_visual.*       visual geometry: BTB .x meshes (instanced) / classic .lbs render chunks
  <name>_<l>.usda              one override layer per extra variant letter (--all-variants)
```

Textures are copied **unchanged** (original `.dds`/`.tga` bytes, no re-encoding or baking) into the package's `textures/` folder (`--no-textures` to skip). Everything converted from game files is marked
`licence.redistributable: false`, and `_metadata.provenance.converted_from[].lost` lists what was dropped.

## What it reads

| Input | Becomes |
|---|---|
| `.trk` driveline (Hermite points, tangents, stored distance) | `reference.centerline` with `chainage` and `tangents` |
| `.dls` `Driveline` keys | `timing` (start, splits, finish, stop) and `race.pacenotes`; animation triggers in `x_rbr` |
| `.col` + `.mat` | ground collision mesh plus up to nine `surfaces.maps` (wear x wetness, with `when` conditions), blending two surfaces per contact; puddles (`when` wet) and ponds/fords in `water`; the brake wall as invisible `edges` |
| `.trk` meshes, `.fnc` | scenery prototypes/instances (cones, signs, bushes); fences as `edges` (`tape`/`fence`, `tearable`) |
| `.lbs` | start pose, animation object names, visual geometry |
| RSF `Tracks<id>.ini`, `TrackSettings<id>.ini` | `track_info`, `environment.weather_options`, default wetness |
| BTB `driveline.ini`, `pacenotes.ini`, `mat.ini`, `materials.ini`, `objectlist.ini`, `Objects.zip` | line, timing and notes, surfaces from UV cells, collision, box colliders, instanced visual meshes |

Mapping tables, the frame conventions, answers to the format questions and the full `lost` list are in
[docs/mapping.md](docs/mapping.md).

## Install

Python 3.12+ (developed on 3.14). Dependencies: `usd-core`, `jsonschema`.

```bash
pip install -e .
```

This installs the `rbr2stj` command. If your Python `Scripts` folder is not on `PATH`, run it as `python -m rbr2stj`
instead; every example below works either way.

For the optional strict validation you need a checkout of the STJ repository (the converter finds it through the
`STJ_TOOLS` environment variable, `reference/STJ/tools`, or a sibling `STJ-Standard-Track-Json/tools`):

```bash
git clone --depth 1 https://github.com/RFloEng/STJ-Standard-Track-Json reference/STJ
```

## Use

```bash
# a classic stage: a track-NN_L.trk file, or a folder that holds one stage
rbr2stj classic "C:/Games/RBR/Maps/track-54_M.trk" -o out/tanner
rbr2stj classic "C:/Games/RSF/Maps/101-Autiovaara II" -o out/autiovaara --all-variants

# a BTB stage folder
rbr2stj btb "C:/Games/RSF/RX_CONTENT/Tracks/Pirttikulma" -o out/pirttikulma

# a summary of any supported file or stage folder (.trk .dls .col .mat .fnc .lbs .x .xform)
rbr2stj info "C:/Games/RBR/Maps/track-54_M.col"
```

Reverse stages: a sibling folder named like the stage plus `Reverse`/`Reversed`/`Rever` is folded into the package as the `reverse`
layout (STJ 0.4) when its line runs the base line backwards and at least half of its ground triangles are identical: ground, props
and drawn geometry identical in both are written once, each direction keeps its own in `layout_only` meshes, and the layout has its
own timing, pace notes, start pose and edges. Otherwise it stays a separate stage and the reason is printed. `--no-layouts` turns this
off.

BTB: a sibling folder named like the stage plus `II`, `R`, `Reverse`, `Rever` or `Rev` (or the one given with `--reverse`),
when it is the same road run the other way, goes into the same package as the `reverse` layout: what is identical in both is
written once and each direction keeps its own ground triangles, objects and textures (STJ 0.4, `layout_only` meshes; details
in `docs/mapping.md`). It needs the STJ 0.4 tools to validate.

Options: `--variant M|N|E|O|S`, `--all-variants`, `--surface-states all|default` (nine wear/wetness maps or just
normal wear at the stage's default wetness), `--surface-table map.json` (adds grip numbers per surface id or name),
`--no-geometry` (line, timing and notes only), `--mesh-format auto|usda|usdc`, `--usdz` (single-file package, needs the
STJ tools), `--blend` (also a Blender `.blend` next to the root layer, built by the STJ Blender profile importer: Blender 5.2 opens with its window, imports, saves and closes; `BLENDER_EXE` sets the location, `--blend-background` adds `-b`), `--no-validate`.

After writing, the converter runs STJ's `validate.py --strict` when it can find the tools and prints the result.
The exit status is 0 on success, 1 if validation fails and 2 for an input problem.

### Try it without the game

No install is needed to try it: the tests build synthetic stages from the documented layouts.

```bash
python tools/make_synthetic.py out/synthetic
rbr2stj classic "out/synthetic/classic/101-Test Stage" -o out/test_stage --all-variants
rbr2stj btb "out/synthetic/btb/Synthetic BTB" -o out/test_btb
```

## Rules this tool follows

- It reads only files you may use. **RSF-encrypted files** (`01 a0 00 00`, `.ini` `01 a1 00 00`, and obscured `.lbs`
  `21 19 19 19`) are refused with a clear message and never decoded. XOR-encoded `.lsp` physics files are out of scope
  and left alone.
- It never writes into the game folder (a test checks the source folder is untouched).
- Original code, GPL-3.0-or-later. The formats were learned from the public notes of
  [reRBR](https://github.com/JodusNodus/rerbr) (GPL-3.0); no code from it is used, and each reader cites the note it follows.

## Tests

```bash
pip install -e .[test]
python -m pytest
```

Every binary reader has a test-only writer twin in `tests/fixtures/build.py`, so the suite runs without game data.
With a game install, `tests/test_real.py` converts every stage it finds:

```bash
RBR_DATA="C:/Games/RBR"  python -m pytest tests/test_real.py -s     # retail Maps/
RBR_RSF="C:/Games/RSF"   python -m pytest tests/test_real.py -s     # RSF Maps/<id>-<name>/ and RX_CONTENT/Tracks/
```

## Layout

```
src/rbr2stj/
  cli.py binio.py guard.py ini.py ir.py info.py errors.py
  readers/     chunks trk dls col mat fnc lbs stage_files rsf btb xfile xform surfaces_table
  convert/     classic btb pacenotes project surfaces edges
  writers/     stj_doc usd_mesh lbs_visual package
tests/         fixtures/build.py (test-only writers), test_*.py
docs/mapping.md
tools/         extract_surface_ids.py (cross-checks the surface table), make_synthetic.py
```

## Licence

GPL-3.0-or-later (see `LICENSE`).

## Disclaimer

This is an unofficial, independent project. It is not affiliated with, endorsed by or sponsored by the makers or
publishers of Richard Burns Rally, by RSF, or by the authors of any stage. "Richard Burns Rally" and other names are
used only to say which files the tool reads.

The repository contains **no game content**: no meshes, textures, sounds, stages or other assets, and no output of the
converter. You need your own copy of the game and of every stage you convert. A converted stage is a derived work of the
original: it carries the rights of its authors, so check the terms of the stage and of the game before sharing it. The
tool refuses protected files and never decrypts them.
