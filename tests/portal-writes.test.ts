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
