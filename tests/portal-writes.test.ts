import {afterEach,expect,it,vi} from "vitest";
vi.mock("../src/lib/portal/session.ts",()=>({studentToken:vi.fn().mockResolvedValue("synthetic-token"),fastapiChangePassword:vi.fn()}));
import {portalForm,portalAction} from "../src/lib/portal/actions";
afterEach(()=>{vi.unstubAllEnvs();vi.unstubAllGlobals();});
function setup(){vi.stubEnv("PORTAL_BACKEND_URL","http://127.0.0.1:8028");const fn=vi.fn().mockImplementation((_url:URL,options:RequestInit)=>Promise.resolve(options.method?new Response(null,{status:204}):Response.json({email_notifications:true,sms_notifications:true})));vi.stubGlobal("fetch",fn);return fn;}
it("saves a profile through FastAPI while preserving notification preferences",async()=>{
 const fetcher=setup();await portalForm("profile",{phone:"9000000001",address:"Synthetic address"},new FormData());
 expect(fetcher).toHaveBeenCalledTimes(2);expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({mobile:"9000000001",address:"Synthetic address",email_notifications:true,sms_notifications:true});
 expect(fetcher.mock.calls[1][1].headers.get("Authorization")).toBe("Bearer synthetic-token");
});
it("uses a stable operation ID on document retries and submits no hidden private file path",async()=>{
 const fetcher=setup(),form=new FormData();form.set("operationKey","10000000-0000-4000-8000-000000000001");
 for(let i=0;i<2;i++)await portalForm("portalCertificate",{kind:"bonafide",purpose:"Synthetic testing"},form);
 expect(String(fetcher.mock.calls[0][0])).toContain("/me/documents/10000000-0000-4000-8000-000000000001?kind=bonafide");
 expect(String(fetcher.mock.calls[1][0])).toBe(String(fetcher.mock.calls[0][0]));expect(fetcher.mock.calls[0][1].body).toBe(fetcher.mock.calls[1][1].body);
});
it("rejects missing operation IDs, invalid PDF files and unsupported actions without a write",async()=>{
 const fetcher=setup();await expect(portalForm("portalCertificate",{kind:"bonafide",purpose:"Test purpose"},new FormData())).rejects.toThrow("Refresh");
 const form=new FormData();form.set("file",new File(["not a PDF"],"test.pdf"));
 await expect(portalForm("submitAssignment",{assignmentId:"a"},form)).rejects.toThrow("valid PDF");
 await expect(portalAction("simulatePaymentSuccess","a")).rejects.toThrow("not connected");expect(fetcher).not.toHaveBeenCalled();
});
it("sends notification and library actions to their scoped API endpoints",async()=>{
 const fetcher=setup();await portalAction("readNotifications","");await portalAction("reserveBook","synthetic-book");
 expect(String(fetcher.mock.calls[0][0])).toContain("/me/notifications/read-all");expect(String(fetcher.mock.calls[1][0])).toContain("/me/library/reserve/synthetic-book");
});
it("does not silently drop an unsupported résumé attachment",async()=>{
 const fetcher=setup();await expect(portalForm("careerProfile",{headline:"Test",resumeDocumentId:"synthetic"},new FormData())).rejects.toThrow("No changes");expect(fetcher).not.toHaveBeenCalled();
});
it("targets a specific offering for revaluation",async()=>{
 const fetcher=setup();await portalForm("portalRevaluation",{resultId:"result-1",offeringId:"offering-1",reason:"Synthetic request"},new FormData());
 expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({offering_id:"offering-1",reason:"Synthetic request"});
});
it.each(["course","faculty"])("submits %s feedback as a strict numeric rating",async kind=>{
 const fetcher=setup(),form=new FormData();form.set("score_0","4");
 await portalForm("portalSurvey",{kind,target:"offering-1",faculty:"faculty-1"},form);
 expect(String(fetcher.mock.calls[0][0])).toContain(kind==="course"?"/me/teaching-feedback/offering-1":"/me/faculty-surveys/offering-1/faculty-1");
 expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({rating:4});
});
it("uses the scoped template's question count rather than a browser-supplied count",async()=>{
 const fetcher=setup();fetcher.mockResolvedValueOnce(Response.json([{id:"template-1",questions:["Clarity","Support"]}]));
 const form=new FormData();form.set("score_0","5");form.set("score_1","3");form.set("questionCount","1");
 await portalForm("portalSurvey",{kind:"template",target:"template-1"},form);
 expect(JSON.parse(fetcher.mock.calls[1][1].body)).toEqual({scores:[5,3]});
});
it.each(["", "0", "6", "4.5", "NaN"])("rejects invalid feedback rating %s before writing",async rating=>{
 const fetcher=setup(),form=new FormData();form.set("score_0",rating);
 await expect(portalForm("portalSurvey",{kind:"course",target:"offering-1"},form)).rejects.toThrow("every question");
 expect(fetcher).not.toHaveBeenCalled();
});
it("does not submit a template absent from the authenticated student's eligible list",async()=>{
 const fetcher=setup();fetcher.mockResolvedValueOnce(Response.json([]));
 await expect(portalForm("portalSurvey",{kind:"template",target:"foreign-template"},new FormData())).rejects.toThrow("no longer available");expect(fetcher).toHaveBeenCalledTimes(1);
});
it.each(["reply","closed","feedback"])("saves Student ticket %s with a stable retry reference",async action=>{
 const fetcher=setup(),form=new FormData();form.set("operationKey","10000000-0000-4000-8000-000000000001");
 await portalForm("portalTicketAction",{ticketId:"ticket-1",action,detail:"Synthetic support response"},form);
 expect(String(fetcher.mock.calls[0][0])).toContain("/me/support/ticket-1/actions");
 expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({id:"10000000-0000-4000-8000-000000000001",action,detail:"Synthetic support response"});
});

