import "server-only";
import { redirect } from "next/navigation";
import { portalJson, PortalApiError } from "./client.ts";
/** A session may expire after the layout's profile check, while its other reads run. */
export async function studentRequest<T>(path:string,token:string):Promise<T>{
  try{return await portalJson<T>(path,token);}
  catch(error){
    if(error instanceof PortalApiError && error.status===401)redirect("/login?session=expired");
    throw error;
  }
}
