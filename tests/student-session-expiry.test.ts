import {afterEach,expect,it,vi} from "vitest";
vi.mock("next/navigation",()=>({redirect:vi.fn((url:string)=>{throw new Error("REDIRECT "+url);})}));
import {studentRequest} from "../src/lib/portal/student-request";
afterEach(()=>{vi.unstubAllGlobals();vi.unstubAllEnvs();});
it("returns an expired Student read to sign-in instead of crashing the dashboard",async()=>{
 vi.stubEnv("PORTAL_BACKEND_URL","http://127.0.0.1:8028");vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(null,{status:401})));
 await expect(studentRequest("/me/chat","expired-synthetic-token")).rejects.toThrow("REDIRECT /login?session=expired");
});
it.each([403,503])("preserves HTTP %s errors instead of treating them as an expired session",async status=>{
 vi.stubEnv("PORTAL_BACKEND_URL","http://127.0.0.1:8028");vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(null,{status})));
 await expect(studentRequest("/me/chat","synthetic-token")).rejects.toMatchObject({status});
});
