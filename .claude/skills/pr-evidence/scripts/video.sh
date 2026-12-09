#!/usr/bin/env bash
# Turn a Playwright WebM recording into what a PR body needs: an MP4 to link to, a GIF that plays inline, and a contact
# sheet (16 frames across the recording, in a grid) so you can check the recording without watching it.
#
#   video.sh <in.webm> <out-prefix> [start] [end]
#
#   start, end   trim, in seconds or hh:mm:ss (cut a wait at the start or a bad tail). Say what you cut in the PR.
#
# Writes <out-prefix>.mp4, <out-prefix>.gif, <out-prefix>-frames.png and prints each file's duration and size.
# Put the contact sheet next to the run, not in the published folder.
set -euo pipefail
in="${1:?usage: video.sh <in.webm> <out-prefix> [start] [end]}"
out="${2:?usage: video.sh <in.webm> <out-prefix> [start] [end]}"
trim=()
[[ -n "${3:-}" ]] && trim+=(-ss "$3")
[[ -n "${4:-}" ]] && trim+=(-to "$4")

ffmpeg -loglevel error -y ${trim[@]+"${trim[@]}"} -i "$in" -vf "scale='min(1280,iw)':-2" \
  -c:v libx264 -pix_fmt yuv420p -movflags +faststart "$out.mp4"
ffmpeg -loglevel error -y -i "$out.mp4" \
  -vf "fps=8,scale='min(960,iw)':-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer" \
  "$out.gif"
# 16 frames spread over the whole recording, in a 4x4 grid
dur="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$out.mp4")"
ffmpeg -loglevel error -y -i "$out.mp4" -vf "fps=16/${dur},scale=480:-1,tile=4x4" -frames:v 1 "$out-frames.png"

for f in "$out.mp4" "$out.gif"; do
  d="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f" 2>/dev/null || echo '?')"
  printf '%s  %.1fs  %s\n' "$f" "${d:-0}" "$(du -h "$f" | cut -f1)"
done
echo "$out-frames.png  (contact sheet: 16 frames across the recording; look at it before publishing)"
gif_bytes="$(stat -c %s "$out.gif" 2>/dev/null || stat -f %z "$out.gif")"
(( gif_bytes < 10000000 )) || echo "warning: the GIF is over 10 MB; trim the recording or lower fps/scale" >&2
