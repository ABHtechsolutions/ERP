import {afterEach,expect,it,vi} from "vitest";
import {studentReader,studentRow,UnconnectedScreenError,type Profile} from "../src/lib/portal/student-reader";
const profile:Profile={id:"student-1",institution:"synthetic",name:"Tester",roll_number:"CSE001",program:"CSE",semester:1,email:null,mobile:null,address:null,emergency_contact:null,email_notifications:true,sms_notifications:false};
afterEach(()=>{vi.unstubAllEnvs();vi.unstubAllGlobals();});
function transport(data:Record<string,unknown>){vi.stubEnv("PORTAL_BACKEND_URL","http://127.0.0.1:8028");const fn=vi.fn().mockImplementation((url:URL)=>{const value=data[url.pathname.replace("/api/v1","")+url.search] ?? (url.pathname.endsWith("/timetable") ? {timezone:"Asia/Kolkata",sessions:[]} : undefined);return Promise.resolve(value===undefined?new Response(null,{status:503}):Response.json(value));});vi.stubGlobal("fetch",fn);return fn;}
it("maps published marks and feedback without guessing timestamps or missing profile metadata",async()=>{
 transport({"/me/courses":[{id:"offering-1",code:"CSE101",title:"Computing"}],"/me/assignments":[{id:"assignment-1",course_code:"CSE101",status:"Graded",score:9,feedback:"Good work",maximum_marks:10,can_submit:false,submission:null}]});
 const reader=studentReader("synthetic-token",profile);
 expect((await reader.list("grades"))[0]).toMatchObject({marks:9,feedback:"Good work",graded_at:null,student_id:"student-1"});
 expect((await reader.list("assignments"))[0]).toMatchObject({course_id:"offering-1",max_marks:10,backend_can_submit:false});
 expect(studentRow(profile)).toMatchObject({department:"Not recorded",date_of_birth:""});
});
it("keeps real backend failures and unsupported workflows visible",async()=>{
 transport({});const reader=studentReader("synthetic-token",profile);
 await expect(reader.list("results")).rejects.toBeInstanceOf(UnconnectedScreenError);
 await expect(reader.list("courses")).rejects.toMatchObject({status:503});
});
it("refuses ambiguous offering matches and caches API reads only within one Reader",async()=>{
 const fetcher=transport({"/me/courses":[{id:"a",code:"CSE101"},{id:"b",code:"CSE101"}],"/me/assignments":[{id:"assignment-1",course_code:"CSE101"}]});
 const reader=studentReader("synthetic-token",profile);
 await expect(reader.list("assignments")).rejects.toThrow("unambiguously");
 await reader.list("courses");expect(fetcher).toHaveBeenCalledTimes(2);
 await studentReader("other-student-token",{...profile,id:"student-2"}).list("courses");expect(fetcher).toHaveBeenCalledTimes(3);
});
it("retains dates for dated sessions, including cancellations, instead of repeating classes weekly",async()=>{
 vi.useFakeTimers();vi.setSystemTime(new Date("2026-12-10T12:00:00Z"));
 const fn=transport({"/me/timetable?start=2026-10-15&end=2026-11-14":{timezone:"Asia/Kolkata",sessions:[{id:"session-1",offering_id:"offering-1",starts_at:"2026-12-10T09:00:00+05:30",ends_at:"2026-12-10T10:00:00+05:30",status:"cancelled",classroom:"Lab"}]}});
 try {const reader=studentReader("synthetic-token",profile);expect((await reader.list("class_slots"))[0]).toMatchObject({session_date:"2026-12-10",start_time:"09:00"});expect((await reader.list("class_changes"))[0]).toMatchObject({kind:"cancelled",date:"2026-12-10"});expect(fn).toHaveBeenCalledTimes(4);}finally{vi.useRealTimers();}
});

it("converts ledger paise to UI rupees, including partial balances",async()=>{transport({"/me/fees":{invoices:[{id:"invoice",description:"Synthetic fee",due_on:"2026-12-30",outstanding_paise:12550,amount_paise:500000}]}});expect((await studentReader("synthetic-token",profile).list("fee_items"))[0]).toMatchObject({amount:125.5,status:"due"});});

it("uses the published offering ID across repeated course codes and hides ungraded marks",async()=>{
 transport({"/me/courses":[{id:"first-term",code:"CSE101"},{id:"second-term",code:"CSE101"}],"/me/assignments":[{id:"assignment",offering_id:"second-term",course_code:"CSE101",status:"Under review",score:9,submission:null}]});
 const reader=studentReader("token",profile);expect((await reader.list("assignments"))[0].course_id).toBe("second-term");expect(await reader.list("grades")).toEqual([]);
});

it("primes existing dashboard reads once per request without sharing another Student's data",async()=>{
 vi.useFakeTimers();vi.setSystemTime(new Date("2026-12-10T12:00:00Z"));
 const fetcher=transport({"/me/ui-bootstrap?anchor=2026-12-10":{"/me/courses":[{id:"scoped-offering",code:"CSE101",title:"Scoped course"}],"/me/fees":{invoices:[]}}});
 try{
  const reader=studentReader("student-one",profile);await reader.prefetchDashboard!();
  expect((await reader.list("courses"))[0].id).toBe("scoped-offering");await reader.list("fee_items");expect(fetcher).toHaveBeenCalledTimes(1);expect(fetcher.mock.calls[0][1].signal).toBeInstanceOf(AbortSignal);
  const other=studentReader("student-two",{...profile,id:"other"});await other.prefetchDashboard!();expect(fetcher).toHaveBeenCalledTimes(2);
 }finally{vi.useRealTimers();}
});

it('links calendar publication and cancellation notices to their scoped event',async()=>{
 transport({'/me/notifications':[{id:'notice-1',kind:'calendar_published',record_id:'event-1'},{id:'notice-2',kind:'calendar_cancelled',record_id:'event-2'}]});
 const notices=await studentReader('token',profile).list('notifications');
 expect(notices.map(n=>n.link)).toEqual(['/academics/calendar?event=event-1','/academics/calendar?event=event-2']);
});


it("shares one pending bootstrap between layout and home, including notification reads",async()=>{
 vi.useFakeTimers();vi.setSystemTime(new Date("2026-12-15T12:00:00Z"));
 const fetcher=transport({"/me/ui-bootstrap?anchor=2026-12-15":{"/me/courses":[{id:"own-course",code:"CSE101"}],"/me/notifications":[{id:"own-notice",kind:"assignment_published"}]}});
 try{
  const reader=studentReader("synthetic-student",profile);
  const layout=reader.prefetchDashboard!(),home=reader.prefetchDashboard!();
  expect(layout).toBe(home);await Promise.all([layout,home]);
  const [courses,notices]=await Promise.all([reader.list("courses"),reader.list("notifications")]);
  expect(courses[0].id).toBe("own-course");expect(notices[0].id).toBe("own-notice");expect(fetcher).toHaveBeenCalledTimes(1);
 }finally{vi.useRealTimers();}
});

it("keeps a failed bootstrap visible and limits deduplication to one Reader request",async()=>{
 const fetcher=transport({});const reader=studentReader("student-one",profile);
 await expect(reader.prefetchDashboard!()).rejects.toMatchObject({status:503});
 await expect(reader.prefetchDashboard!()).rejects.toMatchObject({status:503});expect(fetcher).toHaveBeenCalledTimes(1);
 await expect(studentReader("student-two",{...profile,id:"other"}).prefetchDashboard!()).rejects.toMatchObject({status:503});
 expect(fetcher).toHaveBeenCalledTimes(2);
});
