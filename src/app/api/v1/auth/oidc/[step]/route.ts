import { NextResponse } from "next/server";
import { cookies } from "next/headers";
import { portalBackendUrl } from "@/lib/portal/client";
import { ACCESS, REFRESH } from "@/lib/portal/session";
import { dataMode } from "@/lib/data/mode";

const stateName="__Host-student_oidc_state",grantName="__Host-student_oidc_grant";
const cookieOptions={httpOnly:true,secure:true,sameSite:"lax" as const,path:"/"};
function receivedCookie(response:Response,name:string):string|null {
  for(const value of response.headers.getSetCookie()) {
    const first=value.split(";",1)[0];
    if(first.startsWith(name+"="))return first.slice(name.length+1);
  }
  return null;
}
export async function GET(request:Request,{params}:{params:Promise<{step:string}>}) {
  const configured=process.env.APP_URL;
  if(dataMode()!=="fastapi" || !configured)return new Response(null,{status:404});
  const app=new URL(configured);
  if(app.protocol!=="https:" || app.username || app.password)return new Response("Institutional sign-in requires the configured HTTPS portal address.",{status:503});
  const step=(await params).step;
  if(!["start","callback"].includes(step))return new Response(null,{status:404});
  const fail=()=>NextResponse.redirect(new URL("/login?sso=failed",app),303);
  const jar=await cookies();
  try {
    if(step==="start") {
      const response=await fetch(portalBackendUrl("/auth/oidc/start"),{redirect:"manual",cache:"no-store",signal:AbortSignal.timeout(15000)});
      const location=response.headers.get("location"),state=receivedCookie(response,stateName);
      if(response.status!==303||!location||!state||new URL(location).protocol!=="https:")return fail();
      const result=NextResponse.redirect(location,303);
      result.cookies.set(stateName,state,{...cookieOptions,maxAge:300});
      result.headers.set("Cache-Control","no-store");
      result.headers.set("Referrer-Policy","no-referrer");
      return result;
    }
    const query=new URL(request.url).searchParams,code=query.get("code"),state=query.get("state"),cookie=jar.get(stateName)?.value;
    if(!code||code.length>4096||!state||state.length>64||!cookie)return fail();
    const url=portalBackendUrl("/auth/oidc/callback");url.search=new URLSearchParams({code,state}).toString();
    const response=await fetch(url,{headers:{Cookie:stateName+"="+cookie},redirect:"manual",cache:"no-store",signal:AbortSignal.timeout(15000)});
    const grant=receivedCookie(response,grantName);
    if(!response.ok||!grant)return fail();
    const finished=await fetch(portalBackendUrl("/auth/oidc/finish"),{method:"POST",headers:{Cookie:grantName+"="+grant,"Content-Type":"application/json"},body:"{}",redirect:"error",cache:"no-store",signal:AbortSignal.timeout(15000)});
    if(!finished.ok)return fail();
    const tokens=await finished.json();
    if(typeof tokens.access_token!=="string"||typeof tokens.refresh_token!=="string"||!Number.isInteger(tokens.expires_in)||tokens.expires_in<=0||tokens.token_type!=="bearer")return fail();
    const result=NextResponse.redirect(new URL("/",app),303);
    result.cookies.set(ACCESS,tokens.access_token,{...cookieOptions,maxAge:tokens.expires_in});
    result.cookies.set(REFRESH,tokens.refresh_token,{...cookieOptions,maxAge:604800});
    result.cookies.set(stateName,"",{...cookieOptions,maxAge:0});
    result.headers.set("Cache-Control","no-store");
    result.headers.set("Referrer-Policy","no-referrer");
    return result;
  } catch {return fail();}
}
