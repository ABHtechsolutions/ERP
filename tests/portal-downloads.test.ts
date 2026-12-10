import {afterEach,expect,it,vi} from "vitest";
vi.mock("../src/lib/portal/session",()=>({studentToken:vi.fn().mockResolvedValue("synthetic-token")}));
import {GET} from "../src/app/api/portal/[...path]/route";
import {studentToken} from "../src/lib/portal/session";
const assignment="10000000-0000-4000-8000-000000000001",receipt="20000000-0000-4000-8000-000000000001";
const path=["assignments",assignment,"receipts",receipt,"file"];
function setup(){vi.stubEnv("DATA_SOURCE","fastapi");vi.stubEnv("PORTAL_BACKEND_URL","http://127.0.0.1:8028");vi.mocked(studentToken).mockResolvedValue("synthetic-token");}
afterEach(()=>{vi.unstubAllEnvs();vi.unstubAllGlobals();});
it("streams only authorized submission downloads and preserves private download headers",async()=>{
 setup();const fetcher=vi.fn().mockResolvedValue(new Response("synthetic",{headers:{"Content-Type":"application/pdf","Content-Disposition":"attachment; filename=submission.pdf"}}));vi.stubGlobal("fetch",fetcher);
 const response=await GET(new Request("http://localhost/api/portal/"+path.join("/")),{params:Promise.resolve({path})});
 expect(await response.text()).toBe("synthetic");expect(response.headers.get("Cache-Control")).toBe("no-store");expect(response.headers.get("X-Content-Type-Options")).toBe("nosniff");
 expect(fetcher.mock.calls[0][1].headers.Authorization).toBe("Bearer synthetic-token");
});
it("handles an expired download session without a runtime exception",async()=>{
 setup();vi.stubGlobal("fetch",vi.fn().mockResolvedValue(new Response(null,{status:401})));
 expect((await GET(new Request("http://localhost"),{params:Promise.resolve({path})})).status).toBe(401);
});
it("turns a failed backend download connection into a safe 503",async()=>{
 setup();vi.stubGlobal("fetch",vi.fn().mockRejectedValue(new Error("private connection detail")));
 const response=await GET(new Request("http://localhost"),{params:Promise.resolve({path})});expect(response.status).toBe(503);expect(await response.text()).not.toContain("private connection detail");
});
it("does not forward an arbitrary or unauthenticated path",async()=>{
 setup();const fetcher=vi.fn();vi.stubGlobal("fetch",fetcher);
 expect((await GET(new Request("http://localhost"),{params:Promise.resolve({path:["staff","audit"]})})).status).toBe(404);
 vi.mocked(studentToken).mockResolvedValue(undefined);expect((await GET(new Request("http://localhost"),{params:Promise.resolve({path})})).status).toBe(401);expect(fetcher).not.toHaveBeenCalled();
});

it.each(["start=2026-02-30&end=2026-03-01&format=ics","start=2026-12-01&end=2027-01-02&format=csv","start=2026-12-01&end=2026-12-03&format=html"])("rejects malformed timetable export query %s",async query=>{
 setup();const fetcher=vi.fn();vi.stubGlobal("fetch",fetcher);expect((await GET(new Request("http://localhost/api/portal/timetable/export?"+query),{params:Promise.resolve({path:["timetable","export"]})})).status).toBe(400);expect(fetcher).not.toHaveBeenCalled();
});
it("forwards only validated timetable export options",async()=>{
 setup();const fetcher=vi.fn().mockResolvedValue(new Response("BEGIN:VCALENDAR"));vi.stubGlobal("fetch",fetcher);
 const response=await GET(new Request("http://localhost/api/portal/timetable/export?start=2026-12-01&end=2026-12-31&format=ics&private=discard"),{params:Promise.resolve({path:["timetable","export"]})});
 expect(response.status).toBe(200);expect(String(fetcher.mock.calls[0][0])).toContain("start=2026-12-01&end=2026-12-31&format=ics");expect(String(fetcher.mock.calls[0][0])).not.toContain("private");
});
