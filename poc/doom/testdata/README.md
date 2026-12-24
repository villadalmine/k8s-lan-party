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
| `agent-death-frags-10.rgb.gz` | 2026-12-24, the agent's own screen in the match of v0.19's page: the red of its death over the status bar; the frags are 10 and were read as 40 (#214) |
| `house-robot-a-team-mate.rgb.gz` | 2026-12-21, a team deathmatch on a workstation (#133): a teammate at arm's length, in the magenta client.sh asks for |
| `house-robot-a-team-foe.rgb.gz` | the same match: a foe down the corridor, in the default green |

The `a` frames have no enemy in sight (none in the 24 taken); `test_brain.py` uses a synthetic frame for it and says so.

## `stfont.json` (#130)

The status bar's fonts for `poc/test_perception.py`, extracted from FreeDM 0.13.0's `freedm.wad` with `perception.py font` (the same
glyphs the robot reads from the WAD in its image): `STTNUM0`-`STTNUM9`, `STTMINUS`, `STYSNUM0`-`STYSNUM9`, each pixel with its colour
from `PLAYPAL`. Freedoom is BSD-3-Clause (the Freedoom project; its licence in the image at `/opt/licenses/`). With `PERCEPTION_WAD`
naming a `freedm.wad`, the test checks this file is that WAD's.

The values the test expects of the recorded frames were read by eye from the pictures: `a3`, `a4`: ammo 40, health 100 %, frags 0,
armour 0 %; `a6`, `a8`: ammo 40, health 55 %, frags 1, armour 0 %; all four: bullets 50/200, shells 40/50, rockets 0/50, cells 0/300.

`foe-far`, `foe-body` (#188): from a local deathmatch of two robots, foes drawn in magenta: one standing down the corridor, and one dead on
the floor, which keeps its colour (`poc/test_aim.py`).
