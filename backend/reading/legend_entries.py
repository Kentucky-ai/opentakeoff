"""Conservative spatial legend excerpts. Literal evidence, never a product database."""
import re

CODE = re.compile(r"[A-Z][A-Z0-9]{0,9}\s*-\s*\d+[A-Z]?", re.I)
FIELD = re.compile(r"^(?:MANUFACTURER|STYLE|SERIES|COLLECTION|COLOR(?:/FINISH)?|FINISH|SIZE|PROFILE|SKU|BACKING|MODEL|TYPE)\s*:", re.I)


def legend_entries(result: dict, code: str) -> dict:
    """Bound a code by the next code/heading in its column and adjacent columns.

    Refuse incomplete page reads. Schedule occurrences without labeled product
    fields are not legend definitions. Keep multiple definitions ambiguous.
    """
    code = re.sub(r"\s+", "", code).upper()
    if not CODE.fullmatch(code):
        return {"status": "unsupported_code", "entries": []}
    if result.get("truncated") or result.get("coverage", {}).get("complete") is False:
        return {"status": "incomplete_source", "entries": [], "absence_claimed": False}
    lines = [line for line in result.get("lines", []) if isinstance(line.get("bbox"), list)
             and len(line["bbox"]) == 4 and str(line.get("text", "")).strip()]
    anchors = []
    for line in lines:
        match = CODE.match(line["text"].strip())
        if match and (len(match.group()) == len(line["text"].strip()) or
                      line["text"].strip()[match.end():match.end()+1].isspace()):
            anchors.append((re.sub(r"\s+", "", match.group()).upper(), line))
    entries = []
    for key, anchor in anchors:
        if key != code:
            continue
        x, y, _, bottom = anchor["bbox"]
        height = max(bottom-y, .001)
        tolerance = max(.001, height*.35)
        # Other anchor columns are hard boundaries, not nearest-text matches.
        right = min([a["bbox"][0] for _, a in anchors if a["bbox"][0] > x+tolerance] or [1.0])
        stops = [a["bbox"][1] for _, a in anchors
                 if abs(a["bbox"][0]-x) <= tolerance and a["bbox"][1] > bottom]
        # Unindented category headings stop the entry before its next product.
        stops += [a["bbox"][1] for a in lines if abs(a["bbox"][0]-x) <= tolerance
                  and a["bbox"][1] > bottom and not FIELD.match(a["text"])
                  and not CODE.match(a["text"].strip())]
        end = min(stops or [1.0])
        selected = [a for a in lines if a["bbox"][0] >= x-tolerance
                    and a["bbox"][2] <= right+1e-7
                    and a["bbox"][1] >= y-height*.3 and a["bbox"][3] < end]
        selected.sort(key=lambda a: (round(a["bbox"][1]/height, 1), a["bbox"][0]))
        contiguous = []
        for line in selected:
            if contiguous and line['bbox'][1] - max(a['bbox'][3] for a in contiguous) > height*3:
                break
            contiguous.append(line)
        selected = contiguous
        if sum(bool(FIELD.match(a["text"].strip())) for a in selected) < 2:
            continue
        if len(selected) > 40 or max(a['bbox'][3] for a in selected)-y > .35:
            continue  # ambiguous/unbounded regions are not definitions
        box = [min(a['bbox'][0] for a in selected), min(a['bbox'][1] for a in selected),
               max(a['bbox'][2] for a in selected), max(a['bbox'][3] for a in selected)]
        from .evidence import digest
        entries.append({"code": code, "sheet": result.get("sheet"), "bbox": box,
                        **({'evidence_id':'entry_'+digest([code,[a['evidence_id'] for a in selected]])}
                           if all('evidence_id' in a for a in selected) else {}),
                        "lines": [{"text": a['text'], "bbox": a['bbox'], **({'evidence_id':a['evidence_id']} if 'evidence_id' in a else {})} for a in selected],
                        "association": "bounded_spatial_excerpt; inspect source before acceptance"})
    return {"status": "found" if len(entries) == 1 else "ambiguous" if entries else "not_located",
            "entries": entries, "absence_claimed": False,
            "instruction": "Use only this entry's literal fields; neighboring entries are separate products. Blank or absent fields are unresolved, never borrowed."}
