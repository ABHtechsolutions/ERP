import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm } from "@/components/client";
import { button } from "@/components/ui";

export const metadata: Metadata = { title: "Reset password" };

export default async function Reset({ searchParams }: { searchParams: Promise<{ token?: string }> }) {
  const { token = "" } = await searchParams;
  return (
    <>
      <h1 className="text-center text-3xl font-light tracking-tight">Set a new password</h1>
      <ActionForm form="reset" hidden={{ token }} pill />
      <Link href="/login" className={button.text}>Back to sign in</Link>
    </>
  );
}
