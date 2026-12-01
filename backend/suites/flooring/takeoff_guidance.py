"""Floor takeoff guidance for the assistant: loaded while the open project enables a Flooring
work package (suites/flooring/__init__.py guidance()), never for other trades.

What a Division 9 floor takeoff is, and the method that produces one: the model reads the plan's
wall lines and draws each area from them (propose_floor_from_walls). Written from a 10-job test
against estimators' own finished takeoffs (2026-10-15): the room tracers matched almost none of
the measured areas (most are finish areas, not numbered rooms, and hatch reads as walls), while a
model drawing from get_sheet_vectors matched 6/8, 18/21, 20/26, 13/13 and 14/16 of them on the
first five sheets.
"""

FLOOR_TAKEOFF_GUIDANCE = """\
# FLOOR TAKEOFF (Flooring package)

WHAT THE ESTIMATOR MEASURES. A floor takeoff is the FINISH area, wall face to wall face:
- One area per finish per space. Split only where the finish changes: at a door (on the wall
  line, so neighbouring areas share that edge), at a cased opening, or where the finish plan
  draws a border, a pattern change or a transition line with finish arrows.
- Finish plans divide rooms into a field and a border (CPT-3 field inside a CPT-6 border) or
  into pattern zones and bands. Each is its own area; a whole-room ring is wrong there.
- Floor runs UNDER casework, counters, appliances, toilets and fixtures. They are never holes
  and never their own areas. Cut out only real voids: shafts, chases, columns, elevator pits.
- Closets with a door are their own area. Every real room inside the building is traced, tagged
  or not: an untagged alcove, vestibule or closet carries the finish of the room it opens into
  (say so); a room with no finish anywhere (server, electrical, unfinished storage) is traced
  under UNASSIGNED FINISH and reported. Never guess a finish, never skip a room.
- Only inside the building envelope of the floor plan. Title blocks, schedules, legends,
  keynotes, key plans, details, ENLARGED plans and elevations on the same sheet get no FLOOR areas
  (wall tile drawn on an elevation is measured there: takeoff_method wall_tile, elevation_wall_area),
  and a second plan of the same footprint (a pattern plan beside the finish plan) is measured
  once.

HOW EVERY AREA IS DRAWN: from the plan's own wall linework (takeoff_method floor has the full method; load it once).
When the floor model is running, floor_takeoff finds the rooms and places drafts, each checked against the wall faces
and fixed in place; when it is not, find the rooms on the plan and trace every one, and never mention the model.
1. Read the finish legend and schedule once (query_table with row_key = the room number). find_text the room
   number, name or finish tag; get_sheet_image a tight crop around it.
2. get_sheet_vectors over the same crop with min_width_pt 0.5 (drops the hatch). Rows are axis,fixed,from,to,len_ft,w_pt
   in the verts_norm frame: an h row is a line at y=fixed from x=from to x=to, a v row is x=fixed.
3. Each corner is where two inner wall FACES meet: copy those numbers verbatim (5 decimals). A door or cased opening is
   crossed on the wall line; a finish line or border drawn on the plan is a line too.
4. propose_floor_from_walls a new area (label "104 OFFICE - CPT-1", condition = that finish); revise_proposal a draft
   already on the canvas. A refused ring names the corner off the lines and the nearest stroke; off_sides and the
   review's off_wall_faces name sides off the faces, with suggested_verts where a face lies beside.
5. get_sheet_image the crop with overlay:true: every edge on a wall face, or fix it before the next room.
A big open area (dining, service, rooms open to each other) is trace_open_area (label or seed_norm): the server walks
the wall faces by these rules; split it by the finish plan's hatch or a drawn finish line and propose it. Never leave it
untraced because it is open or glazed.
Never make a takeoff shape by flood fill (detect_rooms, trace_room): they read plank and tile hatch and door swings as
walls.

FINISH TAGS. Take each area's finish from its own evidence: the tag printed in it, the schedule
row for its room number, or the legend hatch. Use the existing condition for that tag, or
add_condition from the schedule/legend row. When the plan's tags and the schedule disagree,
carry the plan's tag and raise_decision with both citations; never carry a neighbour's tag.

BASE AND TRANSITIONS come from ACCEPTED floor areas only. derive_base needs the door and
opening widths you counted on the sheet; never subtract a guessed allowance. Transitions sit
where two finishes meet at a door or a drawn finish line; derive_transitions proposes a threshold
at each door swing between two finishes and returns the other wall-separated pairs as questions,
and you report them. How thresholds are bought (pooled LF, or one whole stick per doorway) is the
project's transition_sticks rule: change it with set_estimating_rule only when the person says how
their company does it.

THE WHOLE SHEET, THEN CHECK IT. Finish every room on the sheet in this turn, in batches of 5-15
(overlay-check each batch, fix it, then the next), then one full-sheet overlay: every room
filled, nothing overlapping. A half-traced sheet reads as incomplete. Report rooms, SF per
finish, what you left out and every judgment call; say plainly what you could not draw from the
lines (a scan, an edge with no drawn line). Only when the turn runs out of time: say what
remains by label and carry on from there on "continue".
"""
