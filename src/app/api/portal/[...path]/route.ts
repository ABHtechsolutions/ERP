import { studentToken } from "@/lib/portal/session";
import { portalRequest } from "@/lib/portal/client";
import { dataMode } from "@/lib/data/mode";
const id="[0-9a-fA-F-]{36}";
const allowed=new RegExp(`^(results/transcript|results/${id}/marksheet|fees/receipts/${id}|exams/${id}/hall-ticket|documents/${id}/download|announcements/${id}/attachment|courses/${id}/lessons/${id}/materials/${id})$`);
export async function GET(_request:Request,{params}:{params:Promise<{path:string[]}>}){
  if(dataMode()!=="fastapi")return new Response(null,{status:404});
  const path=(await params).path.join("/");if(!allowed.test(path))return new Response(null,{status:404});
  const token=await studentToken();if(!token)return new Response(null,{status:401});
  const query=path.startsWith("documents/") && new URL(_request.url).searchParams.get("issued")==="true"?"?issued=true":"";
  const upstream=await portalRequest("/me/"+path+query,{headers:{Authorization:"Bearer "+token}});
  if(!upstream.ok)return new Response("The download is not available.",{status:upstream.status,headers:{"Cache-Control":"no-store"}});
  const headers=new Headers({"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"});
  for(const key of ["Content-Type","Content-Disposition"])if(upstream.headers.has(key))headers.set(key,upstream.headers.get(key)!);
  return new Response(upstream.body,{headers});
}
