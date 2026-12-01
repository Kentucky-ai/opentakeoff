"""Page-space scene for premium annotations; mirrors frontend annotationTools.js."""
import math
import re


def _number(value, lo, hi, default):
    try:
        n = float(value)
        return max(lo, min(hi, n)) if math.isfinite(n) else default
    except (TypeError, ValueError):
        return default


def note_lines(text, limit=36):
    lines = []
    for para in str(text or "").split("\n"):
        line = ""
        for word in para.split():
            if line and len(line) + len(word) + 1 > limit:
                lines.append(line)
                line = ""
            while len(word) > limit:
                if line:
                    lines.append(line)
                    line = ""
                lines.append(word[:limit])
                word = word[limit:]
            line += (" " if line else "") + word
        lines.append(line)
    return lines


def annotation_scene(m, width, height, cloud_bezier):
    style = m.get("annotation_style") or {}
    color = m.get("color") or style.get("color") or "#dc3d43"
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = "#dc3d43"
    stroke = _number(style.get("stroke_pt"), .5, 6, 1.5)
    font = _number(style.get("font_pt"), 6, 24, 10)
    opacity = _number(style.get("opacity"), .1, .75, .32)
    head = style.get("head", "filled")
    paths, texts = [], []

    def point(p):
        return [p[0] * width, p[1] * height]

    def path(points):
        return [["M" if i == 0 else "L", *p] for i, p in enumerate(points)]

    def add(commands, **extra):
        paths.append(dict(commands=commands, stroke=color, width=stroke, opacity=1, **extra))

    def arrow(a, b):
        if head == "none":
            return
        size = max(6, stroke * 4)
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if not length:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        bx, by = b[0] - ux * size, b[1] - uy * size
        ps = [[bx - uy * size * .42, by + ux * size * .42], b,
              [bx + uy * size * .42, by - ux * size * .42]]
        add(path(ps) + ([["Z"]] if head == "filled" else []), fill=color if head == "filled" else None)

    def leader(a, b):
        add(path([a, b]))
        arrow(a, b)
        if style.get("both"):
            arrow(b, a)

    def note_origin(at):
        lines = note_lines(m.get("text"))
        w = max(45, *[len(line) * font * .62 for line in lines]) + 10
        h = max(1, len(lines)) * font * 1.35 + 10
        return [max(0, min(width-w, at[0])), max(0, min(height-h, at[1]))]

    def note(raw):
        at = note_origin(raw)
        lines = note_lines(m.get("text"))
        w = max(45, *[len(line) * font * .62 for line in lines]) + 10
        h = max(1, len(lines)) * font * 1.35 + 10
        x, y = at
        add(path([at, [x + w, y], [x + w, y + h], [x, y + h]]) + [["Z"]], fill="#ffffff")
        for i, text in enumerate(lines):
            texts.append(dict(text=text, x=x + 5, y=y + 5 + font * (1 + i * 1.35), size=font, color="#172033"))

    kind = m.get("type")
    if kind == "arrow" and m.get("from") and m.get("to"):
        leader(point(m["from"]), point(m["to"]))
    if kind == "callout" and m.get("at") and m.get("target"):
        leader(note_origin(point(m["at"])), point(m["target"]))
        note(point(m["at"]))
    if kind == "text" and m.get("at"):
        note(point(m["at"]))
    if kind == "cloud" and m.get("rect"):
        q, r = m["rect"]
        a = point([min(q[0], r[0]), min(q[1], r[1])])
        b = point([max(q[0], r[0]), max(q[1], r[1])])
        # Cloud scallops use the same logical image scale (2 px / point) as JS.
        start, segments = cloud_bezier(a[0] * 2, a[1] * 2, b[0] * 2, b[1] * 2)
        cmds = [["M", start[0] / 2, start[1] / 2]]
        cmds += [["C", *[n / 2 for p in seg for n in p]] for seg in segments]
        add(cmds + [["Z"]])
        if m.get("text"):
            at = point(m["note_at"]) if m.get("note_at") else [a[0], b[1] + 12]
            at = note_origin(at)
            add(path([at, [a[0], b[1]]]))
            note(at)
    if kind == "highlight":
        if m.get("quads"):
            for quad in m["quads"]:
                paths.append(dict(commands=path([point(p) for p in quad]) + [["Z"]], fill=color, opacity=opacity, blend="multiply", width=0))
        elif len(m.get("pts") or []) > 1:
            paths.append(dict(commands=path([point(p) for p in m["pts"]]), stroke=color,
                              width=(m.get("w") * width if m.get("w") else _number(style.get("width_pt"), 2, 40, 10)), opacity=opacity, blend="multiply"))
        elif m.get("rect"):
            a, b = [point(p) for p in m["rect"]]
            paths.append(dict(commands=path([a, [b[0], a[1]], b, [a[0], b[1]]]) + [["Z"]], fill=color, width=0, opacity=opacity, blend="multiply"))
    for p in paths:
        if p.get("stroke") and not p.get("fill") and kind != "highlight":
            p["dash"] = [5, 3] if style.get("line_style") == "dashed" else [1, 3] if style.get("line_style") == "dotted" else None
    if kind == "cloud" and m.get("rect") and isinstance(m.get("rev"), (int, float)) and m["rev"] > 0:
        x = max(q[0] for q in m["rect"]) * width
        y = min(q[1] for q in m["rect"]) * height - 12
        add([["M", x, y-7], ["L", x+7, y+5], ["L", x-7, y+5], ["Z"]], fill="#ffffff")
        texts.append(dict(text=str(m["rev"]), x=x-2.5, y=y+3, size=8, color=color))
    return dict(paths=paths, texts=texts)
