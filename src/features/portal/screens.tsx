import "server-only";
import {studentWorkflowsReady} from "@/lib/portal/workflows-ready";
import {UnavailableScreen} from "./unavailable";
import {WorkflowLiveRefresh} from "./live-refresh";
import { randomUUID } from "node:crypto";
import { ActionButton, ActionForm } from "@/components/client";
import { Disclosure, ListOr, PageHeader, Row, Section, Status, button, Notice } from "@/components/ui";
import { studentApi, type PublishedResult } from "@/lib/portal/student-api";
import { fmtDate,fmtDateTime } from "@/lib/domain/dates";
import { rupees } from "@/lib/domain/money";
import { forms } from "@/features/forms";

export async function SharedResults(){
  const results=await studentApi<PublishedResult[]>("/me/results");
  const details=await Promise.all(results.map(r=>studentApi<PublishedResult>(`/me/results/${r.id}`)));
  return <><PageHeader title="Results" back={{href:"/academics",label:"Academics"}}/>
    <ListOr items={details} empty="No results published" render={r=><Section key={r.id} title={r.semester}>
      <p className="mb-4 text-muted">SGPA {r.sgpa??"Not published"} · CGPA {r.cgpa??"Not published"} · Scale {r.gpa_scale} · Revision {r.version} · {fmtDate(r.published_at)}</p>
      {r.promotion_status&&<p className="mb-4">{r.promotion_status}</p>}
      <ListOr items={r.courses??[]} empty="No course marks published" render={c=><Row key={c.offering_id} title={`${c.course_code} · ${c.course_title}`} meta={`Internal ${c.internal_marks??"Not published"} · External ${c.external_marks??"Not published"} · Total ${c.total_marks??"Not published"}`} figure={c.grade??"Not published"}/>}/>
      <a className={button.text} href={`/api/portal/results/${r.id}/marksheet`}>Download marksheet</a>
      <ActionForm form="portalRevaluation" hidden={{resultId:r.id}} options={{offeringId:(r.courses??[]).map(c=>({value:c.offering_id,label:c.course_title}))}}/>
    </Section>}/>
    {results.length>0&&<a download className={button.text} href="/api/portal/results/transcript">Download transcript</a>}
  </>;
}
export async function SharedFees(){
  const consent=await studentApi<{enabled:boolean}>("/me/fee-email-consent");
  const data=await studentApi<{total_paise:number;paid_paise:number;outstanding_paise:number;invoices:Array<{id:string;reference:string;description:string;due_on:string;amount_paise:number;paid_paise:number;outstanding_paise:number;credits_paise:number;refunds_paise:number}>;payments:Array<{id:string;reference:string;method:string;status:string;amount_paise:number;created_at:string;verified_at:string|null}>}>("/me/fees");
  return <><PageHeader title="Fees" subtitle="Shared college fee ledger"/>
    <section aria-label="Amount due" className="mb-8 flex flex-wrap items-center justify-between gap-4 rounded-xl bg-lime on-lime p-6 sm:p-8"><p><span className="block font-semibold">Total due</span><span className="block text-4xl font-light tabular-nums">{rupees(data.outstanding_paise/100)}</span></p><p>Paid {rupees(data.paid_paise/100)}</p></section>
    {data.invoices.length>0&&<a download className={button.text} href="/api/portal/fees/structure">Download fee structure</a>}
    <Notice title="Offline payments" tone="neutral">Upload your bank transfer proof against its invoice. Finance must verify it before your balance changes. Online checkout is not enabled.</Notice>
    <Section title="Dues and payments"><ListOr items={data.invoices} empty="No invoices" render={i=><Row key={i.id} title={`${i.reference} · ${i.description}`} meta={`Due ${fmtDate(i.due_on)} · Charges ${rupees(i.amount_paise/100)} · Paid ${rupees(i.paid_paise/100)} · Credits ${rupees(i.credits_paise/100)} · Refunds ${rupees(i.refunds_paise/100)}`} figure={rupees(i.outstanding_paise/100)} status={<Status tone={i.outstanding_paise>0?"amber":"green"}>{i.outstanding_paise>0?"Due":"Paid"}</Status>}>{i.outstanding_paise>0&&(data.payments.some(p=>p.reference===i.reference&&p.status==="pending")?<p className="mt-3 text-muted">Transfer proof is awaiting Finance verification.</p>:<Disclosure label="Submit bank transfer proof"><ActionForm form="portalFeeProof" hidden={{invoiceId:i.id,operationKey:randomUUID()}}/></Disclosure>)}</Row>}/></Section>
    <Section title="Fee reminder emails"><p className="mb-4 text-muted">Choose whether Finance may send fee reminder emails to your recorded email address. Delivery also requires your institution to enable email reminders.</p><ActionForm form="portalFeeConsent" keepValues defaults={{enabled:consent.enabled}}/></Section>
    <Section title="Payment history"><ListOr items={data.payments} empty="No payments yet" render={p=><Row key={p.id} title={p.reference} meta={`${p.method} · ${p.status} · ${fmtDateTime(p.created_at)}`} figure={rupees(p.amount_paise/100)}>{p.status==="settled"&&<a className={button.text} href={`/api/portal/fees/receipts/${p.id}`}>Download receipt</a>}</Row>}/></Section>
  </>;
}
type Career={profile:null|{headline:string;skills:string;projects:string;links:string};openings:Array<{id:string;title:string;company:string;description:string;location:string;pay:string;closes_at:string;eligible:boolean;application_status:string|null}>;interviews:Array<{id:string;title:string;company:string;starts_at:string;mode:string;place:string}>;offers:Array<{id:string;title:string;company:string;pay:string;respond_by:string;status:string;can_respond:boolean}>};
export async function SharedCareer(){
  const data=await studentApi<Career>("/me/career"),profile=data.profile;
  return <><PageHeader title="Placements" back={{href:"/more",label:"More"}}/>
    <Section title="Offers"><ListOr items={data.offers} empty="No offers" render={o=><Row key={o.id} title={`${o.title} · ${o.company}`} meta={`${o.pay} · Reply by ${fmtDate(o.respond_by)}`} status={<Status tone={o.status==="accepted"?"green":"neutral"}>{o.status}</Status>}>{o.can_respond&&<><ActionButton action="acceptOffer" id={o.id} confirm="Accept this offer?">Accept</ActionButton><ActionButton action="declineOffer" id={o.id} confirm="Decline this offer?">Decline</ActionButton></>}</Row>}/></Section>
    <Section title="Interviews"><ListOr items={data.interviews} empty="No interviews scheduled" render={i=><Row key={i.id} title={`${i.title} · ${i.company}`} meta={`${fmtDateTime(i.starts_at)} · ${i.mode} · ${i.place}`}/>}/></Section>
    <Section title="Openings"><ListOr items={data.openings} empty="No openings" render={o=><Row key={o.id} title={`${o.title} · ${o.company}`} meta={`${o.location} · ${o.pay} · Closes ${fmtDate(o.closes_at)} · ${o.description}`} status={<Status tone={o.eligible?"green":"neutral"}>{o.application_status??(o.eligible?"Eligible":"Not available")}</Status>}>{o.eligible&&!o.application_status&&<ActionButton action="applyOpening" id={o.id}>Apply</ActionButton>}</Row>}/></Section>
    <Section title="Career profile"><ActionForm form="careerProfile" keepValues defaults={{headline:profile?.headline??"",skills:profile?.skills??"",projects:profile?.projects??"",links:profile?.links??""}} fields={forms.careerProfile.fields.filter(f=>f.name!=="resumeDocumentId")}/></Section>
  </>;
}
type AttendanceCount={present:number;absent:number;late:number;excused:number;counted_sessions:number;percentage:number|null;below_minimum:boolean|null};
export async function SharedAttendance(){
  const data=await studentApi<{minimum_percentage:number|null;overall:AttendanceCount;courses:Array<AttendanceCount&{offering_id:string;course_code:string;course_title:string}>}>("/me/attendance");
  const history=await studentApi<Array<{session_id:string;course_title:string;class_date:string;status:string;remarks:string|null}>>("/me/attendance/history");
  const correctionsReady=await studentWorkflowsReady();
  const requests=correctionsReady?await studentApi<Array<{id:string;session_id:string;reason:string;status:string;note:string|null}>>("/me/attendance/requests"):[];
  return <><WorkflowLiveRefresh/><PageHeader title="Attendance" subtitle={data.minimum_percentage===null?"Minimum not configured":`Minimum ${data.minimum_percentage}%`} back={{href:"/academics",label:"Academics"}}/>
    <Section title="This semester"><p className="text-4xl font-light">{data.overall.percentage===null?"Not recorded":`${data.overall.percentage}%`}</p><p className="mt-4 text-muted">{data.overall.counted_sessions} counted sessions · {data.overall.present} present · {data.overall.late} late · {data.overall.absent} absent · {data.overall.excused} excused</p></Section>
    <Section title="By course"><ListOr items={data.courses} empty="No course attendance" render={c=><Row key={c.offering_id} title={`${c.course_code} · ${c.course_title}`} meta={`${c.present} present · ${c.late} late · ${c.absent} absent · ${c.excused} excused`} figure={c.percentage===null?"Not recorded":`${c.percentage}%`} status={<Status tone={c.below_minimum===null?"neutral":c.below_minimum?"amber":"green"}>{c.below_minimum===null?"Not evaluated":c.below_minimum?"Below minimum":"On track"}</Status>}/>}/></Section>
    {correctionsReady&&<Section title="Request an attendance correction"><ActionForm form="correction" fields={forms.correction.fields.map(f=>f.name==="attendanceId"?{...f,label:"Class to review"}:f)} hidden={{operationKey:randomUUID()}} options={{attendanceId:history.filter(h=>!requests.some(r=>r.session_id===h.session_id)).map(h=>({value:h.session_id,label:`${h.course_title} · ${fmtDate(h.class_date)} · ${h.status}`}))}}/></Section>}
    {correctionsReady&&<Section title="Correction requests"><ListOr items={requests} empty="No correction requests" render={r=><Row key={r.id} title={r.reason} meta={r.note??"Awaiting academic review"} figure={r.status}/>}/></Section>}
    <Section title="History"><ListOr items={history} empty="No attendance recorded" render={h=><Row key={h.session_id} title={h.course_title} meta={`${fmtDate(h.class_date)}${h.remarks?` · ${h.remarks}`:""}`} figure={h.status}/>}/></Section>
  </>;
}
export async function SharedExams(){
  const exams=await studentApi<Array<{id:string;title:string;starts_at:string;ends_at:string;room:string|null;status:string;eligibility:string;hall_ticket_available:boolean}>>("/me/exams");
  return <><PageHeader title="Exams" back={{href:"/academics",label:"Academics"}}/><Section title="Exam timetable"><ListOr items={exams} empty="No examinations recorded" render={e=><Row key={e.id} title={e.title} meta={`${fmtDateTime(e.starts_at)} to ${fmtDateTime(e.ends_at)} · Room ${e.room??"Not recorded"} · ${e.status}`} status={<Status tone={e.eligibility==="eligible"?"green":"amber"}>{e.eligibility}</Status>}>{e.hall_ticket_available&&<a className={button.text} href={`/api/portal/exams/${e.id}/hall-ticket`}>Download hall ticket</a>}</Row>}/></Section></>;
}
export type SharedQuizAttempt={id:string;title:string;expires_at:string;submitted_at:string|null;score:number|null;maximum_marks:number|null;questions:Array<{position:number;prompt:string;choices:string[]}>};
export async function SharedQuizzes(){
  const quizzes=await studentApi<Array<{id:string;title:string;course_title:string;due_at:string;duration_minutes:number;attempts_used:number;attempt_limit:number;active_attempt:string|null;latest_attempt:string|null;score:number|null;maximum_marks:number|null;can_start:boolean}>>("/me/quizzes");
  return <><PageHeader title="Quizzes" back={{href:"/academics",label:"Academics"}}/><Section title="Your quizzes"><ListOr items={quizzes} empty="No quizzes published" render={q=><Row key={q.id} title={q.title} meta={`${q.course_title} · Due ${fmtDateTime(q.due_at)} · ${q.duration_minutes} minutes · ${q.attempts_used} of ${q.attempt_limit} attempts`} figure={q.score===null?undefined:`${q.score}/${q.maximum_marks??"Not published"}`}>
    {q.active_attempt?<a className={button.primary} href={`/academics/quizzes/${q.active_attempt}`}>Continue quiz</a>:q.can_start&&<ActionButton action="startQuiz" id={q.id}>Start quiz</ActionButton>}
    {q.latest_attempt&&<a className={button.text} href={`/academics/quizzes/${q.latest_attempt}`}>View attempt</a>}
  </Row>}/></Section></>;
}
export async function SharedDocuments(){
  const docs=await studentApi<Array<{id:string;kind:string;purpose:string;status:string;review_note:string|null;submitted_at:string;has_attachment:boolean;has_certificate:boolean}>>("/me/documents");
  const upload=randomUUID(),certificate=randomUUID();
  return <><PageHeader title="Documents" back={{href:"/more",label:"More"}}/>
    <Section title="Upload"><ActionForm key={upload} form="portalDocument" hidden={{operationKey:upload}}/></Section>
    <Section title="Request certificate"><ActionForm key={certificate} form="portalCertificate" hidden={{operationKey:certificate}}/></Section>
    <Section title="Your documents"><ListOr items={docs} empty="No documents uploaded" render={d=><Row key={d.id} title={d.kind.replaceAll("_"," ")} meta={`${d.purpose} · ${fmtDate(d.submitted_at)}${d.review_note?` · ${d.review_note}`:""}`} status={<Status tone={d.status==="rejected"?"red":["verified","issued"].includes(d.status)?"green":"amber"}>{d.status}</Status>}>
      {d.has_attachment&&<a className={button.text} href={`/api/portal/documents/${d.id}/download`}>Download attachment</a>}
      {d.has_certificate&&<a className={button.text} href={`/api/portal/documents/${d.id}/download?issued=true`}>Download certificate</a>}
    </Row>}/></Section></>;
}
export async function SharedLeave(){
  const requests=await studentApi<Array<{id:string;starts_on:string;ends_on:string;reason:string;status:string;submitted_at:string;review_note:string|null}>>("/me/leave-requests"),operation=randomUUID();
  return <><PageHeader title="Requests" subtitle="Leave requests · certificates are under Documents" back={{href:"/more",label:"More"}}/>
    <Section title="Leave application"><ActionForm key={operation} form="serviceRequest" hidden={{kind:"Leave",operationKey:operation}} fields={forms.serviceRequest.fields.filter(f=>f.name!=="kind")}/></Section>
    <Section title="Your requests"><ListOr items={requests} empty="No leave requests" render={r=><Row key={r.id} title={`${fmtDate(r.starts_on)} to ${fmtDate(r.ends_on)}`} meta={`${r.reason}${r.review_note?` · ${r.review_note}`:""}`} status={<Status tone={r.status==="approved"?"green":r.status==="rejected"?"red":"amber"}>{r.status}</Status>}/>}/></Section></>;
}
export async function SharedSupport(){
  const list=await studentApi<Array<{id:string}>>("/me/support");
  const tickets=await Promise.all(list.map(t=>studentApi<{id:string;subject:string;category:string;body:string;status:string;feedback:string|null;created_at:string;messages:Array<{detail:string;action:string;created_at:string;from_student:boolean}>}>(`/me/support/${t.id}`)));
  const operation=randomUUID();
  return <><PageHeader title="Help" back={{href:"/more",label:"More"}}/>
    <Section title="Help tickets"><ListOr items={tickets} empty="No tickets" render={t=><Section key={t.id} title={t.subject}><p className="text-muted">{t.category} · {t.status} · {fmtDate(t.created_at)}</p><p className="mt-3">{t.body}</p>{t.messages.map((m,i)=><p key={i} className="mt-3 text-muted">{m.from_student?"You":"Staff"} · {m.action} · {m.detail}</p>)}
      {t.status==="in_progress"&&<Disclosure label="Reply"><ActionForm form="portalTicketAction" hidden={{ticketId:t.id,action:"reply",operationKey:randomUUID()}}/></Disclosure>}
      {t.status==="resolved"&&<Disclosure label="Confirm resolution"><ActionForm form="portalTicketAction" hidden={{ticketId:t.id,action:"closed",operationKey:randomUUID()}} submitLabel="Confirm and close" defaults={{detail:"I confirm that this issue is resolved."}}/></Disclosure>}
      {t.status==="closed"&&(t.feedback?<p className="mt-3 text-muted">Your feedback: {t.feedback}</p>:<Disclosure label="Leave feedback"><ActionForm form="portalTicketAction" hidden={{ticketId:t.id,action:"feedback",operationKey:randomUUID()}}/></Disclosure>)}
      </Section>}/></Section>
    <Section title="Raise a ticket"><ActionForm key={operation} form="ticket" hidden={{operationKey:operation}} options={{category:["academic","fees","hostel","technical","certificate"].map(value=>({value,label:value}))}}/></Section>
  </>;
}
export async function SharedLogistics({kind}:{kind:"hostel"|"transport"}){
  const data=await studentApi<Array<{id:string;kind:string;title:string;start_on:string;end_on:string|null;release_on:string|null;pickup_stop:string|null;fee_paise:number;paid_paise:number}>>("/me/logistics");
  return <><PageHeader title={kind==="hostel"?"Hostel":"Transport"} back={{href:"/more",label:"More"}}/><Section title="Your allocations"><ListOr items={data.filter(d=>d.kind===kind)} empty="No allocation recorded" render={d=><Row key={d.id} title={d.title} meta={`From ${fmtDate(d.start_on)}${d.end_on?` to ${fmtDate(d.end_on)}`:""}${d.pickup_stop?` · ${d.pickup_stop}`:""}${d.release_on?` · Released ${fmtDate(d.release_on)}`:""}`} figure={rupees(d.fee_paise/100)}/>}/></Section><p className="text-muted">The shared invoice balance is shown under Fees. Contact the hostel or transport office for allocation changes.</p></>;
}
export async function SharedSettings(){
  const p=await studentApi<{email_notifications:boolean;sms_notifications:boolean}>("/me/profile");
  return <><PageHeader title="Settings" back={{href:"/more",label:"More"}}/><Section title="Notifications"><ActionForm form="portalPreferences" keepValues defaults={{email_notifications:p.email_notifications,sms_notifications:p.sms_notifications}}/><p className="mt-3 text-sm text-muted">Preferences do not enable an external delivery provider. Portal notifications remain available.</p></Section><Section title="Password"><ActionForm form="portalPassword" secondary/></Section></>;
}
export async function SharedCourse({id}:{id:string}){
  const course=await studentApi<{id:string;code:string;title:string;syllabus:string;completed:number;total:number;lessons:Array<{id:string;unit:string;title:string;completed:boolean}>}>(`/me/courses/${encodeURIComponent(id)}`);
  const lessons=await Promise.all(course.lessons.map(l=>studentApi<{id:string;title:string;body:string;completed:boolean;media_url:string|null;materials:Array<{id:string;filename:string}>}>(`/me/courses/${course.id}/lessons/${l.id}`)));
  return <><PageHeader title={course.title} subtitle={course.code} back={{href:"/academics/courses",label:"Courses"}}/><Section title="Syllabus"><p className="whitespace-pre-wrap">{course.syllabus}</p><p className="mt-3 text-muted">{course.completed} of {course.total} lessons completed</p></Section>
    {lessons.map((l,index)=><Section key={l.id} title={`${course.lessons[index].unit}: ${l.title}`}><p className="whitespace-pre-wrap">{l.body}</p>
      {l.media_url&&/^https:\/\//i.test(l.media_url)&&<a className={button.text} href={l.media_url} target="_blank" rel="noreferrer">Open recording</a>}
      <ActionButton action="toggleMaterial" id={l.id}>{l.completed?"Mark as not done":"Mark as done"}</ActionButton>
      {l.materials.map(m=><a key={m.id} className={button.text} href={`/api/portal/courses/${course.id}/lessons/${l.id}/materials/${m.id}`}>Download {m.filename}</a>)}
    </Section>)}</>;
}

export async function SharedCampus(){
  if(!await studentWorkflowsReady())return <UnavailableScreen title="Events and clubs" reason="The shared backend update for this feature has not been activated yet. Your existing records are unchanged."/>;
  const data=await studentApi<{activities:Array<{id:string;kind:string;title:string;description:string;starts_at:string;ends_at:string;opens_at:string;closes_at:string;capacity:number;cancelled:boolean}>;participations:Array<{id:string;activity_id:string;status:string;note:string|null;certificate_id:string|null}>}>("/me/activities");
  return <><WorkflowLiveRefresh/><PageHeader title="Events and clubs" back={{href:"/more",label:"More"}}/>
    {["event","club","mentorship"].map(kind=><Section key={kind} title={kind==="event"?"Events":kind==="club"?"Clubs":"Alumni mentorship campaigns"}><ListOr items={data.activities.filter(a=>a.kind===kind)} empty={kind==="event"?"No events published":kind==="club"?"No clubs published":"No mentorship campaigns published"} render={a=>{
      const record=data.participations.find(p=>p.activity_id===a.id),now=Date.now();
      const open=!a.cancelled&&Date.parse(a.opens_at)<=now&&Date.parse(a.closes_at)>now;
      return <Row key={a.id} title={a.title} meta={`${a.description} · ${fmtDateTime(a.starts_at)} · Capacity ${a.capacity}`} status={<Status tone="neutral">{record?.status??(open?"Open":"Closed")}</Status>}>
        {record?.note&&<p className="mt-2 text-muted">{record.note}</p>}
        {!record&&open&&<ActionButton action={kind==="event"?"registerEvent":"joinClub"} id={a.id}>{kind==="event"?"Register":"Request membership"}</ActionButton>}
        {record&&["pending","registered"].includes(record.status)&&(kind==="club"||Date.parse(a.starts_at)>now)&&<ActionButton action="cancelEvent" id={a.id} confirm="Cancel this registration or membership?">Cancel</ActionButton>}
        {record?.certificate_id&&<a className={button.text} href={`/api/portal/activities/${record.id}/certificate`}>Download participation certificate</a>}
      </Row>;
    }}/></Section>)}
  </>;
}

export async function SharedMentorAppointments(){
  if(!await studentWorkflowsReady())return <UnavailableScreen title="Meeting booking" reason="The shared backend update for this feature has not been activated yet. Your existing records are unchanged."/>;
  const data=await studentApi<{slots:Array<{id:string;starts_at:string;ends_at:string;location:string;available:boolean}>;bookings:Array<{id:string;slot_id:string;reason:string;status:string}>}>("/me/mentor-appointments");
  const available=data.slots.filter(s=>s.available&&Date.parse(s.starts_at)>Date.now()&&!data.bookings.some(b=>b.slot_id===s.id&&b.status==="booked"));
  const options={slotId:available.map(s=>({value:s.id,label:`${fmtDateTime(s.starts_at)} · ${s.location}`}))};
  return <><WorkflowLiveRefresh/><PageHeader title="Meeting booking" back={{href:"/more",label:"More"}}/>
    <Section title="Assigned mentor availability">{available.length?<ActionForm form="portalMentorBooking" hidden={{operationKey:randomUUID(),replaces:""}} options={options}/>:<p>No upcoming slots are available from your assigned mentor.</p>}</Section>
    <Section title="Appointments"><ListOr items={data.bookings} empty="No appointments booked" render={b=>{
      const slot=data.slots.find(s=>s.id===b.slot_id),future=slot&&Date.parse(slot.starts_at)>Date.now();
      return <Row key={b.id} title={b.reason} meta={slot?`${fmtDateTime(slot.starts_at)} · ${slot.location}`:"Previous mentor slot"} figure={b.status}>
        {b.status==="booked"&&future&&<><ActionButton action="cancelMentorBooking" id={b.id} confirm="Cancel this appointment?">Cancel</ActionButton>
          {available.length>0&&<Disclosure label="Reschedule"><ActionForm form="portalMentorBooking" hidden={{operationKey:randomUUID(),replaces:b.id}} options={options}/></Disclosure>}</>}
      </Row>;
    }}/></Section></>;
}

export async function SharedScholarships(){
  if(!await studentWorkflowsReady())return <UnavailableScreen title="Scholarships" reason="The shared backend update for this feature has not been activated yet. Your existing records are unchanged."/>;
  const data=await studentApi<{schemes:Array<{id:string;title:string;requirements:string;amount_paise:number;closes_at:string}>;applications:Array<{id:string;scheme_id:string;statement:string;status:string;note:string|null}>;outcomes:Array<{id:string;status:string|null;reason:string|null}>;documents:Array<{id:string;kind:string;status:string;has_attachment:boolean}>;invoices:Array<{id:string;reference:string}>}>("/me/scholarships");
  const documents=data.documents.filter(d=>d.status==="verified"&&d.has_attachment);
  return <><WorkflowLiveRefresh/><PageHeader title="Scholarships" back={{href:"/more",label:"More"}}/>
    <Notice title="Approval and fee balance" tone="neutral">Finance reviews your application and proposes the award. Management must approve it before your fee balance changes.</Notice>
    <Section title="Available schemes"><ListOr items={data.schemes} empty="No scholarship schemes published" render={scheme=>{
      const application=data.applications.find(a=>a.scheme_id===scheme.id),outcome=data.outcomes.find(o=>o.id===application?.id);
      return <Row key={scheme.id} title={scheme.title} meta={`${scheme.requirements} · Closes ${fmtDateTime(scheme.closes_at)}`} figure={rupees(scheme.amount_paise/100)} status={application?<Status tone="neutral">{outcome?.status??application.status}</Status>:undefined}>
        {application?<p className="mt-3">{outcome?.reason??application.note??"Awaiting review"}</p>:Date.parse(scheme.closes_at)>Date.now()&&
          (documents.length&&data.invoices.length?<Disclosure label="Apply"><ActionForm form="portalScholarship" hidden={{schemeId:scheme.id,operationKey:randomUUID()}} options={{invoiceId:data.invoices.map(i=>({value:i.id,label:i.reference})),documentId:documents.map(d=>({value:d.id,label:d.kind}))}}/></Disclosure>:<p className="mt-3 text-muted">A fee invoice and verified supporting document are required. Upload documents through Documents.</p>)}
      </Row>;
    }}/></Section></>;
}

export async function SharedAlumniCommunity(){
  if(!await studentWorkflowsReady())return <UnavailableScreen title="Alumni community" reason="The shared backend update for this feature has not been activated yet. Your existing records are unchanged."/>;
  const data=await studentApi<{user_id:string;profiles:Array<{user_id:string;headline:string;bio:string;career:string;visible:boolean;status:string;note:string|null}>;posts:Array<{id:string;kind:string;body:string;status:string;note:string|null}>}>("/me/alumni-community");
  const own=data.profiles.find(p=>p.user_id===data.user_id);
  return <><WorkflowLiveRefresh/><Section title="Alumni profile"><p className="mb-4 text-muted">Academic records stay read-only. An administrator verifies graduation clearance before publishing your opt-in profile. Profile edits require a new review.</p>
    {own&&<p className="mb-4">{own.status} · {own.note??""}</p>}
    <ActionForm form="portalAlumniProfile" defaults={{headline:own?.headline??"",bio:own?.bio??"",career:own?.career??"",visible:own?.visible??false}}/>
    </Section><Section title="Alumni community"><ListOr items={data.profiles.filter(p=>p.visible&&p.status==="approved")} empty="No approved profiles shared yet" render={p=><Row key={p.user_id} title={p.headline} meta={`${p.career} · ${p.bio}`}/>}/></Section>
    <Section title="Community updates and referrals"><ListOr items={data.posts} empty="No community updates or referrals" render={p=><Row key={p.id} title={p.kind==="referral"?"Career referral":"Community update"} meta={p.body} figure={p.status}>{p.note&&<p>{p.note}</p>}</Row>}/>
      {own?.status==="approved"&&own.visible&&<Disclosure label="Share an update or referral"><ActionForm form="portalAlumniPost" hidden={{operationKey:randomUUID()}}/></Disclosure>}
    </Section></>;
}

export async function SharedRegistration(){
  if(!await studentWorkflowsReady())return <UnavailableScreen title="Registration" reason="The shared backend update for this feature has not been activated yet. Your existing records are unchanged."/>;
  const data=await studentApi<{windows:Array<{id:string;semester_number:number;opens_at:string;closes_at:string}>;options:Array<{window_id:string;offering_id:string;capacity:number;title:string;code:string;elective:boolean}>;requests:Array<{id:string;kind:string;reason:string;status:string;note:string|null}>;enrollments:Array<{offering_id:string}>;terms:Array<{window_id:string}>}>("/me/registration");
  return <><WorkflowLiveRefresh/><PageHeader title="Registration" back={{href:"/academics",label:"Academics"}}/>
    <Section title="Semester and course requests"><p className="mb-4 text-muted">Semester enrollment must be approved before elective or course-change requests. Course changes take effect only after academic approval; previous submissions and grades are retained.</p>
      <ListOr items={data.windows} empty="No registration windows published" render={w=>{
        const open=Date.parse(w.opens_at)<=Date.now()&&Date.parse(w.closes_at)>Date.now();
        return <Row key={w.id} title={`Semester ${w.semester_number}`} meta={`Closes ${fmtDateTime(w.closes_at)}`} figure={data.terms.some(t=>t.window_id===w.id)?"Enrolled":open?"Open":"Closed"}>
          {open&&<Disclosure label="Make a request"><ActionForm form="portalRegistration" hidden={{windowId:w.id,operationKey:randomUUID()}} options={{offeringId:data.options.filter(o=>o.window_id===w.id).map(o=>({value:o.offering_id,label:`${o.code} · ${o.title}${o.elective?" · Elective":""} · Capacity ${o.capacity}`}))}}/></Disclosure>}
        </Row>;
      }}/></Section><Section title="Request history"><ListOr items={data.requests} empty="No registration requests" render={q=><Row key={q.id} title={q.kind} meta={`${q.reason} · ${q.note??"Awaiting academic review"}`} figure={q.status}/>}/></Section></>;
}
