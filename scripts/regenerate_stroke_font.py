#!/usr/bin/env python3
"""Rebuild permissive stroke templates from the pinned OpenCV Hershey Simplex font.

Pass locally downloaded OpenCV 4.11.0 modules/imgproc/src/{hershey_fonts,drawing}.cpp.
No network calls, drawing corpus, or trained vocabulary is needed.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path

PINS={"hershey_fonts.cpp":"5fa0d65264f72e5b166d07973aabd49f27cc54d0074062a8efc312bf9ab95432",
      "drawing.cpp":"993d1c8e46e3b7e54ebc514f2eb3dc9436bf55a9ce2a129eb12108359a17dd14"}
ALPHABET="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./():&#,'\"%+=@*!?$;<>[]_"

def regenerate(folder: Path):
    bodies={}
    for name,expected in PINS.items():
        data=(folder/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=expected:
            raise ValueError("OpenCV stroke-font input does not match the reviewed source pin")
        bodies[name]=data.decode()
    body=bodies["hershey_fonts.cpp"].split("g_HersheyGlyphs[] = {",1)[1].split("};",1)[0]
    glyphs=[json.loads(item) for item in re.findall(r'"(?:[^"\\]|\\.)*"',body)]
    mapping=bodies["drawing.cpp"].split("HersheySimplex[] = {",1)[1].split("};",1)[0].split(",",1)[1]
    ids=[int(value) for value in re.findall(r"\d+",mapping)]
    if len(ids)!=95:
        raise ValueError("unexpected Hershey Simplex map")
    templates=[]
    for code,index in enumerate(ids,32):
        # This alternative reads the uppercase engineering alphabet. Hershey's
        # lowercase l and pipe are identical to I and cannot share that template.
        if chr(code) not in ALPHABET: continue
        data=glyphs[index]
        if len(data)<2: continue
        paths=[]
        for segment in data[2:].split(" "):
            if len(segment)%2: raise ValueError("invalid stroke coordinate")
            points=[(ord(segment[i])-ord("R"),ord(segment[i+1])-ord("R")) for i in range(0,len(segment),2)]
            if len(points)>1: paths.append(points)
        if not paths: continue
        left=min(x for path in paths for x,y in path)
        strokes=[[coordinate for x,y in path for coordinate in (round((x-left)/21,8),round((9-y)/21,8))] for path in paths]
        templates.append({"ch":chr(code),"strokes":strokes,"advance":(ord(data[1])-ord(data[0]))/21,
                          "left_bearing":(left-(ord(data[0])-ord("R")))/21})
    return {"schema":"opentakeoff.ink_glyphs.v1","about":"OpenCV 4.11.0 Hershey Simplex uppercase engineering alphabet, BSD-3-Clause; no drawing samples or vocabulary.",
            "sources":[{"source":"opencv/opencv@4.11.0","files":PINS,"license":"BSD-3-Clause"}],
            "templates":templates,"vocabulary":[],"short_words":[],"word_counts":[]}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opencv-source-dir",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    data=regenerate(args.opencv_source_dir)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(data,separators=(",",":"))+"\n")
    print(json.dumps({"templates":len(data["templates"]),"sha256":hashlib.sha256(args.out.read_bytes()).hexdigest()}))
