import "server-only";
import { randomUUID } from "node:crypto";
import { fastapiChangePassword, studentToken } from "./session.ts";
import { portalJson, PortalApiError } from "./client.ts";
import type { Profile } from "./student-reader.ts";
import { UserError } from "../../features/errors.ts";
import type { Done } from "../../features/handlers.ts";

const unsupported=()=>{throw new UserError("This action is not connected to the shared backend yet. No data was changed.");};
const json=(method:string,body:unknown)=>({method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
async function authenticated() {const token=await studentToken();if(!token)throw new UserError("Your session has ended. Sign in again.");return token;}
export async function portalForm(key:string,values:Record<string,unknown>,form:FormData):Promise<Done>{
  const token=await authenticated();
  const text=(name:string)=>String(values[name]??"");
  const operation=()=>{
    const id=String(form.get("operationKey")??"");
    if(!/^[0-9a-f-]{36}$/i.test(id))throw new UserError("Refresh the page before submitting this request.");
    return id;
  };
  switch(key){
    case "portalRegistration":
      await portalJson("/me/registration",token,json("POST",{id:operation(),window_id:text("windowId"),kind:text("kind"),offering_id:text("kind")==="semester"?null:text("offeringId"),reason:text("reason")}));
      return {message:"Registration request saved for academic review."};
    case "portalAlumniProfile":
      await portalJson("/me/alumni-community/profile",token,json("PUT",{headline:text("headline"),bio:text("bio"),career:text("career"),visible:values.visible===true}));
      return {message:"Profile saved for alumni eligibility review."};
    case "portalAlumniPost":
      await portalJson("/me/alumni-community/posts",token,json("POST",{id:operation(),kind:text("kind"),body:text("body")}));
      return {message:"Post saved for moderation."};
    case "portalScholarship":
      await portalJson("/me/scholarships",token,json("POST",{id:operation(),scheme_id:text("schemeId"),invoice_id:text("invoiceId"),document_id:text("documentId"),statement:text("statement")}));
      return {message:"Scholarship application saved for Finance review."};
    case "portalMentorBooking":
      await portalJson("/me/mentor-appointments",token,json("POST",{id:operation(),slot_id:text("slotId"),reason:text("topic"),replaces:text("replaces")||null}));
      return {message:"Appointment saved."};
    case "correction":
      await portalJson("/me/attendance/requests",token,json("POST",{id:operation(),session_id:text("attendanceId"),reason:text("reason")}));
      return {message:"Attendance correction sent for review."};
    case "portalAssignment":{
      const file=form.get("file");let attachment;
      if(file instanceof File && file.size){
        if(file.size>5*1024*1024 || !/\.(pdf|docx|zip)$/i.test(file.name))throw new UserError("Choose a PDF, DOCX or ZIP up to 5 MB.");
        attachment={filename:file.name,data:Buffer.from(await file.arrayBuffer()).toString("base64")};
      }
      const draft=text("mode")==="draft";
      const result=await portalJson<{receipt_id?:string}>(`/me/assignments/${encodeURIComponent(text("assignmentId"))}/${draft?"draft":"submission"}`,token,json(draft?"PUT":"POST",{comment:text("comment"),attachment}));
      return {message:draft?"Draft saved. It has not been submitted.":`Submitted. Receipt ${result.receipt_id}.`};
    }
    case "portalFeeProof":{
      const file=form.get("file");
      if(!(file instanceof File)||!file.size||file.size>5*1024*1024||!file.name.toLowerCase().endsWith(".pdf"))throw new UserError("Choose a PDF up to 5 MB.");
      const bytes=await file.arrayBuffer();
      await portalJson(`/me/fees/invoices/${encodeURIComponent(text("invoiceId"))}/payments/${operation()}?method=bank_transfer`,token,{method:"PUT",headers:{"Content-Type":"application/pdf"},body:bytes});
      return {message:"Transfer proof saved. Finance verification is pending; your balance has not changed."};
    }
    case "portalFeeConsent":
      await portalJson("/me/fee-email-consent",token,json("PUT",{enabled:values.enabled===true}));
      return {message:"Fee reminder preference saved."};
    case "portalTicketAction":
      await portalJson(`/me/support/${encodeURIComponent(text("ticketId"))}/actions`,token,json("POST",{id:operation(),action:text("action"),detail:text("detail")}));
      return {message:text("action")==="closed"?"Resolution confirmed. Ticket closed.":text("action")==="feedback"?"Support feedback saved.":"Reply sent."};
    case "portalSurvey":{
      const kind=text("kind"),target=encodeURIComponent(text("target"));
      let count=1;
      if(kind==="template"){
        const templates=await portalJson<Array<{id:string;questions:string[]}>>("/me/faculty-templates",token);
        const survey=templates.find(s=>s.id===text("target"));
        if(!survey)throw new UserError("This survey is no longer available.");
        count=survey.questions.length;
      }
      const scores=Array.from({length:count},(_,i)=>{
        const value=String(form.get("score_"+i)??"");
        if(!/^[1-5]$/.test(value))throw new UserError("Choose a rating from 1 to 5 for every question.");
        return Number(value);
      });
      const path=kind==="template"?`/me/faculty-templates/${target}`:kind==="faculty"?`/me/faculty-surveys/${target}/${encodeURIComponent(text("faculty"))}`:`/me/teaching-feedback/${target}`;
      await portalJson(path,token,json("PUT",kind==="template"?{scores}:{rating:scores[0]}));
      return {message:"Feedback submitted."};
    }
    case "portalPassword":{
      const error=await fastapiChangePassword(text("current"),text("password"));if(error)throw new UserError(error);
      return {message:"Password changed. Sign in again.",redirect:"/login"};
    }
    case "portalPreferences":
      await portalJson("/me/profile",token,json("PATCH",{email_notifications:values.email_notifications===true,sms_notifications:values.sms_notifications===true}));
      return {message:"Notification preferences saved."};
    case "portalEmergency":{
      const p=await portalJson<Profile>("/me/profile",token);
      await portalJson("/me/profile",token,json("PATCH",{emergency_contact:text("phone"),email_notifications:p.email_notifications,sms_notifications:p.sms_notifications}));
      return {message:"Emergency phone saved."};
    }
    case "portalDocument":case "portalCertificate":{
      let attachment;
      if(key === "portalDocument"){
        const file=form.get("file");
        if(!(file instanceof File)||file.size===0||file.size>5*1024*1024||!file.name.toLowerCase().endsWith(".pdf"))throw new UserError("Choose a PDF up to 5 MB.");
        attachment={filename:file.name,data:Buffer.from(await file.arrayBuffer()).toString("base64")};
      }
      await portalJson(`/me/documents/${operation()}?kind=${encodeURIComponent(text("kind"))}`,token,json("PUT",{comment:text("purpose"),attachment}));
      return {message:"Document request saved."};
    }
    case "ticket":
      await portalJson("/me/support",token,json("POST",{id:operation(),subject:text("subject"),category:text("category"),body:text("body")}));
      return {message:"Support ticket saved."};
    case "serviceRequest":
      if(text("kind") !== "Leave")throw new UserError("Use Documents to request a certificate.");
      await portalJson("/me/leave-requests",token,json("POST",{submission_key:operation(),starts_on:text("from_date"),ends_on:text("to_date"),reason:text("details")}));
      return {message:"Leave request saved."};
    case "profile":{
      const p=await portalJson<Profile>("/me/profile",token);
      await portalJson("/me/profile",token,json("PATCH",{mobile:text("phone"),address:text("address"),email_notifications:p.email_notifications,sms_notifications:p.sms_notifications}));
      return {message:"Contact details saved to the shared database."};
    }
    case "submitAssignment":{
      const file=form.get("file");
      if(!(file instanceof File)||!file.name.toLowerCase().endsWith(".pdf")||file.size>5*1024*1024||file.size===0)throw new UserError("Choose a PDF up to 5 MB.");
      const data=Buffer.from(await file.arrayBuffer());
      if(!data.subarray(0,5).equals(Buffer.from("%PDF-")))throw new UserError("Choose a valid PDF file.");
      const receipt=await portalJson<{receipt_id:string}>(`/me/assignments/${encodeURIComponent(text("assignmentId"))}/submission`,token,json("POST",{comment:"",attachment:{filename:file.name,data:data.toString("base64")}}));
      return {message:`Submitted. Receipt ${receipt.receipt_id}.`};
    }
    case "message":
      await portalJson(`/me/chat/${encodeURIComponent(text("contactId"))}`,token,json("POST",{id:randomUUID(),body:text("body")}));
      return {message:"Message sent."};
    case "mentorRequest":
      await portalJson(`/me/alumni/${encodeURIComponent(text("contactId"))}/request`,token,json("PUT",{message:text("message")}));
      return {message:"Mentor request sent."};
    case "portalRevaluation":
      await portalJson(`/me/results/${encodeURIComponent(text("resultId"))}/revaluations`,token,json("POST",{offering_id:text("offeringId"),reason:text("reason")}));
      return {message:"Revaluation requested."};
    case "careerProfile":
      if(text("resumeDocumentId"))throw new UserError("Résumé attachments are not connected here yet. No changes were saved.");
      await portalJson("/me/career/profile",token,json("PUT",{headline:text("headline"),skills:text("skills"),projects:text("projects"),links:text("links")}));
      return {message:"Career profile saved."};
    default:return unsupported();
  }
}
export async function portalAction(name:string,id:string):Promise<Done>{
  const token=await authenticated(),target=encodeURIComponent(id);
  switch(name){
    case "cancelMentorBooking":
      await portalJson("/me/mentor-appointments",token,json("POST",{id:crypto.randomUUID(),replaces:id,reason:"Cancelled by student",cancel:true}));
      return {message:"Appointment cancelled."};

    case "registerEvent":case "joinClub":
      await portalJson(`/me/activities/${target}/join`,token,json("PUT",{}));
      return {message:name==="joinClub"?"Club membership requested.":"Event registration saved."};
    case "cancelEvent":
      await portalJson(`/me/activities/${target}/cancel`,token,json("PUT",{}));
      return {message:"Registration cancelled."};

    case "readNotification":await portalJson(`/me/notifications/${target}/read`,token,{method:"PUT"});return {message:"Notification marked as read."};
    case "readNotifications":case "readAllNotifications":case "markAllRead":await portalJson("/me/notifications/read-all",token,{method:"PUT"});return {message:"Notifications marked as read."};
    case "reserveBook":await portalJson(`/me/library/reserve/${target}`,token,{method:"PUT"});return {message:"Book reserved."};
    case "cancelReservation":await portalJson(`/me/library/cancel/${target}`,token,{method:"PUT"});return {message:"Reservation cancelled."};
    case "renewLoan":await portalJson(`/me/library/renew/${target}`,token,{method:"PUT"});return {message:"Loan renewed."};
    case "applyOpening":await portalJson(`/me/career/openings/${target}/apply`,token,{method:"PUT"});return {message:"Application submitted."};
    case "acceptOffer":case "declineOffer":await portalJson(`/me/career/offers/${target}/decision`,token,json("PUT",{outcome:name==="acceptOffer"?"accepted":"declined"}));return {message:"Offer response saved."};
    case "startQuiz":{
      const attempt=await portalJson<{id:string}>(`/me/quizzes/${target}/attempts`,token,{method:"POST"});
      return {message:"Quiz started.",redirect:`/academics/quizzes/${attempt.id}`};
    }
    case "toggleMaterial":{
      const courses=await portalJson<Array<{id:string}>>("/me/courses",token);
      for(const c of courses){
        const course=await portalJson<{lessons:Array<{id:string;completed:boolean}>}>(`/me/courses/${c.id}`,token);
        const lesson=course.lessons.find(l=>l.id===id);
        if(lesson){await portalJson(`/me/courses/${c.id}/lessons/${target}/completion`,token,json("PUT",{completed:!lesson.completed}));return {message:"Progress saved."};}
      }
      throw new UserError("Lesson not found.");
    }
    default:return unsupported();
  }
}
export function portalError(error:unknown):never {
  if(error instanceof PortalApiError)throw new UserError(error.status===401?"Your session has ended. Sign in again.":error.status===409?"This action is no longer available. Refresh and try again.":error.status===422?"Check the submitted details. The backend rejected this request.":error.message);
  throw error;
}
