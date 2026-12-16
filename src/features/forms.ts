// Form definitions shared by the browser (field list, instant validation) and the server (same schema again).
import { z } from "zod";

export type Option = { value: string; label: string };
export type Field = {
  name: string; label: string; hint?: string; optional?: boolean; options?: Option[]; accept?: string; autoComplete?: string;
  type?: "text" | "password" | "tel" | "textarea" | "select" | "date" | "datetime-local" | "checkbox" | "file" | "rating";
};
type Definition = { schema: z.ZodType; fields: Field[]; submit: string };

const required = (label: string, max = 200) => z.string().trim().min(1, `Enter ${label}.`).max(max, `Keep this under ${max} characters.`);
const long = (label: string) => z.string().trim().min(5, `Add a little more detail about ${label}.`).max(2000, "Keep this under 2000 characters.");
const optional = (max = 2000) => z.string().trim().max(max, `Keep this under ${max} characters.`).default("");
const chosen = z.string().min(1, "Choose an option.").max(100);
const id = z.string().min(1).max(100);
const phone = z.string().trim().regex(/^\+?[0-9 ]{10,15}$/, "Enter a phone number with at least 10 digits.");
const password = z.string().min(8, "Use at least 8 characters.").max(100).regex(/[A-Za-z]/, "Include a letter.").regex(/[0-9]/, "Include a number.");
const checkbox = z.preprocess((v) => v === true || v === "on", z.boolean());
const samePasswords = (v: { password: string; confirm: string }) => v.password === v.confirm;
const mismatch = { message: "The two passwords do not match.", path: ["confirm"] };
const newPasswordFields: Field[] = [
  { name: "password", label: "New password", type: "password", autoComplete: "new-password", hint: "At least 8 characters, with a letter and a number." },
  { name: "confirm", label: "Repeat new password", type: "password", autoComplete: "new-password" },
];
const options = (...values: string[]) => values.map((value) => ({ value, label: value }));
const define = (submit: string, schema: z.ZodType, fields: Field[]): Definition => ({ submit, schema, fields });

export const REQUEST_KINDS = ["Bonafide certificate", "Transfer certificate", "Conduct certificate", "Leave", "No-dues certificate", "Transcript", "Fee instalment plan"];
export const DOCUMENT_KINDS = ["Marksheet", "Income certificate", "Identity proof", "Résumé", "Medical certificate", "Other"];

