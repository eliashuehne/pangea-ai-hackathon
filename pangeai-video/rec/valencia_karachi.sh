#!/bin/sh
# The film's one clip: the long shot of Valencia (clips/valencia_full.mp4, cut by cut_long_shot.py from
# rec/valencia_full.takes.json) from 0.8 s, then a dissolve of 0.8 s into Karachi (take e5 of the
# recordings of 6 December, 1.7 to 8.5 s). 50.2 s, 1920x1080, 60 fps.
# usage: sh rec/valencia_karachi.sh <valencia_full.mp4> <e5-karachi-film.mp4> <out.mp4>
set -e
ffmpeg -loglevel error -y -i "$1" -i "$2" -filter_complex \
 "[0:v]trim=start=0.8,setpts=PTS-STARTPTS,fps=60,setsar=1,format=yuv420p[v];\
  [1:v]trim=start=1.7:end=8.5,setpts=PTS-STARTPTS,fps=60,scale=1920:1080:flags=lanczos,setsar=1,format=yuv420p[k];\
  [v][k]xfade=transition=fade:duration=0.8:offset=43.4[o]" \
 -map "[o]" -c:v libx264 -crf 16 -preset medium -pix_fmt yuv420p -movflags +faststart -an "$3"
