/** Inclusive calendar-month window; invalid input falls back to the institution's current month. */
export function timetableMonth(requested:string|undefined,today:string){
 const valid=(value:string)=>/^\d{4}-(0[1-9]|1[0-2])$/.test(value)&&Number(value.slice(0,4))>=1901&&Number(value.slice(0,4))<=9997;
 const month=requested&&valid(requested)?requested:today.slice(0,7);
 const year=Number(month.slice(0,4)),number=Number(month.slice(5)),length=new Date(Date.UTC(year,number,0)).getUTCDate();
 const adjacent=(offset:number)=>{const date=new Date(Date.UTC(year,number-1+offset,1));return date.toISOString().slice(0,7);};
 return {month,start:month+'-01',end:month+'-'+String(length).padStart(2,'0'),length,previous:year===1901&&number===1?undefined:adjacent(-1),next:year===9997&&number===12?undefined:adjacent(1)};
}
