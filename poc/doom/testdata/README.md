# Recorded frames for `poc/test_brain.py` (#121)

Real frames of the house match, as robot-a saw them: the week demo's spectator that follows robot-a (`mesh host house frame`,
2026-12-02, Odamex 12.3.0 on FreeDM MAP15), decoded to 320x200 rgb24 and gzipped. Each is a robot's own view plus the spectator's name
label (`ROBOT-A`, a few grey pixels under the crosshair). No player is in any of them.

| File | What it shows |
| :--- | :--- |
| `house-robot-a-a3.rgb.gz`, `house-robot-a-a4.rgb.gz` | a corridor, then a few seconds later another view: the picture changed |
| `house-robot-a-a6.rgb.gz` | facing a wall at close range |
| `house-robot-a-a8.rgb.gz`, `house-robot-a-a9.rgb.gz` | alive, then dead: the death screen (red, the scoreboard) |

An enemy in sight is not among them (none in the 24 frames taken); its test uses a synthetic frame and says so.
