/** Redirect old integration-test bookmarks into the original Student UI. */
export function legacyStudentDestination(view:string|null,id:string|null=null):string {
  const routes:Record<string,string>={dashboard:"/",courses:"/academics/courses",assignments:"/assignments",quizzes:"/academics/quizzes",attendance:"/academics/attendance",timetable:"/academics/timetable",exams:"/academics/exams",results:"/academics/results",fees:"/fees",logistics:"/more/hostel",leave:"/more/requests",support:"/more/help",notifications:"/notifications",notices:"/academics/notices",documents:"/more/documents",profile:"/more/profile",feedback:"/more/feedback",library:"/more/library",placements:"/more/placements",alumni:"/more/alumni",chat:"/more/messages"};
  const target=routes[view??"dashboard"]??"/";
  if(id&&/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)&&["courses","assignments","chat"].includes(view??""))return target+"/"+id;
  return target;
}
export function studentOidcRoute(path:string):boolean {
  return path==="/api/v1/auth/oidc/start"||path==="/api/v1/auth/oidc/callback";
}
