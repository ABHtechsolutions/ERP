import "server-only";
import type { Reader } from "../data/types.ts";
import type { Row, TableName } from "../schema.ts";
import { addDays, dayKey, weekdayOf } from "../domain/dates.ts";
import { studentRequest } from "./student-request.ts";

export type Profile={id:string;institution:string;name:string;roll_number:string;program:string;semester:number;email:string|null;mobile:string|null;address:string|null;emergency_contact:string|null;email_notifications:boolean;sms_notifications:boolean};
// Unrecorded metadata is explicitly displayed as such. It is never copied from sample fixtures.
export function studentRow(p:Profile):Row<"students"> {
  return {id:p.id,college_id:p.roll_number,name:p.name,program:p.program,semester:p.semester,email:p.email??"",phone:p.mobile??"",address:p.address??"",department:"Not recorded",section:"Not recorded",batch:"Not recorded",date_of_birth:"",blood_group:"Not recorded",valid_until:""};
}
export class UnconnectedScreenError extends Error {
  constructor(public table:string){super(`This screen is not connected to the shared backend yet (${table}). No sample records are displayed.`);}
}
// These tables require a separate workflow adapter, rather than a fictitious empty result.
export const unconnectedTables=new Set<string>(["calendar_events","results","internal_marks","attendance_corrections","quiz_questions","quiz_attempts","exams","exam_registrations","seat_allocations","revaluations","electives","enrolment_requests","payment_orders","payments","refunds","scholarships","scholarship_applications","documents","meeting_slots","bookings","tickets","faqs","emergency_numbers","hostel_allocations","mess_menu","outpasses","complaints","routes","transport_passes","clubs","events","event_registrations","club_memberships","surveys","survey_answers","feedback","feedback_responses"]);
// API payloads are translated only inside this boundary. Authorization remains in FastAPI.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type RecordValue=Record<string,any>;
export function studentReader(token:string,p:Profile):Reader {
  const fetched=new Map<string,Promise<any>>(); // eslint-disable-line @typescript-eslint/no-explicit-any
  const get=<T=RecordValue[]>(path:string):Promise<T>=>{
    if(!fetched.has(path))fetched.set(path,studentRequest<T>(path,token));
    return fetched.get(path)!;
  };
  let bootstrap:Promise<Record<string,unknown>>|undefined;
  const mine={student_id:p.id};
  async function read(table:TableName):Promise<RecordValue[]> {
    if(unconnectedTables.has(table))throw new UnconnectedScreenError(table);
    switch(table){
      case "students":return [studentRow(p)];
      case "courses":return (await get("/me/courses")).map(c=>({...c,name:c.title,semester:p.semester,credits:null,faculty:"Not recorded"}));
      case "enrolments":return (await get("/me/courses")).map(c=>({id:c.id,...mine,course_id:c.id}));
      case "emergency_contacts":return p.emergency_contact?[{id:p.id,...mine,name:"Not recorded",relation:"Not recorded",phone:p.emergency_contact}]:[];
      case "student_settings":throw new UnconnectedScreenError(table);
      case "assignments":case "submissions":case "grades":{
        const [assignments,courses]=await Promise.all([get("/me/assignments"),get("/me/courses")]);
        if(table==="assignments")return assignments.map(a=>{
          const matching=courses.filter(c=>a.offering_id?c.id===a.offering_id:c.code===a.course_code);
          if(matching.length!==1)throw new Error("The assignment course could not be matched unambiguously.");
          return {...a,course_id:matching[0].id,max_marks:a.maximum_marks,allow_resubmit:a.can_submit,allow_late:a.can_submit,attachment_name:null,attachment_body:null,backend_can_submit:a.can_submit};
        });
        if(table==="grades")return assignments.filter(a=>a.status==="Graded" && a.score!==null).map(a=>({id:a.id,...mine,assignment_id:a.id,marks:a.score,feedback:a.feedback??"",graded_at:null}));
        return assignments.filter(a=>a.submission).map(a=>({id:a.submission.receipt_id,...mine,assignment_id:a.id,version:a.submission.attempt_number,file_name:a.submission.filename,file_path:"",file_size:null,receipt_no:a.submission.receipt_id,submitted_at:a.submission.submitted_at,is_late:Date.parse(a.submission.submitted_at)>Date.parse(a.due_at)}));
      }
      case "fee_items":return (await get<RecordValue>("/me/fees")).invoices.map((i:RecordValue)=>({id:i.id,...mine,title:i.description,kind:"tuition",amount:(i.outstanding_paise>0?i.outstanding_paise:i.amount_paise)/100,due_date:i.due_on,status:i.outstanding_paise>0?"due":"paid",source_id:null}));
      case "notifications":return (await get("/me/notifications")).map(n=>({...n,...mine,title:n.kind.replaceAll("_"," "),body:"",link:({campus_update:"/more/campus",mentor_update:"/more/meetings",scholarship_update:"/more/scholarships",registration_update:"/academics/registration",alumni_update:"/more/alumni"} as Record<string,string>)[n.kind]??(n.kind.startsWith("calendar_")&&n.record_id?`/academics/calendar?event=${encodeURIComponent(n.record_id)}`:n.assignment_id?`/assignments/${n.assignment_id}`:n.leave_request_id?"/more/requests":"/notifications")}));
      case "notices":return (await get("/me/announcements")).map(n=>({...n,course_id:n.offering_id??null,body:n.body??n.message??"",source:"College"}));
      case "requests":return (await get("/me/leave-requests")).map(r=>({...r,...mine,kind:"Leave application",details:r.reason,from_date:r.starts_on,to_date:r.ends_on,note:r.review_note,created_at:r.submitted_at}));
      case "attendance":return (await get("/me/attendance/history")).map(a=>({...a,id:a.session_id,...mine,course_id:a.offering_id,date:a.class_date}));
      case "class_slots":case "class_changes":{
        const windows=await Promise.all([0,31,62,93].map(offset=>{
          const start=addDays(dayKey(),-56+offset),end=addDays(dayKey(),Math.min(56,-56+offset+30));
          return get<RecordValue>(`/me/timetable?start=${start}&end=${end}`);
        }));
        const data={timezone:windows[0].timezone,sessions:windows.flatMap(w=>w.sessions)};
        const dateTime=(v:string)=>new Intl.DateTimeFormat("sv-SE",{timeZone:data.timezone,year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).format(new Date(v)).split(" ");
        if(table==="class_slots")return data.sessions.map((s:RecordValue)=>{
          const [date,start]=dateTime(s.starts_at),[,end]=dateTime(s.ends_at);
          return {id:s.id,course_id:s.offering_id,weekday:weekdayOf(date),session_date:date,start_time:start,end_time:end,room:s.classroom??"Not recorded",join_url:s.live_url};
        });
        return data.sessions.filter((s:RecordValue)=>s.status!=="scheduled").map((s:RecordValue)=>({id:s.id,slot_id:s.id,course_id:s.offering_id,date:dateTime(s.starts_at)[0],kind:s.status==="cancelled"?"cancelled":"moved",new_room:s.classroom,new_start:null,new_end:null,note:s.status}));
      }
      case "course_units":case "materials":case "material_progress":{
        const courses=await get("/me/courses");
        const details=await Promise.all(courses.map(c=>get<RecordValue>(`/me/courses/${c.id}`)));
        const lessons=details.flatMap(c=>c.lessons.map((l:RecordValue,index:number)=>({...l,course_id:c.id,position:index+1})));
        if(table==="course_units")return lessons.map(l=>({id:l.id,course_id:l.course_id,position:l.position,title:l.unit,summary:l.title}));
        if(table==="material_progress")return lessons.filter(l=>l.completed).map(l=>({id:l.id,...mine,material_id:l.id,done_at:null}));
        return lessons.map(l=>({id:l.id,course_id:l.course_id,unit_id:l.id,kind:"note",title:l.title,url:null,body:null,minutes:null}));
      }
      case "quizzes":case "discussion_posts":throw new UnconnectedScreenError(table);
      case "books":return (await get<RecordValue>("/me/library")).books;
      case "loans":return (await get<RecordValue>("/me/library")).loans.map((l:RecordValue)=>({...l,...mine,issued_at:null,due_date:l.due_on,returned_at:null}));
      case "reservations":return (await get<RecordValue>("/me/library")).reservations.map((r:RecordValue)=>({...r,...mine}));
      case "e_resources":return (await get<RecordValue>("/me/library")).resources.map((r:RecordValue)=>({...r,kind:"Resource"}));
      case "career_profiles":{
        const profile=(await get<RecordValue>("/me/career")).profile;
        return profile?[{...profile,id:p.id,...mine,resume_document_id:null}]:[];
      }
      case "openings":return (await get<RecordValue>("/me/career")).openings.map((o:RecordValue)=>({...o,role:o.title}));
      case "applications":case "interviews":case "offers":throw new UnconnectedScreenError(table);
      case "contacts":{
        const [chat,alumni]=await Promise.all([get<RecordValue>("/me/chat"),get<RecordValue>("/me/alumni")]);
        return [...chat.contacts.map((c:RecordValue)=>({...c,role:c.roles.includes("mentor")?"mentor":"faculty",department:"Not recorded",about:c.roles.join(", ")})),...alumni.mentors.map((c:RecordValue)=>({...c,role:"alumni"}))];
      }
      case "messages":{
        const {contacts}=await get<RecordValue>("/me/chat");
        const threads=await Promise.all(contacts.map((c:RecordValue)=>get<RecordValue>(`/me/chat?contact=${encodeURIComponent(c.id)}`)));
        return threads.flatMap(t=>t.messages.map((m:RecordValue)=>({...m,...mine,contact_id:t.contact.id})));
      }
      case "clearances":return (await get<RecordValue>("/me/alumni")).clearances.map((c:RecordValue)=>({...c,...mine}));
      case "mentor_requests":return (await get<RecordValue>("/me/alumni")).mentors.filter((c:RecordValue)=>c.request_status).map((c:RecordValue)=>({id:c.id,...mine,contact_id:c.id,status:c.request_status}));
      default:throw new UnconnectedScreenError(table);
    }
  }
  return {prefetchDashboard(){
    // The layout and home page render concurrently. Share one scoped projection
    // and finish priming it before either starts individual navigation reads.
    return bootstrap??=studentRequest<Record<string,unknown>>(`/me/ui-bootstrap?anchor=${dayKey()}`,token,{signal:AbortSignal.timeout(45000)}).then(data=>{
      for(const [path,value] of Object.entries(data))fetched.set(path,Promise.resolve(value));
      return data;
    });
  },async list<K extends TableName>(table:K,where?:Partial<Row<K>>):Promise<Row<K>[]> {
    const rows=await read(table);
    return rows.filter(row=>Object.entries(where??{}).every(([k,v])=>row[k]===v)) as Row<K>[];
  }};
}
