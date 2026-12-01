from __future__ import annotations

from ..contracts import Block, Citation, digest
from ..coordinates import page_box


def block(*, source_sha256, page, width, height, box, origin, reader, reading_origin,
          observation_id, kind, text, order, layer="body", parent=None, flags=()):
    normalized, clipped = page_box(box, width, height, origin=origin)
    cite = Citation(source_sha256=source_sha256, page_ordinal=page, bbox=normalized,
                    reader=reader, reading_origin=reading_origin, observation_id=str(observation_id),
                    reader_box=tuple(box), reader_origin=origin)
    identity = {"source":source_sha256, "page":page, "reader":reader,
                "observation":str(observation_id), "order":order, "text":text, "box":list(box)}
    return Block(id="block-"+digest(identity), kind=kind, text_raw=text, order=order,
                 citations=(cite,), content_layer=layer, parent_observation_id=parent,
                 quality_flags=tuple(flags)+(("citation_clipped",) if clipped else ()))
