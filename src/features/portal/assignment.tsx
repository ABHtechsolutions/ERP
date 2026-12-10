import "server-only";
import {notFound} from "next/navigation";
import {Download} from "lucide-react";
import {ActionForm} from "@/components/client";
import {button,Card,Details,Disclosure,List,Notice,PageHeader,Row,Section,Status} from "@/components/ui";
import {studentApi} from "@/lib/portal/student-api";
import {PortalApiError} from "@/lib/portal/client";
import {fmtDateTime} from "@/lib/domain/dates";
import {forms} from "@/features/forms";

type Receipt={receipt_id:string;filename:string;submitted_at:string;attempt_number:number;comment:string};
type Assignment={id:string;title:string;instructions:string;course_title:string;due_at:string;maximum_marks:number|null;status:string;can_submit:boolean;file_types:string[];attempt_limit:number|null;late_until:string|null;score:number|null;feedback:string|null;resubmit_until:string|null;submission:Receipt|null;previous_submissions:Receipt[];draft:null|{filename:string|null;comment:string;updated_at:string}};
export async function SharedAssignment({id}:{id:string}){
  let a:Assignment;
  try{a=await studentApi<Assignment>(`/me/assignments/${encodeURIComponent(id)}`);}
  catch(error){if(error instanceof PortalApiError && error.status===404)notFound();throw error;}
  const latest=a.submission;
  const download=(r:Receipt)=><a href={`/api/portal/assignments/${a.id}/receipts/${r.receipt_id}/file`} className={button.text}><Download size={20} strokeWidth={1.5} aria-hidden/> Download submitted file</a>;
  const fields=forms.portalAssignment.fields.map(f=>f.name==="file"?{...f,accept:a.file_types.map(k=>"."+k).join(","),hint:`${a.file_types.map(k=>k.toUpperCase()).join(", ")} · Up to 5 MB. Leave empty to reuse your saved draft file.`}:f);
  const receipt=(r:Receipt)=><><Details items={[["Receipt no.",r.receipt_id],["Submitted",fmtDateTime(r.submitted_at)],["File",r.filename],["Version",String(r.attempt_number)],["Status",Date.parse(r.submitted_at)>Date.parse(a.due_at)?"Late":"On time"]]}/>{r.comment&&<p className="my-3 whitespace-pre-wrap">{r.comment}</p>}{download(r)}</>;
  return <>
    <PageHeader title={a.title} back={{href:"/assignments",label:"Assignments"}} subtitle={`${a.course_title} · ${a.maximum_marks===null?"Marks not configured":a.maximum_marks+" marks"}`}/>
    <p className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-line bg-card px-5 py-3"><Status tone={a.status==="Graded"?"green":"neutral"}>{a.status}</Status><span className="text-sm text-muted">Deadline {fmtDateTime(a.due_at)}</span></p>
    {a.status==="Graded"&&a.score!==null&&<Notice tone="green" title={`Marks: ${a.score} of ${a.maximum_marks??"Not configured"}`}><p>{a.feedback}</p></Notice>}
    {a.status==="Resubmit"&&<Notice tone="neutral" title="Resubmission requested"><p>{a.feedback}</p>{a.resubmit_until&&<p>Submit by {fmtDateTime(a.resubmit_until)}</p>}</Notice>}
    <div className="grid items-start gap-x-12 lg:grid-cols-[minmax(0,1fr)_360px]">
      <div><Section title="Instructions"><ol className="mb-4 list-decimal pl-6">{a.instructions.split("\n").map((line,i)=><li key={i}>{line}</li>)}</ol><p className="text-muted">Accepted files: {a.file_types.join(", ").toUpperCase()} · {a.attempt_limit===null?"No attempt limit configured":`${a.attempt_limit} attempts maximum`}{a.late_until?` · Late deadline ${fmtDateTime(a.late_until)}`:""}</p></Section></div>
      <div>
        {latest&&<Card label="Submission receipt"><h2 className="mb-2 text-lg font-semibold">Submission receipt</h2>{receipt(latest)}</Card>}
        {a.can_submit?<Section title={latest?"Resubmit":"Your work"}>
          {a.draft&&<Notice tone="neutral" title="Draft saved"><p>{a.draft.filename??"Comment only"} · {fmtDateTime(a.draft.updated_at)}</p><p className="whitespace-pre-wrap">{a.draft.comment}</p></Notice>}
          <ActionForm form="portalAssignment" fields={fields} hidden={{assignmentId:a.id,mode:"submit"}} defaults={{comment:a.draft?.comment??""}} submitLabel={latest?"Submit new version":"Submit assignment"}/>
          <Disclosure label="Save a draft"><ActionForm form="portalAssignment" fields={fields} hidden={{assignmentId:a.id,mode:"draft"}} defaults={{comment:a.draft?.comment??""}} submitLabel="Save draft"/></Disclosure>
        </Section>:<Notice tone="neutral" title="Submission closed">Submissions are currently closed.</Notice>}
        {a.previous_submissions.length>0&&<Section title="Earlier versions"><List>{a.previous_submissions.map(r=><Row key={r.receipt_id} title={`Version ${r.attempt_number}: ${r.filename}`} meta={`${fmtDateTime(r.submitted_at)} · ${r.receipt_id}`}>{r.comment&&<p className="whitespace-pre-wrap">{r.comment}</p>}{download(r)}</Row>)}</List></Section>}
      </div>
    </div>
  </>;
}
