import { canonRoomNo } from './roombinder.js';
import { normTag } from './tags.js';

// Retain the reviewed, cited schedule mapping with its conditions so the binder
// can run without a paid document parse and after the canvas is reopened.
export function scheduleBindings(tables, sheet) {
  return (tables || []).flatMap((table, tableIndex) => (table.rooms || []).map(room => {
    const number = canonRoomNo(room.number);
    const floor = room.floor || [], base = room.base || [], walls = [...new Set(Object.values(room.walls || {}).flat())];
    return { id: `schedule:${sheet}:${tableIndex}:${number}`, number, name: room.name || '',
      finish_floor: floor, finish_base: base, finish_wall: walls,
      finish_tags: [...new Set([...floor, ...base, ...walls])], source_sheet: sheet,
      schedule_cells: room.cells || {}, schedule_reviewed: true };
  })).filter(room => room.number);
}

export function roomsForBinder(conditions, parsed) {
  const byNumber = new Map(), scheduleIds = new Map(), conflicts = new Set();
  const signature = room => JSON.stringify(['finish_floor', 'finish_base', 'finish_wall'].map(key => (room[key] || []).map(normTag).sort()));
  for (const room of [...(parsed || []), ...conditions.flatMap(c => c.schedule_rooms || [])]) {
    if (!room || typeof room !== 'object') continue;
    const number = canonRoomNo(room.number);
    if (!number) continue;
    if (room.schedule_reviewed) {
      if (scheduleIds.has(number) && scheduleIds.get(number) !== room.id) conflicts.add(number);
      else scheduleIds.set(number, room.id);
    }
    const prior = byNumber.get(number);
    if (prior && (signature(prior) !== signature(room) || (prior.name && room.name && prior.name.trim().toUpperCase() !== room.name.trim().toUpperCase()))) conflicts.add(number);
    else if (!prior) byNumber.set(number, room);
  }
  return { rooms: [...byNumber.entries()].filter(([number]) => !conflicts.has(number)).map(([, room]) => room), conflicts: [...conflicts] };
}
