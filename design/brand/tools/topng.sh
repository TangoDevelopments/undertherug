#!/bin/zsh
# usage: topng.sh SRC.svg OUT.png W H  (renders via Quick Look inside a square frame, centre-crops with sips)
src=$1 out=$2 w=$3 h=$4
s=$(( w > h ? w : h ))
x=$(( (s - w) / 2 )); y=$(( (s - h) / 2 ))
tmp=$(mktemp -d)
inner=$(sed "s/^<svg /<svg x=\"$x\" y=\"$y\" /" "$src")
print -r -- "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"$s\" height=\"$s\" viewBox=\"0 0 $s $s\">$inner</svg>" > $tmp/f.svg
qlmanage -t -s $s -o $tmp $tmp/f.svg >/dev/null 2>&1
sips -c $h $w $tmp/f.svg.png --out "$out" >/dev/null 2>&1
rm -rf $tmp
