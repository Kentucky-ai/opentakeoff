import { normTag } from "./tags.js";

// Reviewed room → finish mappings from an imported schedule ride on the matching FLOORING conditions of the active work
// package (a typed-trade condition or another package's never takes them), for Propose rooms. Returns the updated
// conditions and how many rooms actually found a condition, so the canvas reports what it kept and never claims the
// mappings were kept when no flooring condition took them (a General project's conditions are typed trades).
export function attachScheduleRooms(conditions, rooms, { sourceSheet = "", workPackageId = "" } = {}) {
  const list = rooms || [];
  if (!list.length) return { conditions, kept: 0 };
  const kept = new Set();
  const next = conditions.map((condition) => {
    if (condition.trade || (condition.work_package_id || "") !== (workPackageId || "")) return condition;
    const matching = list.filter((room) => (room.finish_tags || []).some((tag) => normTag(tag) === normTag(condition.finish_tag)));
    matching.forEach((room) => kept.add(room));
    return { ...condition, schedule_rooms: [...(condition.schedule_rooms || []).filter((room) => room.source_sheet !== sourceSheet), ...matching] };
  });
  return { conditions: next, kept: kept.size };
}
