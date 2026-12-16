import "server-only";
import { cookies } from "next/headers";
import { secureCookies } from "../secure-cookies.ts";
import { authenticatePortal } from "./auth.ts";
import { portalJson, PortalApiError } from "./client.ts";
import { studentReader, studentRow, type Profile } from "./student-reader.ts";

export const ACCESS = "portal_student_access";
export const REFRESH = "portal_student_refresh";
const options = () => ({httpOnly:true, sameSite:"lax" as const, secure:secureCookies(), path:"/"});
export async function studentToken() { return (await cookies()).get(ACCESS)?.value; }
export async function fastapiSignIn(identifier:string,password:string):Promise<string|null> {
  const institution = process.env.PORTAL_INSTITUTION;
  if (!institution) return "The institution is not configured. Contact your administrator.";
  const result = await authenticatePortal(institution,identifier,password);
  if (!result.ok) return result.message;
  const jar=await cookies();
  jar.set(ACCESS,result.tokens.access_token,{...options(),maxAge:result.tokens.expires_in});
  jar.set(REFRESH,result.tokens.refresh_token,{...options(),maxAge:60*60*24*7});
  return null;
}
export async function fastapiContext() {
  const token=await studentToken();
  if (!token) return null;
  try {
    const profile=await portalJson<Profile>("/me/profile",token);
    return {student:studentRow(profile),db:studentReader(token,profile),institution:profile.institution};
  } catch(error) {
    if (error instanceof PortalApiError && error.status===401) return null;
    throw error;
  }
}
export async function fastapiSignOut() {
  const token=await studentToken();
  try { if(token) await portalJson("/auth/logout",token,{method:"POST"}); }
  finally { const jar=await cookies();jar.delete(ACCESS);jar.delete(REFRESH); }
}
export async function fastapiChangePassword(current:string,password:string) {
  const token=await studentToken();if(!token)return "Your session has ended. Sign in again.";
  try {
    await portalJson("/auth/password",token,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({current_password:current,password})});
    const jar=await cookies();jar.delete(ACCESS);jar.delete(REFRESH);
    return null;
  }catch(error){
    if(error instanceof PortalApiError && error.status===401)return "Your current password is incorrect.";
    throw error;
  }
}
