import "server-only";
import {ListOr,Notice,PageHeader,Row,Section,Status,button} from "@/components/ui";
import {studentApi} from "@/lib/portal/student-api";
import {PortalApiError} from "@/lib/portal/client";
import {fmtDate} from "@/lib/domain/dates";
type CalendarEvent={id:string;kind:"academic"|"holiday";title:string;details:string;starts_on:string;ends_on:string;status:"published"|"cancelled"};
export async function SharedAcademicCalendar({year,event}:{year?:string;event?:string}){
 let selected=year&&/^\d{4}$/.test(year)&&Number(year)>=1901&&Number(year)<=9997?Number(year):new Date().getUTCFullYear();
 let unavailable=false;
 if(event){
  if(!/^[0-9a-f-]{36}$/i.test(event))unavailable=true;
  else try{const record=await studentApi<CalendarEvent>(`/me/academic-calendar/${encodeURIComponent(event)}`);selected=Number(record.starts_on.slice(0,4));}
  catch(error){if(error instanceof PortalApiError&&error.status===404)unavailable=true;else throw error;}
 }
 let data=await studentApi<{timezone:string;events:CalendarEvent[]}>(`/me/academic-calendar?start=${selected}-01-01&end=${selected}-12-31`);
 if(!event && !(year&&/^\d{4}$/.test(year)&&Number(year)>=1901&&Number(year)<=9997)){
  const current=Number(new Intl.DateTimeFormat('en',{timeZone:data.timezone,year:'numeric'}).format(new Date()));
  if(current!==selected){selected=current;data=await studentApi<{timezone:string;events:CalendarEvent[]}>(`/me/academic-calendar?start=${selected}-01-01&end=${selected}-12-31`);}
 }
 const row=(e:CalendarEvent)=><Row key={e.id} title={<span className={e.status==="cancelled"?"line-through":""}>{e.title}</span>} meta={e.starts_on===e.ends_on?fmtDate(e.starts_on):`${fmtDate(e.starts_on)} to ${fmtDate(e.ends_on)}`} status={<Status tone={e.status==="cancelled"?"red":e.kind==="holiday"?"green":"neutral"}>{e.status==="cancelled"?"Cancelled":e.kind==="holiday"?"Holiday":"Academic"}</Status>}>{e.details&&<p className="whitespace-pre-wrap text-muted">{e.details}</p>}</Row>;
 return <><PageHeader title="Calendar" subtitle={`${selected} · ${data.timezone}`} back={{href:"/academics",label:"Academics"}}/>
  {unavailable&&<Notice tone="neutral" title="Calendar update unavailable">This update is not available for your current account.</Notice>}
  <p className="mb-6 flex flex-wrap gap-4">{selected>1901&&<a className={button.text} href={`/academics/calendar?year=${selected-1}`}>Previous year</a>}<span>{selected}</span>{selected<9997&&<a className={button.text} href={`/academics/calendar?year=${selected+1}`}>Next year</a>}</p>
  <Section title="Academic dates"><ListOr items={data.events.filter(e=>e.kind==="academic")} empty="No academic dates published for this year" render={row}/></Section>
  <Section title="Holidays"><ListOr items={data.events.filter(e=>e.kind==="holiday")} empty="No holidays published for this year" render={row}/></Section>
 </>;
}
