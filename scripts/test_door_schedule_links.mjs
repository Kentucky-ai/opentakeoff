import assert from 'node:assert/strict';
import {hardwareKey,hardwareColor,doorRowLink,linkedDoorMarks} from '../frontend/src/lib/doorScheduleLinks.js';
const suite={openings:[{mark:'101',row_key:'101',row_sheet:'a.pdf#2',row_title:'DOOR SCHEDULE',hardware_set:'HW-01'},
 {mark:'102',row_key:'102',row_sheet:'a.pdf#2',row_title:'DOOR SCHEDULE',hardware_set:'1'}]};
const table={sheet:'a.pdf#2',title:{text:'Door Schedule'}};
assert.equal(doorRowLink(suite,table,{key:'101'})?.mark,'101');
assert.equal(doorRowLink(suite,{...table,title:'Room Finish Schedule'},{key:'101'}),null);
assert.equal(doorRowLink(suite,{...table,sheet:'b.pdf'},{key:'101'}),null);
assert.equal(doorRowLink(suite,{sheet:'hw.pdf',title:'HARDWARE SCHEDULE'},{key:'01'})?.set,'1');
assert.equal(doorRowLink(suite,{sheet:'hw.pdf',title:'HARDWARE SET #1'},{key:'HINGES'})?.set,'1');
assert.equal(doorRowLink(suite,{sheet:'hw.pdf',title:'EQUIPMENT SCHEDULE'},{key:'1'}),null);
assert.equal(hardwareKey('HW-01'),'1');
assert.equal(hardwareColor('HW-01'),hardwareColor('Set 1'));
assert.deepEqual(linkedDoorMarks(suite,'1'),['101','102']);
console.log('9 door/schedule identity and colour checks passed');
