import {SharedClass} from "@/features/portal/timetable";
export default async function ClassPage({params}:{params:Promise<{id:string}>}){return <SharedClass id={(await params).id}/>;}
