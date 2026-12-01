"""READ-ONLY dry run of wall_finish_takeoff's openings and painter_trim_takeoff on indexed projects: prints, per room
sheet, gross vs net wall SF per finish code, openings placed against the door schedule, unplaced rows and runtime, and
per project the painter's leaves / frames / casing with their schedule citations. Writes nothing.

Run inside the backend image (python3 - <project id>...). Before wall_openings.py is deployed, define WO_SRC (base64 of the
branch's backend/wall_openings.py) at the top of the piped script; see the PR for the exact command."""
import base64, json, re, sys, time, types
sys.path.insert(0, "/app/backend")
import store, plan_index  # noqa: E402
if "WO_SRC" in globals():
    wo = types.ModuleType("wall_openings")
    exec(compile(base64.b64decode(WO_SRC).decode(), "wall_openings.py", "exec"), wo.__dict__)  # noqa: F821
    sys.modules["wall_openings"] = wo
else:
    import wall_openings as wo
jobs = {}
for pid in sys.argv[1:]:
    d = store.PROJECTS_DIR / pid
    jobs[pid] = (d, plan_index.graph(d) or {}, json.loads((d / "takeoff_canvas" / "annotations.json").read_text()))

WALL_HEADS = ("WALLS", "WALL", "WALL FINISH", "WALL FINISHES")
HEIGHT_HEADS = ("CLG. HT. A.F.F.", "CLG HT", "CLG. HT.", "CEILING HEIGHT", "CLG HEIGHT", "HEIGHT", "CLG. HGT.")
CODE = re.compile(r"^[A-Z][A-Z0-9.\-]{1,15}$")


def room_rows(graph):
    out = {}
    for t in graph.get("tables") or []:
        if t.get("kind") != "room-finish" or wo._is_door_table(t):
            continue
        for r in t.get("rows") or []:
            key = str(r.get("key") or "").strip().upper()
            cells = wo._cells(r)
            walls = next((cells[h] for h in WALL_HEADS if cells.get(h)), "")
            if not key or key in out or not walls:
                continue
            codes = [c.strip().upper() for c in re.split(r"[/,&+]", walls) if c.strip()]
            out[key] = {"walls": [c for c in codes if CODE.match(c)],
                        "h": next((wo.feet(cells[h]) for h in HEIGHT_HEADS if cells.get(h) and wo.feet(cells[h])), None)}
    return out


def tags_in(graph, sheet, ring):
    from shapely.geometry import Point, Polygon
    poly = Polygon(ring)
    return [str(r["tag"]).upper() for r in graph.get("rooms") or [] if r.get("sheet") == sheet and r.get("bbox")
            and poly.contains(Point((r["bbox"][0] + r["bbox"][2]) / 2, (r["bbox"][1] + r["bbox"][3]) / 2))]


report = {}
for k, (pdir, graph, ann) in jobs.items():
    rooms = room_rows(graph)
    hs = [r["h"] for r in rooms.values() if r["h"]]
    typical = max(set(hs), key=hs.count) if hs else None
    for sheet in sorted({s["sheet_id"] for s in ann["shapes"] if s.get("measure_role") == "floor_area"}):
        floors = [s for s in ann["shapes"] if s["sheet_id"] == sheet and s.get("measure_role") == "floor_area"
                  and len(s.get("verts_norm") or []) >= 3]
        t0 = time.time()
        opened = wo.safe_openings(pdir, sheet, floors)
        t_open = time.time() - t0
        gross, net, runs, opened_runs, off = {}, {}, 0, 0, {}
        for f in floors:
            label = str(f.get("label") or "").strip().upper()
            keys = [x for x in dict.fromkeys([label, *tags_in(graph, sheet, f["verts_norm"])]) if x in rooms]
            if not keys:
                continue
            codes = list(dict.fromkeys(c for x in keys for c in rooms[x]["walls"]))
            h = next((rooms[x]["h"] for x in keys if rooms[x]["h"]), typical)
            per = float((f.get("computed") or {}).get("perimeter_lf") or 0)
            if not codes or not h:
                continue
            for code in codes:
                q = wo.run_quantities(per, h, opened["by_shape"].get(f["id"]) or [])
                runs += 1
                opened_runs += bool(q["openings"])
                gross[code] = round(gross.get(code, 0) + q["wall_sf"], 1)
                net[code] = round(net.get(code, 0) + q["wall_sf_net"], 1)
                off[code] = round(off.get(code, 0) + q["openings_sf"], 1)
        room_open = {sid: round(sum(o["sf"] for o in ops), 1) for sid, ops in opened["by_shape"].items()}
        report[f"{k} {sheet}"] = {"floors": len(floors), "runs": runs, "runs_with_openings": opened_runs,
                                  "rooms_with_openings": len(room_open), "openings_sf_all_rooms": round(sum(room_open.values()), 1),
                                  "gross_sf": gross, "net_sf": net, "openings_sf": off,
                                  "openings": wo.summary(opened), "needs": opened["needs"], "seconds": round(t_open, 1),
                                  "by_shape": {sid: [o["mark"] for o in ops] for sid, ops in opened["by_shape"].items()}}
    t0 = time.time()
    floor_sheets = tuple(dict.fromkeys(s["sheet_id"] for s in ann["shapes"] if s.get("measure_role") == "floor_area"))
    pt = wo.painter_takeoff(pdir, "", floor_sheets)
    tr = pt["trim"]
    report[f"{k} painter"] = {"sheet": pt["sheet"], "tags": pt["stats"], "seconds": round(time.time() - t0, 1),
                              "door_leaves": {x: tr["door_leaves"][x] for x in ("ea", "sf")},
                              "frames": {x: tr["frames"][x] for x in ("ea", "lf")}, "casing_lf": tr["casing"]["lf"],
                              "window_trim_lf": tr["window_trim"]["lf"],
                              "leaf_rows": [(i["mark"], i["sf"], i["source"]["ref"], i["why"]) for i in tr["door_leaves"]["items"]],
                              "frame_rows": [(i["mark"], i["lf"], i["source"]["ref"]) for i in tr["frames"]["items"]],
                              "not_stated": [(i["mark"], i["item"], i["why"]) for i in tr["not_stated"]],
                              "located": {m: len(v) for m, v in pt["located"].items()}}
print(json.dumps(report, indent=1, default=str))
