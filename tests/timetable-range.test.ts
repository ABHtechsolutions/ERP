import {expect,it} from 'vitest';
import {timetableMonth} from '../src/lib/portal/timetable-range';
it('uses the full selected calendar month, including leap day',()=>{
 expect(timetableMonth('2028-02','2026-12-10')).toEqual({month:'2028-02',start:'2028-02-01',end:'2028-02-29',length:29,previous:'2028-01',next:'2028-03'});
});
it('keeps December and January navigation in the correct year',()=>{
 expect(timetableMonth('2026-12','2026-12-10')).toMatchObject({end:'2026-12-31',next:'2027-01'});
 expect(timetableMonth('2027-01','2026-12-10').previous).toBe('2026-12');
});
it('uses the institution current month for malformed or unsupported queries',()=>{
 for(const value of ['2026-13','2026-00','0001-01','../../../private','2026-1'])expect(timetableMonth(value,'2026-12-10').month).toBe('2026-12');
 expect(timetableMonth('1901-01','2026-12-10').previous).toBeUndefined();expect(timetableMonth('9997-12','2026-12-10').next).toBeUndefined();
});
