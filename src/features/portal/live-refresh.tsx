"use client";
import {useEffect,useTransition} from "react";
import {useRouter} from "next/navigation";

/** Refresh visible workflow records without interrupting typing or submissions. */
export function WorkflowLiveRefresh(){
  const router=useRouter();const [pending,startTransition]=useTransition();
  useEffect(()=>{
    const refresh=()=>{
      if(pending||document.visibilityState!=="visible"||document.activeElement?.matches("input,textarea,select,[contenteditable=true],button:disabled"))return;
      startTransition(()=>router.refresh());
    };
    const timer=window.setInterval(refresh,15000);
    window.addEventListener("focus",refresh);
    return ()=>{window.clearInterval(timer);window.removeEventListener("focus",refresh);};
  },[pending,router]);
  return null;
}