it.each([true,false])("saves and withdraws fee reminder consent (%s)",async enabled=>{
 const fetcher=setup();await portalForm("portalFeeConsent",{enabled},new FormData());
 expect(String(fetcher.mock.calls[0][0])).toContain("/me/fee-email-consent");
 expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({enabled});
});

it("saves assignment comments as a draft without claiming a submission",async()=>{
 const fetcher=setup();await portalForm("portalAssignment",{assignmentId:"assignment-1",mode:"draft",comment:"Synthetic draft"},new FormData());
 expect(String(fetcher.mock.calls[0][0])).toContain("/me/assignments/assignment-1/draft");expect(fetcher.mock.calls[0][1].method).toBe("PUT");
 expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({comment:"Synthetic draft"});
});
it("passes the saved draft to final submission and preserves its server receipt",async()=>{
 const fetcher=setup();fetcher.mockResolvedValue(Response.json({receipt_id:"receipt-1"}));
 expect(await portalForm("portalAssignment",{assignmentId:"assignment-1",mode:"submit",comment:"Final comment"},new FormData())).toEqual({message:"Submitted. Receipt receipt-1."});
 expect(String(fetcher.mock.calls[0][0])).toContain("/submission");expect(fetcher.mock.calls[0][1].method).toBe("POST");
});
it("rejects an unsupported assignment file before sending it",async()=>{
 const fetcher=setup(),form=new FormData();form.set("file",new File(["executable"],"unsafe.exe"));
 await expect(portalForm("portalAssignment",{assignmentId:"assignment-1",mode:"submit",comment:""},form)).rejects.toThrow("PDF, DOCX or ZIP");expect(fetcher).not.toHaveBeenCalled();
});

it("submits a stable bank-transfer operation with PDF bytes without marking the invoice paid",async()=>{
 const fetcher=setup(),form=new FormData();form.set("operationKey","10000000-0000-4000-8000-000000000001");form.set("file",new File(["%PDF-1.4\n%%EOF"],"proof.pdf"));
 const result=await portalForm("portalFeeProof",{invoiceId:"invoice-1"},form);
 expect(String(fetcher.mock.calls[0][0])).toContain("/me/fees/invoices/invoice-1/payments/10000000-0000-4000-8000-000000000001?method=bank_transfer");
 expect(fetcher.mock.calls[0][1].method).toBe("PUT");expect(fetcher.mock.calls[0][1].headers.get("Content-Type")).toBe("application/pdf");expect(result.message).toContain("balance has not changed");
});
