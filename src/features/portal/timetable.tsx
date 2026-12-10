import "server-only";
import {notFound} from "next/navigation";
import {Details,Empty,List,PageHeader,Row,Section,Status,Tabs,button} from "@/components/ui";
import {studentApi} from "@/lib/portal/student-api";
import {timetableMonth} from "@/lib/portal/timetable-range";
import {PortalApiError} from "@/lib/portal/client";
import {addDays,dayKey,fmtLongDate} from "@/lib/domain/dates";
type Session={id:string;offering_id:string;course_code:string;course_title:string;title:string;starts_at:string;ends_at:string;original_starts_at:string|null;instructor_name:string|null;classroom:string|null;live_url:string|null;status:"scheduled"|"rescheduled"|"cancelled"};
type Timetable={timezone:string;sessions:Session[]};
const localDate=(value:string,timezone:string)=>new Intl.DateTimeFormat("sv-SE",{timeZone:timezone,year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(value));
const localTime=(value:string,timezone:string)=>new Intl.DateTimeFormat("en-IN",{timeZone:timezone,hour:"2-digit",minute:"2-digit"}).format(new Date(value));
export async function SharedTimetable({view,month}:{view?:string;month?:string}){
 const selected=view==="month"?"month":view==="week"?"week":"day";
 const probe=dayKey(),initial=await studentApi<Timetable>(`/me/timetable?start=${probe}&end=${probe}`);
 const today=localDate(new Date().toISOString(),initial.timezone),calendar=timetableMonth(month,today);
 const length=selected==="month"?calendar.length:selected==="week"?7:1,start=selected==="month"?calendar.start:today,end=selected==="month"?calendar.end:addDays(today,length-1);
 const schedule=start===probe&&end===probe?initial:await studentApi<Timetable>(`/me/timetable?start=${start}&end=${end}`);
 const query=`start=${start}&end=${end}`;
 return <><PageHeader title="Timetable" subtitle={schedule.timezone} back={{href:"/academics",label:"Academics"}}/>
  <Tabs label="Timetable view" current={selected} items={[{key:"day",href:"/academics/timetable",label:"Today"},{key:"week",href:"/academics/timetable?view=week",label:"Next 7 days"},{key:"month",href:`/academics/timetable?view=month&month=${calendar.month}`,label:"Month"}]}/>
  {selected==="month"&&<p className="mb-6 flex flex-wrap gap-4">{calendar.previous&&<a className={button.text} href={`/academics/timetable?view=month&month=${calendar.previous}`}>Previous month</a>}<span>{calendar.month}</span>{calendar.next&&<a className={button.text} href={`/academics/timetable?view=month&month=${calendar.next}`}>Next month</a>}</p>}
  <p className="mb-6 flex flex-wrap gap-4"><a className={button.text} href={`/api/portal/timetable/export?${query}&format=ics`}>Download calendar</a><a className={button.text} href={`/api/portal/timetable/export?${query}&format=csv`}>Download timetable CSV</a></p>
  {Array.from({length},(_,i)=>addDays(start,i)).map(date=>{const sessions=schedule.sessions.filter(s=>localDate(s.starts_at,schedule.timezone)===date);return <Section key={date} title={fmtLongDate(date)}>{sessions.length?<List>{sessions.map(s=><Row key={s.id} href={`/academics/timetable/${s.id}`} title={<span className={s.status==="cancelled"?"line-through":""}>{s.course_title} · {s.title}</span>} meta={`${localTime(s.starts_at,schedule.timezone)} to ${localTime(s.ends_at,schedule.timezone)} · Room ${s.classroom??"Not recorded"} · ${s.instructor_name??"Faculty not recorded"}`} status={s.status==="cancelled"?<Status tone="red">Cancelled</Status>:s.status==="rescheduled"?<Status tone="amber">Changed</Status>:undefined}/>)}</List>:<Empty title="No classes"/>}</Section>;})}
 </>;
}
export async function SharedClass({id}:{id:string}){
 let session:Session;
 try{session=await studentApi<Session>(`/me/timetable/${encodeURIComponent(id)}`);}catch(error){if(error instanceof PortalApiError&&error.status===404)notFound();throw error;}
 // Use the same institution timezone as the timetable, including for reschedules.
 const schedule=await studentApi<Timetable>(`/me/timetable?start=${session.starts_at.slice(0,10)}&end=${session.starts_at.slice(0,10)}`),zone=schedule.timezone;
 const when=(v:string)=>`${localDate(v,zone)} ${localTime(v,zone)} (${zone})`;
 return <><PageHeader title={session.title} subtitle={`${session.course_code} · ${session.course_title}`} back={{href:"/academics/timetable",label:"Timetable"}}/>
  <Section title="Class details"><Details items={[["Status",session.status],["Starts",when(session.starts_at)],["Ends",when(session.ends_at)],["Room",session.classroom??"Not recorded"],["Faculty",session.instructor_name??"Not recorded"],...(session.original_starts_at?[["Original start",when(session.original_starts_at)] as [string,string]]:[])]}/>
  {session.live_url&&session.status!=="cancelled"&&<a href={session.live_url} target="_blank" rel="noreferrer" className={button.text}>Join class</a>}</Section>
 </>;
}
