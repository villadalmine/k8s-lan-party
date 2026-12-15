# Recorded frames for `poc/test_brain.py` (#121)

Real frames of the house match, as robot-a saw them: the week demo's spectator that follows robot-a (`mesh host house frame`,
2026-12-02, Odamex 12.3.0 on FreeDM MAP15), decoded to 320x200 rgb24 and gzipped. Each is a robot's own view plus the spectator's name
label (`ROBOT-A`, a few grey pixels under the crosshair). No player is in any of them.

| File | What it shows |
| :--- | :--- |
| `house-robot-a-a3.rgb.gz`, `house-robot-a-a4.rgb.gz` | a corridor, then a few seconds later another view: the picture changed |
| `house-robot-a-a6.rgb.gz` | facing a wall at close range |
| `house-robot-a-a8.rgb.gz`, `house-robot-a-a9.rgb.gz` | alive, then dead: the death screen (red, the scoreboard; the status bar is still there, tinted: ammo 5, health 0 %) |
| `house-robot-a-pickup-flash.rgb.gz` | 2026-12-15: the gold flash of "You got the rocket launcher!" over the whole screen, status bar included: ammo 20, health 100 %, frags -3, armour 0 %; counters 50/200, 20/50, 5/50 (the launcher brings 5 rockets), 0/300 |
| `house-robot-a-frags-minus-4.rgb.gz` | 2026-12-15: a real negative frag count: ammo 50, health 100 %, frags -4, armour 0 % |

An enemy in sight is not among them (none in the 24 frames taken); its test uses a synthetic frame and says so.

## `stfont.json` (#130)

The status bar's fonts for `poc/test_perception.py`, extracted from FreeDM 0.13.0's `freedm.wad` with `perception.py font` (the same
glyphs the robot reads from the WAD in its image): `STTNUM0`-`STTNUM9`, `STTMINUS`, `STYSNUM0`-`STYSNUM9`, each pixel with its colour
from `PLAYPAL`. Freedoom is BSD-3-Clause (the Freedoom project; its licence in the image at `/opt/licenses/`). With `PERCEPTION_WAD`
naming a `freedm.wad`, the test checks this file is that WAD's.

The values the test expects of the recorded frames were read by eye from the pictures: `a3`, `a4`: ammo 40, health 100 %, frags 0,
armour 0 %; `a6`, `a8`: ammo 40, health 55 %, frags 1, armour 0 %; all four: bullets 50/200, shells 40/50, rockets 0/50, cells 0/300.
