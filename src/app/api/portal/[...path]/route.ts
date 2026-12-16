import { studentToken } from "@/lib/portal/session";
import { portalRequest, PortalApiError } from "@/lib/portal/client";
import { dataMode } from "@/lib/data/mode";
const id="[0-9a-fA-F-]{36}";
const allowed=new RegExp(`^(activities/${id}/certificate|fees/structure|timetable/export|results/transcript|results/${id}/marksheet|fees/receipts/${id}|exams/${id}/hall-ticket|documents/${id}/download|announcements/${id}/attachment|courses/${id}/lessons/${id}/materials/${id}|assignments/${id}/receipts/${id}/file)$`);
export async function GET(_request:Request,{params}:{params:Promise<{path:string[]}>}){
  if(dataMode()!=="fastapi")return new Response(null,{status:404});
  const path=(await params).path.join("/");if(!allowed.test(path))return new Response(null,{status:404});
  const token=await studentToken();if(!token)return new Response(null,{status:401});
  let query=path.startsWith("documents/") && new URL(_request.url).searchParams.get("issued")==="true"?"?issued=true":"";
  if(path==="timetable/export"){
    const input=new URL(_request.url).searchParams,start=input.get("start")??"",end=input.get("end")??"",format=input.get("format")??"";
    const valid=(v:string)=>/^\d{4}-\d{2}-\d{2}$/.test(v)&&!Number.isNaN(Date.parse(v))&&new Date(v).toISOString().slice(0,10)===v;
    const days=(Date.parse(end)-Date.parse(start))/86400000;
    if(!valid(start)||!valid(end)||days<0||days>=31||!["csv","ics"].includes(format))return new Response("Choose a valid timetable range up to 31 days.",{status:400});
    query="?"+new URLSearchParams({start,end,format});
  }
  let upstream:Response;
  try{upstream=await portalRequest("/me/"+path+query,{headers:{Authorization:"Bearer "+token}});}
  catch(error){if(error instanceof PortalApiError)return new Response("The download service is temporarily unavailable.",{status:error.status,headers:{"Cache-Control":"no-store"}});throw error;}
  if(!upstream.ok)return new Response("The download is not available.",{status:upstream.status,headers:{"Cache-Control":"no-store"}});
  const headers=new Headers({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});
  for(const key of ["Content-Type","Content-Disposition"])if(upstream.headers.has(key))headers.set(key,upstream.headers.get(key)!);
  return new Response(upstream.body,{headers});
}
