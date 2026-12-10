import "server-only";
import { cache } from "react";
import { redirect } from "next/navigation";
import { studentRequest } from "./student-request.ts";
import { studentToken } from "./session.ts";
export const studentApi=cache(async <T>(path:string):Promise<T>=>{
  const token=await studentToken();if(!token)redirect("/login");
  return studentRequest<T>(path,token);
});
export type PublishedResult={id:string;semester:string;version:number;gpa_scale:number;sgpa:number|null;cgpa:number|null;published_at:string;promotion_status:string|null;courses?:Array<{offering_id:string;course_code:string;course_title:string;internal_marks:number|null;external_marks:number|null;total_marks:number|null;grade:string|null}>};

export type AttendanceCount={present:number;absent:number;late:number;excused:number;counted_sessions:number;percentage:number|null;below_minimum:boolean|null};
export type AttendanceReport={minimum_percentage:number|null;overall:AttendanceCount;courses:Array<AttendanceCount&{offering_id:string}>};
