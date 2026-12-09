import "server-only";
import {Notice,PageHeader} from "@/components/ui";
export function UnavailableScreen({title,reason}:{title:string;reason:string}){
 return <><PageHeader title={title}/><Notice title="Not connected to the shared backend yet" tone="neutral">{reason} No sample records or simulated saves are used.</Notice></>;
}
