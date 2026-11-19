---
name: level-design
description: Designing Unreal levels as JSON specs for a UEAIO target project - layout before actors, areas and paths, placing modular kit pieces on a grid from catalog bounds and pivots, lighting a level so it renders, gameplay actors, screenshot bookmarks with look-at camera rotations, and the screenshot review checklist. Use when writing or reviewing Specs/levels or Specs/screenshots, or judging rendered level screenshots.
---

# Level design from specs

The world-builder writes the spec; `editor-automation` builds it with the project's level script (format in the project's level ADR, usually `Specs/levels/*.json` with `map`, `worldPartition`, `actors[]`). Match the existing specs: the script ignores or rejects fields it doesn't know.

## Units and axes

- Centimetres. X forward, Y right, Z up. `rotation` is `[pitch, yaw, roll]` in degrees; yaw 0 faces +X, yaw 90 faces +Y.
- A mannequin is about 180 cm tall, a doorway 220–260 cm, a corridor at least 300 cm wide for a third-person camera; if the game has melee fights, a room for one at least 1200 × 1200 cm. The camera boom needs headroom: interior ceilings 400 cm or more.
- `/Engine/BasicShapes/Cube` is 100 cm with its pivot at the centre. `scale [40, 40, 0.2]` at `z = -10` makes a 40 m floor whose top is at z = 0.

## Layout before actors

1. **Purpose and flow.** List the areas, each with its purpose (spawn, village square, market, combat zone, dungeon entrance, corridor, boss room), its rough size, and how the player gets from one to the next. Keep one clear main path. Side areas hang off it.
2. **Sketch on a grid.** Give every area a rectangle in world coordinates (min and max X/Y). Keep areas from overlapping unless they are meant to. The player start sits at the beginning of the main path, facing it.
3. **Gameplay spaces the game needs** (only if its ADRs or the request call for them). Combat zones, for example, are open, flat floors with cover the player can walk around. Enemies stand at least 700 cm from the player start and far enough from walls for the AI to move. Use the project's enemy class from its ADRs.
4. **Landmarks and sight lines.** Something tall or distinctive (a well, a tower, a lit doorway) should be visible from each area's entry, so the screenshots read.
5. Only then write the actors, area by area, with `folder` = `<Level>/<Area>[/<Group>]`.

## Modular kits

- Take `bounds` (full size in cm), `pivot`, `boundsOrigin` and `snap` from `search_catalog` rows (never read `Catalog/assets.json` whole), looking pieces up by `path` (names repeat across packs). If `snap` is missing, use the most common wall width.
- **Pivot math.** Every mesh's bounds centre is at actor location + `boundsOrigin` (catalog, in cm). To put a piece's bounds centre at C, place the actor at C − `boundsOrigin`; to put its bottom on floor height F, the actor's z is F − (boundsOrigin.z − bounds.z / 2). This is the general rule and the only one that works for `offset-*` pivots: kits exported from Blender with world positions baked in have origins metres away from the mesh. For a `bottom-center` pivot, place the piece at the cell centre with z = floor height. For a `corner` pivot, place it at the cell's min corner, and remember that rotating it 90° swings it around that corner: add the piece's width along the new axis. When in doubt, use the pack's demo map (`query_assets`), or place one piece and check the screenshot before tiling.
- Floors tile edge to edge: position = origin + i·snap. Walls sit on cell edges, rotated 0/90/180/270. Corners get corner pieces where the kit has them.
- Keep floor tiles in one plane (same z). Two meshes in the same plane flicker in screenshots.
- Labels encode the cell, so they are stable and unique: `Floor_03_07`, `Wall_N_03`, `House_Smith`. The builder keys actors by label, so a duplicate label means one actor is lost.
- Large areas: many identical pieces are fine in a spec. When the count grows past a few hundred, say so in the report, because instancing or World Partition is a project decision (ADR).

## Lighting so it renders

- **Outdoors:** a DirectionalLight (pitch −35 to −50) and a SkyLight. Add SkyAtmosphere and ExponentialHeightFog if the project's specs use them.
- **Indoors / dungeon:** the sky doesn't reach in. Use point lights every 600–1000 cm along corridors and in rooms (mesh torches from the catalog plus a PointLight at the flame), and keep a weak directional or sky light if the dungeon is open to the sky.
- **Screenshots** use manual exposure from the screenshot spec (pilot ADR-0005 pattern). A scene lit for auto-exposure can come out black or white at a fixed exposure, so check the first captures and adjust light intensity, not exposure, to match the other levels.
- Always add a PlayerStart. `check_level_spec` warns about a missing light or PlayerStart.

## Screenshot bookmarks

- `overview`: high and outside the level, looking down at about 35–50° over the whole layout. Add one bookmark per area, at eye or shoulder height (150–450 cm above the floor), looking at the area's landmark.
- **Look-at rotation** from camera C to target T: d = T − C, yaw = atan2(d.y, d.x), pitch = atan2(d.z, √(d.x² + d.y²)), both in degrees, with roll 0. A camera looking down has a negative pitch.
- Keep cameras outside geometry: in open air, or inside a room more than 100 cm from walls. A camera inside a wall renders a single flat colour and fails the blank check.
- Use the resolution and exposure of the project's other screenshot specs, so images compare.

## Review checklist (open every PNG)

For each image, answer:
- Is it lit? An all-black or all-white image, or one where only the sky shows, means a lighting or exposure problem.
- Are the expected areas and landmarks there and recognisable from this bookmark?
- Missing meshes, or checkerboard/default material (the WorldGridMaterial grid) where a pack material should be?
- Gaps or overlaps between modular pieces, flicker from coplanar meshes, pieces rotated wrong?
- Anything floating, sunk into the floor or clipping through walls?
- Can you see the player path? Are the gameplay spaces (a combat zone, if any) open?
- Do the assets match each other in style and scale (a house smaller than the mannequin, a mix of two kits that clash)?

Write a verdict per image: OK, or the problem with where it is and its likely cause (spec placement, lighting, missing asset, pack material).
