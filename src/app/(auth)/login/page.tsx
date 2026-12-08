import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm } from "@/components/client";
import { Notice } from "@/components/ui";
import { isSupabase } from "@/lib/data";
import { DEMO_PASSWORD } from "@/lib/seed";

export const metadata: Metadata = { title: "Sign in" };

export default async function Login({ searchParams }: { searchParams: Promise<{ reset?: string }> }) {
  const { reset } = await searchParams;
  return (
    <>
      <header className="text-center">
        <h1 className="text-3xl font-light tracking-tight">Welcome back</h1>
        <p className="mt-2 text-muted">Sign in to the Sample College student portal to see what is due and what to do next.</p>
      </header>
      {reset === "done" && <Notice tone="green" title="Password changed">Sign in with your new password.</Notice>}
      <ActionForm form="login" pill beforeSubmit={
        <Link href="/forgot-password" className="inline-flex min-h-11 items-center self-end rounded-md px-2 text-sm font-semibold">Forgot password?</Link>
      } />
      {process.env.PORTAL_BACKEND_URL && (
        <Link href="/shared-student" className="text-sm font-semibold">Sign in to shared Student assignments</Link>
      )}
      {!isSupabase() && (
        <div className="w-full">
          <p className="flex items-center gap-3 text-sm text-muted before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line">Sample data</p>
          <p className="mt-3 rounded-md bg-surface p-3 text-center text-sm text-muted">
            College ID <strong className="text-ink">SC23CS041</strong>, password <strong className="text-ink">{DEMO_PASSWORD}</strong>
          </p>
        </div>
      )}
    </>
  );
}
