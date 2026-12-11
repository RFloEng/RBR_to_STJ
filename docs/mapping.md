# RBR → STJ mapping

How `rbr2stj` turns Richard Burns Rally stage files into STJ v0.3 (v0.4 for a BTB package with both directions). Format facts come from the reRBR notes
(`notes/formats.md`, `notes/btb.md`) and the STJ spec and its accepted proposal `stj_lessons_from_rbr_proposal.md`.
Each reader's docstring cites the exact note. The answers to the open questions of `PLAN.md` §7 are in
[Open questions](#open-questions-answered) with their evidence.

## Frames and units

| Source | Frame | To STJ (right-handed, Z up, metres) |
|---|---|---|
| `.trk`, driveline, `.col`, `.fnc` | right-handed, Z up | unchanged |
| `.lbs` | left-handed, Y up (the `.trk` frame with y and z swapped) | `(x, y, z) → (x, z, y)`; triangles reversed |
| BTB `.x`, `.xform`, `spawn.ini` | Direct3D: left-handed, Y up, row vectors `p·M`, translation in elements 12–14 | `(x, y, z) → (x, z, y)`; triangles reversed |
| BTB `driveline.ini` | Z up like `.trk` | unchanged |

- A car heading `yaw` about lbs/D3D Y (forward `(sin yaw, 0, cos yaw)`) becomes STJ heading `π/2 − yaw`.
- Reversing the winding after the axis swap keeps the outward normals right; classic `.col` winding is kept as stored.
- When any driveline coordinate exceeds 10 km the whole stage is re-centred on the driveline centroid and
  `environment.origin_offset` is written (`x_original = x + origin_offset`).
- The first driveline point's stored distance is subtracted from every `s` (`x_rbr.chainage_offset` keeps it).

## Reference line, timing, notes

| RBR | STJ | Notes |
|---|---|---|
| driveline points | `reference.centerline.points` | |
| driveline `distance` | `reference.centerline.chainage` | defines `s`; falls back to recomputed arc length (and says so in `lost`) if it is not strictly increasing |
| driveline `tangent` | `reference.centerline.tangents_out` / `tangents_in` | one per segment, written as stored (`tangents_in[i + 1] = tangents_out[i]`), so the game's own curve is reproduced exactly (spec 7.1). BTB stores about unit-length directions: they are scaled to the chord of their segment (`diagnostics.tangents_scaled_to_chord`); raw copy in `x_rbr.tangents_raw` |
| no width | `centerline.width {3.5, 3.5, _est}` | placeholder |
| marker `0x15` / `0x16` / `0x17` / `0x18` | `timing.start` / `finish` / `split_points[split<n>]` / `stop` | the last key of a tag wins; at most 16 splits |
| BTB notes with tags 21–24 | the same four | BTB's `pacenotes.ini` carries the keys the plugin builds into the `.dls` |
| other keys | `race.pacenotes.notes` | table below; `x_rbr {tag, flags}` on every note; `distance_to_next` never written |
| `TrackSettings` `SunDir`, `Diffuse*`, `Ambient*` | `environment.lighting.sun.direction` (negated, axes swapped: towards the sun, Z up), `sun.color`, `ambient` | one set per weather; the first weather of the base letter is in the document, every other weather is a `weather` variant (`<name>_wx_N.usda`) patching `environment.sky` and `.lighting`, referenced by `weather_options[].variant` |
| `.dls` sound spheres | `audio.emitters[]` with no `sound`, `max_distance` = the radius word, `x_rbr` (the event name is not in the stage files) | |
| `.lbs (1,6)` objects named *CLOCK* / *FLAG* | `animated_objects[]` `kind` clock / flag, `target` = the placed prims, no `time_range`, `x_rbr` | the game's script moves them |
| copied textures | `assets[]` `{id, uri, role: texture, sha256, licence.redistributable: false, source}` | |
| `Physics/physics.lsp` surface rows + `Physics/*/tyres.lsp` | `surfaces.reference_mu` and `surfaces.library[].by_tyre_class.<class>.mu.peak` | surface `Type` (0 other, 1 gravel, 2 tarmac, 3 snow, 4 dirt, 5 grass) picks each tyre's `SFric_T<Type>`; tyre types map tarmac_dry to road, tarmac_intermediate to intermediate, tarmac_wet to wet, gravel_dry to gravel, snow to snow (gravel_intermediate / gravel_wet only in `surfaces.x_rbr.tyre_types`); `reference_mu` = the tarmac group (STJ-REF); `BumpAmplitude` / `BumpFrequency` are not mapped (the unit of the frequency is in neither the files nor reRBR); they stay raw in `x_rbr.physics`; every raw row in `library[].x_rbr.physics`. Found next to `Maps` / `RX_CONTENT`, or `--physics <folder>` |
| animation triggers | `x_rbr.triggers[] {object, s, lead}` | also plain triggers, named triggers, sound spheres, animation objects (name, ids, script names) |
| `.lbs (2,11)` / BTB `spawn.ini` | `race.spawns[start].pose` | |
| RSF `Tracks<id>.ini` | `track_info` (name, `primary_surface`, `length`, country), author | `Surface` is **0 tarmac, 1 gravel, 2 snow** (see Q-notes) |
| `TrackSettings<id>.ini` rows | `environment.weather_options[]` | only rows of letters present in the package; `variant` for the extra letters |
| `DefaultWetness` damp / wet | not mapped: no water depth is written | docs/assumptions.md, #5d |
| variant letters | `variants[]` + `<name>_<l>.usda` override layers | no `default_time` is written (docs/assumptions.md, #5c) |

### Pace-note tags → STJ

Severity: 1 = slowest short of a hairpin … 6 = fastest still called.

| Tag (left / right) | RBR call | STJ |
|---|---|---|
| 0 / 11 | hairpin | `hairpin` |
| 1 / 10 | 90 | `square` |
| 2 / 9 | K | `turn`, severity 2 |
| 3 / 8 | medium | `turn`, severity 3 |
| 4 / 7 | fast | `turn`, severity 4 |
| 5 / 6 | easy | `turn`, severity 5 |
| 26 / 25 | flat | `turn`, severity 6, modifier `flat` |
| 12 | twisty | `twisty` |
| 13 | distance call | skipped (derived), listed in `x_rbr.notes_skipped` |
| 14 / 15 | narrows / wide out | `narrows` / `widens` |
| 16 | over crest | `crest` |
| 17 | ford | `water` |
| 18 | caution | `caution` |
| 19 / 20 | bump / jump | `bump` / `jump` |
| 21–24 | start / finish / split / end | timing, not notes |
| 27 / 28 | bridge / go straight | `bridge` / `straight` |
| 29 / 30 / 31 | keep right / left / middle | `other` + `direction` (not for middle) + `call` |
| 32 | caution water | `water` + modifier `caution` |
| ≥ 0xfea (plugin settings) | CALLOUT_*, INTO, AND ... | skipped, listed in `x_rbr.notes_skipped` |

Flag bits → modifiers: `0x1` narrows, `0x2` widens, `0x4` tightens, `0x20` dont_cut, `0x40` cut, `0x80` tightens_bad,
`0x400` long, `0x2000` maybe, `0x10` `x_flag_0x10`, `0x800` `x_plus`, `0x1000` `x_minus`. `0x100`, `0x8` (take) and the
extended-id bit `0x4000` stay in `x_rbr` (`unmapped_flags`, `extended_id`). `call` keeps the original wording
(`K left`, `medium right long`).

## Collision, surfaces, water

- **Mesh**: `.col` cells are merged into one USD `Mesh` (vertices stay per cell, no cross-cell welding). A later cell on
  the same graft overwrites an earlier one, as the game does (counted in `lost`).
- **Surface under a contact**: the game blends two surfaces per contact: `surface = cells[floor(16·a)]` of `.mat` run
  `mat[0]` / `mat[1]` (`a` the interpolated per-vertex nibble / 15), weighted by `attr A / 31`.
  We sample that at the three corners and keep the three strongest surfaces per face (`vertex_top3`): uniform int
  primvars `stj_surf_layers_<state>_0..2` and a `faceVarying` float2 `stj_surf_weights_<state>`; `contact: blend`.
  A surface change inside one triangle is reduced to its corner values (`lost`).
- **States**: one `surfaces.maps[]` entry per `.mat` entry selected by the first entry whose name contains the wear word
  (new/normal/worn) and the wetness word (dry/damp/wet). The map's `when` is on the `wear` and `wetness` signals
  (wear < 0.25 new, < 0.75 normal, else worn; the same cuts for wetness). Identical states merge into one map
  (`any` of their conditions; one unconditional map when all nine are equal). BTB has no states (nine identical entries).
- **Library**: `surfaces.library["rbr_<name>"]` per id used, `class` from the name (`Gravel*` gravel, `Tarmac*` asphalt,
  `Grass*` grass, `Dirt*`/`Rough*` dirt, `SnowOn*`/`Snowwall*` snow, `Rock*` rock, `Water_Surface` water, `Metal*` metal,
  trees/trunks/bushes `other` with `impact.response` rigid/soft/bendable), `_est: true`, `x_rbr {id, name}`.
  **No grip numbers**: they live in NGP/`physics.lsp`. `--surface-table` merges user numbers per id or name.
- **Water**: list A quads → `water.bodies[puddle]` with `when wetness ≥ 0.5`; list B quads → `ford` (a path body, width =
  short side, depth 0.15 m `_est`) when the reference line passes through the quad, else `pond` (polygon, `level` = mean z).
- **Brake wall** → `edges[kind: invisible]`: items without flags `drag` (`drag_coefficient` 0.5, `_est`, a placeholder: the
  files hold no number), bit 14 `sensor`, bit 15 `respawn`; consecutive equal items merge; `t`/`s` by projection onto the
  reference line. The reading "item k = the segment between point pairs k and k+1" is inferred (no retail file at hand).
- **BTB**: objects with `CollisionModel=0` and `Visible` ≠ 0 give faces (one copy per `.xform` matrix); surface per vertex
  = `mat.ini` map row 0 cell `int(u·15) & 15`, map chosen mesh material → `materials.ini` section → `diffuseTexture`
  base name → first map whose `texture=` matches (0 if none). `CollisionModel` 1/2 → static box props sized by `colBox`
  (x ± a/2, y ± c/2, z from −0.05·b to b; scale grouped into prototypes, heading from the matrix, tilt dropped and counted).

## Scenery, fences, visual geometry

| RBR | STJ |
|---|---|
| `.trk (3,0x16)` kind 1 cone, 2 block, 7 log | `scenery.prototypes` class `prop`, `physics.mode: movable` with an estimated mass (`_est`) |
| kind 3 sign, 6 banner | class `sign`, `breakable` |
| kind 8 log pole / 9–10 fence bar, pole | class `pole` / `fence` (props, not edges: placements carry no `s`) |
| kind 0 static, by surface id | `bush` / `tree` (trunk collision) / `rock` / `pole` / `prop`; `Bendable_Tree` → `physics.mode: bendable` (stiffness `_est`) |
| `.fnc` group | `edges[kind: barrier]`, `style` tape (height 0.074) or fence (0.9), `tearable` from the type table, posts in `x_rbr` |
| BTB `.x` + `.xform` | `meshes/<name>_visual.usda`: one prototype `Mesh` per `.x` under a `PointInstancer` (a plain transform for one placement); materials named after the `materials.ini` section with `stj:diffuseTexture`; the image from `Textures.zip` is copied unchanged to `textures/` and bound (UsdPreviewSurface + UsdUVTexture, cut-out opacity when it has alpha); `LODIn/LODOut` as `stj:lodIn/lodOut` and in `x_btb.objects` |
| classic `.lbs (1,0)` | `meshes/<name>_visual.*`: a `Mesh` per (block, view slot), a `GeomSubset` + material per render chunk (texture 0 shaded, a second texture copied and recorded as `stj:texture2File`), `st`, `st1`, `st_specular`, `st_shadow`, normals (slots 6, 8) and `displayColor` (baked light, never applied to the material); far-LOD chunks (draw list 3) in `<name>_visual_lod1.*`, a `lod` mesh of the near one (`switch_distance` 600 m, the renderer's documented value); the mesh entry carries `baked.vertex_colour {displayColor, light}`; cutout materials make their mesh `doubleSided` (spec 7.7) |
| classic `.lbs (1,1) (1,3) (1,6) (1,7) (1,8)` | `meshes/<name>_extras.*` (lanes, interactive, clouds, sky), `<name>_reflection.*` (a mesh with `reflective: true`) and `<name>_water.*` (a non-physical `water.bodies[]` entry, `physical: false`): object lanes (trees, grass; alpha test 60/255), the stage's sky dome (`SUPERBOWL.KSH` backdrop), interactive objects (a class prototype per draw plus one referenced Xform per stored matrix), reflection and water faces; unknown words, keys and boxes kept in `stj:extra` |
| shared `Clouds.lbs`, `skyboxes.lbs` | `meshes/<name>_clouds.*`, `_skyboxes.*`: every cloud / sky mesh; only the one the first weather's `CloudName` / `SkyboxName` selects is visible |
| textures | `textures/`: the original `.dds`/`.tga` bytes (never re-encoded) found by base name in the stage's `*_textures.rbz`, the remap targets, other texture sets in `Maps`, dry and unworn (`normal`) first; `--no-textures` switches it off |

## Package layout

See `README.md`. The root layer is Z-up, 1 m per unit, references the mesh layers under `/track`, and carries the
STJ document in `customLayerData["stj"]`. Mesh layers are `.usda` up to 50,000 faces and `.usdc` above (`--mesh-format`).

## Open questions answered

1. **Tangent scaling.** *Per segment.* The game builds the driveline with a cubic Hermite spline that uses the stored
   tangent unscaled: reRBR `crates/rbr-physics/src/ngp/drive_line.rs` `hermite_point`
   (`p0·(2t³−3t²+1) + v0·(t³−2t²+t) + p1·(−2t³+3t²) + v1·(t³−t²)`) and `engine_driveline/drive_line.rs` `hermite`. That is
   exactly STJ's `dP/du` over a segment, so tangents are written as stored. Every conversion records
   `x_rbr.diagnostics.tangent_to_chord_ratio {min, median, max}` (the validator warns outside 0.3–3), so a real stage
   confirms it at once. Test: `test_line_chainage_and_tangents`.
2. **Driveline `distance`: 3D or x/y.** **Still open: needs real data.** Without a game file the stored distance cannot be
   compared with a real stage's geometry. It is kept as the chainage (which defines `s`), and every conversion writes
   `x_rbr.diagnostics.chainage_vs_geometry {stored_length, xy_length, length_3d}`: the first real stage answers it. STJ's
   validator compares chainage against the x/y length with a 1 % tolerance. Test: `test_open_question_2_...`.
3. **Handedness.** `.trk`, driveline, `.col` and `.fnc` are the STJ frame already; `.lbs` is `.trk` with y/z swapped and
   left-handed (formats.md "Stage geometry"); BTB objects and spawn are D3D (btb.md "Drawing" → "Frame": the evidence is
   the placement boxes enclosing the driveline once `(x, z, y)` is applied, and the spawn lying ahead of `K0` along its tangent).
   Internal check built into every conversion: each left/right note is compared with the heading change of the line
   after it (`x_rbr.diagnostics.pacenotes.direction_vs_geometry {agree, disagree, unclear}`); a mirrored stage would show
   `disagree ≫ agree`. On the synthetic stage a left bend carries left notes and positive `t` is on the left
   (`test_left_bend_gives_left_note_and_handedness_checks_out`, `test_mirrored_stage_is_flagged`,
   `test_refline_projection_and_left_positive_t`). The synthetic check is circular for the frame itself; the real
   evidence is the btb.md note and the diagnostic on real stages.
4. **Surface id table.** The id column of `crates/rbr-formats/src/lsp_keys.rs` (`MaterialManager` keys) and the id rows
   of `data/physics-lsp-fields.md` agree on all 134 entries (`python tools/extract_surface_ids.py` prints
   `differences: {}`). `readers/surfaces_table.py` is generated from them.
5. **Pace-note tags 29–31 and 15.** 29 keep right, 30 keep left, 31 keep middle: reRBR `rbr-gameplay/src/markers.rs`
   `slot_word_id` maps them to bank words `0x34 KEEPRIGHT`, `0x35 KEEPLEFT`, `0x36 KEEPMIDDLE` (`rbr-sound/src/data.rs`).
   Tag 15 maps to word `0x2d WIDEOUT` → STJ `widens`. Also from there: 25 = flat **right**, 26 = flat **left**, tag 32
   shares word `0x13` with caution. Test: `test_keep_calls_order_and_caution_water`.
6. **`.fnc` fence types.** The file's fence type indexes the 15-row table `TYPES` (`g_fenceTypes`) in reRBR
   `rbr-render/src/fences/cloth/mod.rs`: height 0.074 m is a tape (types 0, 1, 4, 6, 8, 10, 12, 13, 14), 0.9 m a net/fence
   (2, 3, 5, 7, 9, 11); the row's flag (non-zero) makes the spans tear (all but 2, 3, 12, 13, 14). STJ has one fence style,
   so nets are `fence`. Caveat: this reads the renderer's table, not a documented file field.
7. **Variants across M/N/E/O.** *Handled either way; the real ratio needs real data.* Each letter is converted on its own.
   If a letter's `.col` and `.mat` (resp. `.trk`, `.lbs` + `.ini`) are byte-identical to the base's, the mesh layer is
   reused and the override patch holds only presentation (`test_open_question_7_identical_files_share_the_mesh`);
   otherwise it gets its own mesh and the patch is the RFC 7396 difference of the two documents
   (`test_all_variants_make_override_layers`). For BTB stages the five files are shared by construction (btb.md "Playing":
   one variant, the files do not depend on the weather).
8. **Size.** Measured on a synthetic strip (regular data, so a lower bound for compression), 64,872 collision
   triangles, nine surface states: `.usda` 21.7 MB, `.usdc` 2.1 MB; one state: `.usda` 4.6 MB, `.usdc` 2.1 MB.
   Conversion 7 s (≈ 110 µs per face, nine states). Extrapolated to a 1 M-triangle `.col`: `.usdc` tens of MB, `.usda`
   ≈ 330 MB, minutes to convert. The default mesh format is therefore `.usdc` above 50,000 faces (root layer always `.usda`),
   and `--surface-states default` writes one state when nine are too many.
   (Decision: nine primvar sets in one mesh, not one map plus override files; the measurement above is the cost.)

Further format notes found while building:

- `Tracks<id>.ini` `Surface` is 0 tarmac, 1 gravel, 2 snow in reRBR's parser (`rsf/stages.rs`); `PLAN.md` had 0 gravel,
  1 tarmac. We follow the parser. BTB `track.ini` uses the word `physics=gravel|tarmac|snow`.
- An obscured `.lbs` (`21 19 19 19`, RSF stage 500) is refused like an encrypted file.
- `.dls` animation sets are found by name (`Driveline`, case-insensitive), not by position.
- BTB `length=` may use a decimal comma; it is informational, so the stage length comes from the line instead.

## `lost`: what is dropped

Every conversion lists these in `_metadata.provenance.converted_from[].lost`; stage-specific lines are appended.

- Tyre wear (`WearFtr`, `WetnessWearFtr`): the factor is `(WearFtr - 1) * wear + 1` on the friction, but STJ has no tread-wear slot, so it stays in `x_rbr`. `myStatic`, `SoilThickness`, `SinkFactor`, `RollingResistance` are one default on 148 of 149 rows (no real soil data), so they stay in `x_rbr` only; car physics and the NGP tyre model are not STJ
- NGP ruts and deformation state (runtime state, not in the stage files)
- RBR shaders: classic keeps the baked vertex colour as `displayColor` (not applied); the exact blend of the two textures and the specular power and colour are not reproduced (the second texture is copied and recorded). BTB: effect and technique names are kept; the extra UV sets of the `.x` (`DeclData` texcoords, `FVFData`) are primvars `st1`, `st2`, ... (bump, specular, multiplier, additive, lerp in the order of the effect) and the blend weight is `stj_blend`; bump goes to `normal` and specular to `specularColor` (roughness from `SpecularPower`, `SpecularColor` recorded, not multiplied); the second-diffuse lerp, multiplier and additive maps have no UsdPreviewSurface input, so they are copied, recorded and written as a MaterialX network on `outputs:mtlx:surface` (OpenPBR; `mix(diffuse, secondDiffuse, stj_blend)`, `diffuse * multiplier + additive`; a derived view inferred from the effect name, not rendered in a viewer, ignored by Blender 5.2)
- Scripted objects that are not people or vehicles of the event (birds, deer, start and finish scenes), their Lua scripts and animations (names only, in `x_rbr`)
- Particle systems (file name only)
- Visibility cells (2,10), their visible-object vectors (2,18), containers (2,15) and the track vectors (2,16) are read and kept in `x_rbr` (the second track vector equals `SunDir`); STJ has no culling slot. Draw lists are kept as `stj:drawList` / far-LOD meshes
- Classic vertex words past the documented offsets (kept only as the raw stride in `stj:stride`)
- Sound spheres are mapped to emitters whose event is the game's siren (`Audio/Ambient/siren.wav`, played when a replay camera cuts inside the sphere above 70 km/h); the game's other ambient sounds (wind, birds) are not stage data
- `.col` cells overwritten by a later graft; surface changes inside one triangle (sampled at the corners)
- Tilt of BTB box colliders; non-uniform scale of classic props (kept raw in `x_rbr`)
- BTB weather and sky (BTB borrows map 41's rows)
- Not converted at all: **RSF-encrypted stages** are refused

## Carried since the Blender work began

- **Shadow and specular maps (classic).** A render chunk names its `ShadowTexture<N>` (flag at 0x35, index at 0x38) and `SpecularTexture<N>` (flag 0x3c, index 0x40). `shadow_N.dat` (u32 width, u32 height, L8 texels, inside `track-NN_L_textures.rbz`) is written as a greyscale PNG with the same texels; specular maps are copied as they are. Each material binds its own pair: the shadow map's red channel to `occlusion` (read through the `st_shadow` primvar), the specular map to `specularColor` with the specular workflow (`st_specular`), and both are named in `stj:shadowMap` / `stj:specularMap`. The mesh entry's `baked.shadow_map` / `specular_map` give the first map and list all of them in `_uris`.
- **Lane sway.** `RLSingleTextureSway` vertices hold {weight 0..1, frequency, phase} at offset 24. Frequency and phase are uninitialised memory where the weight is 0, so they are read only where it is positive. Weight and phase (radians turned into turns) become the primvars `stj_wind_weight` / `stj_wind_phase` on the lane meshes, and a scenery prototype `lane_foliage` carries `wind` with the median stored frequency. The amplitude in metres is a placeholder (`_est`): the shader scale is not in the stage files.
- **Scripted objects.** The `.lbs` (2,14) load script says what an object is: spectators (`spectator_point`), marshals (`flag_post`), media and mechanics (`other`) become `marshals.posts`; the rescue helicopter becomes `marshals.vehicles`. Birds, deer and the start and finish scenes stay in `x_rbr`.
- **Wet grip.** The game's formula (reRBR `tyre/surface.rs`, `CTyre::CScratch::BlendTable`) is `SFric_T<g> + WetSlope_T<g> * |WetnessDesign - WaterFactor|`. Each surface's `by_tyre_class.<class>.mu.peak` uses its own `WaterFactor` (0 dry, 0.5, 1 wet) and a new tyre.

## Estimates and placeholders (all marked `_est`)

Brake-wall drag coefficient (0.5), ford depth (0.15 m), prop masses, bendable stiffness, surface classes. No road width,
road roughness, water depth or time of day is written. `docs/assumptions.md` records the decisions on assumed data.

## Warnings of `validate --strict` that are the game's data

Some classic stages pass the strict validator with warnings. They describe values the converter takes from the game and does
not change:

- `tangent length ... against a ... segment`: the game stores one tangent per segment and feeds it to the Hermite formula as
  it is (reRBR `drive_line.rs`), so on some stages it is far from the segment's length. BTB tangents are of about unit length
  and are scaled to the chord (`tangents_scaled_to_chord`); the stored values stay in `x_rbr.tangents_raw`.
- `physical prop ... scaled by N`: a movable or bendable prop (the trees of `.trk` placements) is placed at the scale the
  stage file gives, and its physics values are for scale 1. The scale is the game's; no mass is invented for it.
- `note more than 50 m after the finish`: a pace note the stage places beyond its finish.

## Reverse stages

RSF stores a reverse as its own folder (own `.dls`, `.trk`, `.lbs`, and a `.col` that is the forward one or a rebuilt copy). The
converter pairs it by name and checks the road the way BTB does (`btb_layouts.check_same_road`: line ends within 150 m, 99 % of the line within
5 m, at least half of the ground triangles identical), then writes a `layouts[]` entry: `direction: reverse` when the line matches
point for point, else the stage's own `reference`; timing, pace notes (`race.pacenotes`), spawn and `edges` are the reverse stage's.
Ground, props and drawn geometry are split as for BTB, into common meshes and each direction's own (`*_forward`, and `*_reverse` as
`layout_only`):

| Part | Common mesh | Default layout only | `reverse` only |
|---|---|---|---|
| Ground (`.col`, all nine states) | `collision` | `collision_forward` | `collision_reverse` |
| Props (`.trk`) | `props` (the models) | instance sets `with_mesh` | instance sets `with_mesh` |
| Drawn geometry (`.lbs` blocks) | `visual`, `visual_lod1` | `visual_forward`, `visual_lod1_forward` | `visual_reverse`, `visual_lod1_reverse` |
| Lanes, sky dome, reflection, water faces | | `visual_extras`, `visual_sky_dome`, ... | `visual_extras_reverse`, ... |

A block is identical when its vertex data, render chunks and the content of every texture it uses are equal. Wind, interactive
objects, water bodies, fences, marshals, animated objects and the global sky files exist once, from the forward stage; where the
reverse stage's own differ it is said in `provenance.lost` and `layouts[].x_rbr.not_in_package`. A reverse whose ground was
rebuilt (under half of the triangles identical) stays a separate package. A variant letter of such a package must have the same
`.col`, `.mat`, `.trk`, `.lbs` and `.ini` as the base, and shares its meshes. `--no-layouts` keeps the folders apart. Of the eleven
reverse pairs in `Maps`, seven with a rebuilt `.col` are encrypted by RallySimFans and are not converted.

### BTB: one package for both directions (STJ 0.4)

BTB ships each direction as its own folder, with the whole venue in both and differences between them. `rbr2stj btb` pairs a
folder with a sibling named like it plus `II`, `R`, `Reverse`, `Rever` or `Rev` (`--reverse` names one directly,
`--no-layouts` turns this off). The name only proposes the pair. It is merged when its line starts and ends within 150 m of
the other's end and start, 99 % of the forward line lies within 5 m of it, and at least half of the forward ground
triangles are identical in it. These thresholds decide only whether two folders share a package, never what is written.

| Part | Common mesh | Default layout only | `reverse` only (`layout_only`) |
|---|---|---|---|
| Ground | `collision` | `collision_forward` | `collision_reverse` |
| Drawn objects | `visual`, `vegetation` | `visual_forward`, `vegetation_forward` | `visual_reverse`, `vegetation_reverse` |
| Box colliders | `props` (the models) | instance sets `with_mesh` a forward mesh | instance sets `with_mesh` a reverse mesh |

Identical means equal as written: a triangle's corners (4 decimals), winding, and the surfaces and weights at each corner;
a placement's matrix, model (vertices, faces, UV sets, blend weights, material definitions, texture bytes) and LOD
distances. A different LOD distance is enough to keep a placement apart. Object numbers and `.x` file names belong to the
exporter and are not compared: common items carry the forward ones, and the reverse stage's object list is in
`layouts[].x_rbr.objects`. A common object that its other stage placed only once may be written as an instance, whose
orientation USD stores in half precision. Textures with equal bytes are written once; the same name with other bytes gets a
suffix. The document declares STJ 0.4, `_metadata.provenance.converted_from` has one entry per source folder, the root USD
layer keeps the `*_reverse` prims inactive and the `.blend` hides their collections. BTB coordinates of the reverse folder
use the forward folder's origin shift.

## Ledger

Every package carries `ledger.json`: the source files (path and SHA-256) and one entry per kind of value of the STJ document,
with its origin: `extracted` (read as stored: source file and locator), `derived` (computed: from what, by which formula),
`assumed` (a rule of ours the user approved: the row of `docs/assumptions.md`) or `tool` (written by the converter). The entries
come from the rule table in `src/rbr2stj/ledger.py`; an entry's pointer uses `*` for an array index or a table key, and a
verbatim `x_rbr` / `x_btb` block or a numeric array is one value. `rbr2stj` runs the coverage test after every package (every
value covered, every entry used, every source present) and prints the result; `tools/check_ledger.py` of the rigorous-conversion
skill gives the same answer and also re-hashes the sources. Values of the variant layers are patches of the base document and
are not listed. `x_rbr` mixes raw stage values with the converter's own diagnostics, so it is one `tool` entry that says so; the
ledger does not separate them. A two-direction package lists the reverse stage's files as `rev_<id>` and uses them for the
layout's values.
