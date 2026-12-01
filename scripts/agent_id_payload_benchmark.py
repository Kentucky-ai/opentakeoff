"""Offline payload comparison, not a provider token/cost or live agent benchmark."""
import json
import math


def benchmark(rooms=40, vertices=64):
    rows = math.ceil(rooms / 8)
    geometry = [[[round((r % 8 + .5) / 8 + .04 * math.cos(2 * math.pi * i / vertices), 8),
                  round((r // 8 + .5) / rows + .4 / rows * math.sin(2 * math.pi * i / vertices), 8)]
                 for i in range(vertices)] for r in range(rooms)]
    legacy = {"shapes": [{"sheet_id": "synthetic.pdf", "condition_id": "condition-one", "label": f"Room {i}",
                         "verts_norm": geometry[i]} for i in range(rooms)]}
    ids = {"candidate_ids": ["cand_" + format(i, "022d") for i in range(rooms)], "condition_id": "condition-one"}
    server = dict(zip(ids["candidate_ids"], legacy["shapes"]))
    size = lambda value: len(json.dumps(value, separators=(",", ":")).encode())
    before, after = size(legacy), size(ids)
    return {"measurement": "offline_model_argument_json_bytes", "rooms": rooms, "vertices_per_room": vertices,
            "legacy_bytes": before, "id_bytes": after, "byte_reduction_pct": round(100 * (1 - after / before), 2),
            "model_generated_vertex_pairs_removed": rooms * vertices,
            "same_geometry_by_id": all(server[cid]["verts_norm"] == geometry[i] for i, cid in enumerate(ids["candidate_ids"])),
            "provider_tokens_measured": False, "live_tool_selection_measured": False,
            "note": "Same geometry is resolved server-side. Live provider usage, detection, inspection and verification costs remain unmeasured."}


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
