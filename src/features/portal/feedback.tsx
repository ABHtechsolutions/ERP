import "server-only";
import {ActionForm} from "@/components/client";
import {Disclosure,ListOr,Notice,PageHeader,Row,Section,Status} from "@/components/ui";
import {studentApi} from "@/lib/portal/student-api";
import {fmtDate} from "@/lib/domain/dates";
type Rating={offering_id:string;course:string;term:string;submitted:boolean};
type Faculty=Rating&{faculty_id:string;faculty:string};
type Template={id:string;title:string;course:string;faculty:string;questions:string[];closes_on:string;submitted:boolean};
const state=(submitted:boolean)=><Status tone={submitted?"green":"amber"}>{submitted?"Submitted":"Not answered"}</Status>;
export async function SharedFeedback(){
 const [courses,faculty,templates]=await Promise.all([studentApi<Rating[]>("/me/teaching-feedback"),studentApi<Faculty[]>("/me/faculty-surveys"),studentApi<Template[]>("/me/faculty-templates")]);
 return <><PageHeader title="Feedback and surveys" back={{href:"/more",label:"More"}}/>
 <Notice title="Feedback privacy" tone="neutral">Your account is used to prevent duplicate responses. Management reports show aggregates only after at least five responses.</Notice>
 <Section title="Course teaching feedback"><ListOr items={courses} empty="No eligible courses" render={s=><Row key={s.offering_id} title={s.course} meta={s.term} status={state(s.submitted)}>{!s.submitted&&<Disclosure label="Answer"><ActionForm form="portalSurvey" hidden={{kind:"course",target:s.offering_id}} fields={[{name:"score_0",label:"Teaching rating",type:"rating"}]}/></Disclosure>}</Row>}/></Section>
 <Section title="Faculty feedback"><ListOr items={faculty} empty="No eligible faculty surveys" render={s=><Row key={s.offering_id+":"+s.faculty_id} title={s.faculty} meta={`${s.course} · ${s.term}`} status={state(s.submitted)}>{!s.submitted&&<Disclosure label="Answer"><ActionForm form="portalSurvey" hidden={{kind:"faculty",target:s.offering_id,faculty:s.faculty_id}} fields={[{name:"score_0",label:"Faculty rating",type:"rating"}]}/></Disclosure>}</Row>}/></Section>
 <Section title="Published surveys"><ListOr items={templates} empty="No published surveys" render={s=><Row key={s.id} title={s.title} meta={`${s.course} · ${s.faculty} · Closes ${fmtDate(s.closes_on)}`} status={state(s.submitted)}>{!s.submitted&&<Disclosure label="Answer"><ActionForm form="portalSurvey" hidden={{kind:"template",target:s.id}} fields={s.questions.map((label,i)=>({name:"score_"+i,label,type:"rating"}))}/></Disclosure>}</Row>}/></Section></>;
}
