import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm } from "@/components/client";
import { button } from "@/components/ui";
import { isSupabase } from "@/lib/data";

export const metadata: Metadata = { title: "Forgot password" };
export const dynamic = "force-dynamic";

export default function Forgot() {
  return (
    <>
      <h1 className="text-center text-3xl font-light tracking-tight">Forgot password</h1>
      <p className="text-center text-muted">
        {isSupabase() ? "We will email a reset link to your college email address." : "Sample mode sends no email. The reset link is printed in the terminal running the app."}
      </p>
      <ActionForm form="forgot" pill />
      <Link href="/login" className={button.text}>Back to sign in</Link>
    </>
  );
}
