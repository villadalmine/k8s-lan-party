#!/usr/bin/env bash
# The detector's data (#134), made on this machine with podman and nothing else: matches between the house's own robots, each one's demo
# recorded by its own client, then every demo played twice (replay.py) into pairs of pictures: what the robot saw, and what each pixel is.
#   poc/doom/detector/dataset.sh <dir> [matches at once: 2] [plays at once: 6]
# About 20 minutes of matches and an hour of plays on 16 threads. What is there already is not made again.
#   <dir>/demos/<map>-<run>/<robot>-1.odd, <dir>/wads/{real,lab}/freedm.wad, <dir>/pairs/<map>-<run>-<robot>.pairs
# Then: train.py <dir>/pairs poc/doom/detector/detector.onnx
set -euo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; DOOM="$(dirname "$D")"
OUT="$(mkdir -p "${1:?a folder for the data}" && cd "$1" && pwd)"; MATCHES="${2:-2}" PLAYS="${3:-6}"
IMAGE="$("$DOOM/build.sh" --name)"
podman image exists "$IMAGE" || { TAR="$("$DOOM/build.sh" | tail -1)"; podman image exists "$IMAGE" || podman load -q -i "$TAR" >/dev/null; }   # it builds nothing when it has the tarball
export IMAGE OUT
mkdir -p "$OUT"/{demos,wads,pairs,tool}
cp -r "$DOOM"/. "$OUT/tool/"   # a copy: an edit in the middle of the hour changes nothing
# the robot's client records its match; the server plays the map asked for
python3 - "$OUT/tool" <<'P'
import sys
from pathlib import Path
for name, old, new in (("client.sh", " -connect ", ' +cl_autorecord 1 +cl_netdemodir /demos +cl_netdemoname "$NAME-1" -connect '), ("server.sh", "+map MAP15", "+map $MAP")):
    f = Path(sys.argv[1]) / name
    s = f.read_text()
    assert s.count(old) == 1, (name, old)
    f.write_text(s.replace(old, new))
P
chmod -R a+rX "$OUT/tool"; chmod 777 "$OUT/pairs"
[ -s "$OUT/wads/lab/freedm.wad" ] || {
  podman run --rm --security-opt label=disable --entrypoint cat "$IMAGE" /opt/wad/freedm.wad >"$OUT/wads/freedm.wad"
  python3 "$D/labels.py" wads "$OUT/wads/freedm.wad" "$OUT/wads"; }

match() { # <run> <map> <seconds> <brain[:skill]>...
  local run=$1 map=$2 secs=$3 i=0 b r n to; shift 3
  to="$OUT/demos/$map-$run"; n="det-rec-$map-$run"
  [ ! -s "$to/robot-a-1.odd" ] || return 0
  mkdir -p "$to"; chmod 777 "$to"
  local m=(--security-opt label=disable) f w=()
  for f in "$OUT"/tool/*.{sh,py}; do m+=(-v "$f:/usr/local/bin/$(basename "$f"):ro"); done
  podman run -d --rm --name "$n" "${m[@]}" -e GAME=dm -e MAP="$map" "$IMAGE" server.sh >/dev/null; sleep 2
  for b in "$@"; do
    r=(a b c d); r=${r[$i]}; w+=("$n-$r")
    podman run -d --rm --name "$n-$r" --network "container:$n" "${m[@]}" -v "$to:/demos" -e BRAIN="${b%%:*}" -e SKILL="$(expr "$b:hard" : '[^:]*:\([a-z]*\)')" \
      -e PATTERN="$(expr "abca" : ".\{$i\}\(.\)")" -e DISPLAY_NUM=$((91 + i)) "$IMAGE" client.sh 127.0.0.1 10666 "$secs" "robot-$r" >/dev/null
    i=$((i + 1))
  done
  timeout $((secs + 90)) podman wait "${w[@]}" >/dev/null 2>&1 || true
  podman stop -t 2 "$n" >/dev/null 2>&1 || true
  echo "$map-$run: $(find "$to" -name '*.odd' | wc -l) demos"
}
play() { # <demo>
  local n; n="$(basename "$(dirname "$1")")-$(basename "$1" -1.odd)"
  [ ! -s "$OUT/pairs/$n.pairs" ] || return 0
  podman run --rm --name "det-play-$n" --security-opt label=disable -v "$OUT:/data:ro" -v "$OUT/pairs:/pairs" "$IMAGE" sh -c \
    "python3 /data/tool/detector/replay.py '/data/${1#"$OUT"/}' /data/wads '/pairs/$n.part' && mv '/pairs/$n.part' '/pairs/$n.pairs'" | tail -1
}
export -f match play
{ for r in 1 2 3 4 5; do echo "$r MAP15 150 tactical:normal tactical:hard tactical:easy pattern"; done   # the house's map
  for m in 01 03 05 07 09 11 13 18 22 25; do echo "1 MAP$m 90 pattern pattern reflex pattern"; done         # and ten more, so it learns the things and not one map
} | xargs -P "$MATCHES" -I{} bash -c 'match {}'
find "$OUT/demos" -name '*.odd' | sort | xargs -P "$PLAYS" -I{} bash -c 'play {}'