export const forms = {
  portalAssignment: define("Submit assignment",z.object({assignmentId:z.uuid(),mode:z.enum(["draft","submit"]),comment:z.string().trim().max(2000)}),[{name:"comment",label:"Comment",type:"textarea"},{name:"file",label:"Your work",type:"file",accept:".pdf,.docx,.zip",optional:true,hint:"Up to 5 MB. Leave empty to reuse your saved draft file."}]),
  portalFeeProof: define("Submit transfer proof",z.object({invoiceId:z.uuid()}),[{name:"file",label:"Bank transfer proof",type:"file",accept:".pdf",hint:"One PDF, up to 5 MB. Finance must verify it before the balance changes."}]),
  portalFeeConsent: define("Save fee reminder preference",z.object({enabled:checkbox}),[{name:"enabled",label:"Allow fee reminder emails",type:"checkbox"}]),
  portalTicketAction: define("Send",z.object({ticketId:z.uuid(),action:z.enum(["reply","closed","feedback"]),detail:z.string().trim().min(1,"Enter a message.").max(1000)}),[{name:"detail",label:"Message",type:"textarea"}]),
  portalSurvey: define("Submit feedback",z.object({kind:z.enum(["course","faculty","template"]),target:z.uuid(),faculty:z.uuid().optional()}),[]),
  portalPreferences: define("Save settings",z.object({email_notifications:checkbox,sms_notifications:checkbox}),[{name:"email_notifications",label:"Email notifications",type:"checkbox"},{name:"sms_notifications",label:"SMS notifications",type:"checkbox"}]),
  portalPassword: define("Change password",z.object({current:required("your current password",256),password:z.string().min(12,"Use at least 12 characters.").max(256),confirm:z.string()}).refine(samePasswords,mismatch),[{name:"current",label:"Current password",type:"password",autoComplete:"current-password"},{name:"password",label:"New password",type:"password",autoComplete:"new-password",hint:"At least 12 characters."},{name:"confirm",label:"Repeat new password",type:"password",autoComplete:"new-password"}]),

  portalRevaluation: define("Request revaluation",z.object({resultId:id,offeringId:chosen,reason:long("your request")}),[{name:"offeringId",label:"Course",type:"select"},{name:"reason",label:"Reason",type:"textarea"}]),
  portalDocument: define("Submit document",z.object({kind:z.enum(["identity","prior_marksheet","category"]),purpose:long("the purpose")}),[{name:"kind",label:"Document type",type:"select",options:options("identity","prior_marksheet","category")},{name:"purpose",label:"Purpose",type:"textarea"},{name:"file",label:"PDF document",type:"file",accept:".pdf",hint:"One PDF, up to 5 MB."}]),
  portalCertificate: define("Request certificate",z.object({kind:z.enum(["bonafide","transfer","transcript"]),purpose:long("the purpose")}),[{name:"kind",label:"Certificate",type:"select",options:options("bonafide","transfer","transcript")},{name:"purpose",label:"Purpose",type:"textarea"}]),
  portalEmergency: define("Save emergency phone",z.object({phone}),[{name:"phone",label:"Emergency phone",type:"tel"}]),

  login: define("Sign in", z.object({ collegeId: required("your college ID", 30), password: required("your password", 100) }), [
    { name: "collegeId", label: "College ID", autoComplete: "username" },
    { name: "password", label: "Password", type: "password", autoComplete: "current-password" },
  ]),
  forgot: define("Send reset link", z.object({ collegeId: required("your college ID", 30) }), [{ name: "collegeId", label: "College ID", autoComplete: "username" }]),
  reset: define("Set new password", z.object({ token: optional(200), password, confirm: z.string() }).refine(samePasswords, mismatch), newPasswordFields),
  changePassword: define("Change password", z.object({ current: required("your current password", 100), password, confirm: z.string() }).refine(samePasswords, mismatch), [
    { name: "current", label: "Current password", type: "password", autoComplete: "current-password" }, ...newPasswordFields,
  ]),
  profile: define("Save contact details", z.object({ phone, address: required("your address", 300) }), [
    { name: "phone", label: "Phone", type: "tel" }, { name: "address", label: "Address", type: "textarea" },
  ]),
  emergencyContact: define("Save emergency contact", z.object({ name: required("a name", 80), relation: required("the relationship", 40), phone }), [
    { name: "name", label: "Name" }, { name: "relation", label: "Relationship" }, { name: "phone", label: "Phone", type: "tel" },
  ]),
  settings: define("Save settings", z.object({ notify_assignments: checkbox, notify_attendance: checkbox, notify_notices: checkbox, notify_fees: checkbox }), [
    { name: "notify_assignments", label: "Assignment reminders", type: "checkbox" }, { name: "notify_attendance", label: "Attendance warnings", type: "checkbox" },
    { name: "notify_notices", label: "Announcements", type: "checkbox" }, { name: "notify_fees", label: "Fee reminders", type: "checkbox" },
  ]),
  submitAssignment: define("Submit assignment", z.object({ assignmentId: id }), [{ name: "file", label: "Your work (PDF)", type: "file", accept: ".pdf", hint: "One PDF, up to 10 MB." }]),
  correction: define("Request correction", z.object({ attendanceId: chosen, reason: long("why it is wrong") }), [
    { name: "attendanceId", label: "Class marked absent", type: "select" }, { name: "reason", label: "Reason", type: "textarea" },
  ]),
  revaluation: define("Request revaluation", z.object({ resultId: chosen, reason: long("your request") }), [
    { name: "resultId", label: "Course", type: "select" }, { name: "reason", label: "Reason", type: "textarea" },
  ]),
  semesterEnrolment: define("Request enrolment", z.object({ confirm: checkbox.refine(Boolean, "Tick the box to continue.") }), [
    { name: "confirm", label: "My details are correct and I want to enrol", type: "checkbox" },
  ]),
  elective: define("Choose elective", z.object({ electiveId: chosen }), [{ name: "electiveId", label: "Elective", type: "select" }]),
  courseChange: define("Request change", z.object({ kind: z.enum(["add", "drop"], "Choose add or drop."), subject: required("the course name", 100), reason: long("the change") }), [
    { name: "kind", label: "Change", type: "select", options: [{ value: "add", label: "Add a course" }, { value: "drop", label: "Drop a course" }] },
    { name: "subject", label: "Course" }, { name: "reason", label: "Reason", type: "textarea" },
  ]),
  refund: define("Request refund", z.object({ paymentId: chosen, reason: long("the refund") }), [
    { name: "paymentId", label: "Payment", type: "select" }, { name: "reason", label: "Reason", type: "textarea" },
  ]),
  scholarship: define("Apply", z.object({ scholarshipId: id, documentId: chosen, statement: long("why you are applying") }), [
    { name: "documentId", label: "Supporting document", type: "select", hint: "Upload it first under Documents." }, { name: "statement", label: "Statement", type: "textarea" },
  ]),
  serviceRequest: define("Send request", z.object({ kind: z.enum(REQUEST_KINDS as [string, ...string[]], "Choose a request type."), details: long("the request"), from_date: optional(10), to_date: optional(10) }), [
    { name: "kind", label: "Request type", type: "select", options: options(...REQUEST_KINDS) }, { name: "details", label: "Details", type: "textarea" },
    { name: "from_date", label: "From (leave only)", type: "date" }, { name: "to_date", label: "To (leave only)", type: "date" },
  ]),
  document: define("Upload document", z.object({ kind: z.enum(DOCUMENT_KINDS as [string, ...string[]], "Choose a document type.") }), [
    { name: "kind", label: "Document type", type: "select", options: options(...DOCUMENT_KINDS) },
    { name: "file", label: "File", type: "file", accept: ".pdf,.png,.jpg,.jpeg", hint: "PDF, PNG or JPG, up to 10 MB." },
  ]),
  message: define("Send message", z.object({ contactId: id, body: required("a message", 2000) }), [{ name: "body", label: "Message", type: "textarea" }]),
  discussion: define("Post question", z.object({ courseId: chosen, title: required("a title", 120), body: long("your question") }), [
    { name: "courseId", label: "Course", type: "select" }, { name: "title", label: "Title" }, { name: "body", label: "Question", type: "textarea" },
  ]),
  reply: define("Post reply", z.object({ postId: id, body: required("a reply", 2000) }), [{ name: "body", label: "Reply", type: "textarea" }]),
  portalRegistration: define("Submit registration request",z.object({windowId:chosen,kind:z.enum(["semester","elective","add","drop"]),offeringId:optional(100),reason:long("your request")}),[
    {name:"kind",label:"Request type",type:"select",options:[{value:"semester",label:"Semester enrollment"},{value:"elective",label:"Choose elective"},{value:"add",label:"Add course"},{value:"drop",label:"Drop course"}]},
    {name:"offeringId",label:"Course (leave blank for semester enrollment)",type:"select",optional:true},{name:"reason",label:"Reason",type:"textarea"}
  ]),
  portalAlumniProfile: define("Save alumni profile",z.object({headline:required("a headline",200),bio:optional(2000),career:optional(500),visible:checkbox}),[
    {name:"headline",label:"Profile headline"},{name:"bio",label:"About you",type:"textarea"},{name:"career",label:"Career update"},{name:"visible",label:"Show my approved profile to this institution",type:"checkbox"}
  ]),
  portalAlumniPost: define("Submit for review",z.object({kind:z.enum(["community","referral"]),body:long("your post")}),[
    {name:"kind",label:"Post type",type:"select",options:[{value:"community",label:"Community update"},{value:"referral",label:"Career referral"}]},{name:"body",label:"Post",type:"textarea"}
  ]),
  portalScholarship: define("Apply for scholarship",z.object({schemeId:chosen,invoiceId:chosen,documentId:chosen,statement:long("your application")}),[
    {name:"invoiceId",label:"Fee invoice",type:"select"},{name:"documentId",label:"Verified supporting document",type:"select"},{name:"statement",label:"Application statement",type:"textarea"}
  ]),
  portalMentorBooking: define("Save appointment",z.object({slotId:chosen,topic:long("the meeting topic"),replaces:optional(100)}),[
    {name:"slotId",label:"Available time",type:"select"},{name:"topic",label:"Meeting topic",type:"textarea"}
  ]),
  booking: define("Book meeting", z.object({ slotId: chosen, topic: required("a topic", 200) }), [
    { name: "slotId", label: "Time", type: "select" }, { name: "topic", label: "What do you want to discuss?" },
  ]),
  ticket: define("Send ticket", z.object({ category: chosen, subject: required("a subject", 120), body: long("the problem") }), [
    { name: "category", label: "Category", type: "select", options: options("Account", "Academics", "Fees", "ID card", "Technical", "Other") },
    { name: "subject", label: "Subject" }, { name: "body", label: "What happened?", type: "textarea" },
  ]),
  outpass: define("Request outpass", z.object({ leave_at: required("when you leave"), return_at: required("when you return"), destination: required("a destination", 120), reason: long("the visit") }), [
    { name: "leave_at", label: "Leaving", type: "datetime-local" }, { name: "return_at", label: "Returning", type: "datetime-local" },
    { name: "destination", label: "Destination" }, { name: "reason", label: "Reason", type: "textarea" },
  ]),
  complaint: define("Report problem", z.object({ category: chosen, description: long("the problem") }), [
    { name: "category", label: "Category", type: "select", options: options("Electrical", "Plumbing", "Furniture", "Cleaning", "Internet", "Other") },
    { name: "description", label: "Describe the problem", type: "textarea" },
  ]),
  transportPass: define("Apply for pass", z.object({ routeStop: chosen }), [{ name: "routeStop", label: "Route and boarding stop", type: "select" }]),
  careerProfile: define("Save career profile", z.object({ headline: required("a headline", 120), skills: required("your skills", 500), projects: optional(), links: optional(500), resumeDocumentId: optional(100) }), [
    { name: "headline", label: "Headline" }, { name: "skills", label: "Skills" }, { name: "projects", label: "Projects", type: "textarea" },
    { name: "links", label: "Links" }, { name: "resumeDocumentId", label: "Uploaded résumé (optional)", type: "select", hint: "Upload it first under Documents." },
  ]),
  mentorRequest: define("Send request", z.object({ contactId: chosen, message: long("what you need help with") }), [
    { name: "contactId", label: "Alumni mentor", type: "select" }, { name: "message", label: "Message", type: "textarea" },
  ]),
  // Question fields come from the survey itself and are checked in the handler.
  survey: define("Send feedback", z.looseObject({ surveyId: id }), []),
};
export type FormKey = keyof typeof forms;
