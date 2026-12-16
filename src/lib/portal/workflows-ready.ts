import "server-only";
import {cache} from "react";
import {portalRequest} from "./client";
export const studentWorkflowsReady=cache(async()=>{
  try {const response=await portalRequest("/auth/student-workflows");return response.ok&&(await response.json()).ready===true;}
  catch {return false;}
});
