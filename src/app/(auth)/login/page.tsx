import type { Metadata } from "next";
import Link from "next/link";
import { dataMode } from "@/lib/data/mode";
import { ActionForm } from "@/components/client";
import { Notice } from "@/components/ui";

export const metadata: Metadata = { title: "Sign in" };

export default async function Login({ searchParams }: { searchParams: Promise<{ reset?: string;session?:string }> }) {
  const { reset,session } = await searchParams;
  return (
    <>
      <header className="text-center">
        <h1 className="text-3xl font-light tracking-tight">Welcome back</h1>
        <p className="mt-2 text-muted">Sign in to the student portal to see what is due and what to do next.</p>
      </header>
      {session === "expired" && <Notice tone="neutral" title="Session ended">Please sign in again to continue.</Notice>}
      {reset === "done" && <Notice tone="green" title="Password changed">Sign in with your new password.</Notice>}
      <ActionForm form="login" pill beforeSubmit={
        <Link href="/forgot-password" className="inline-flex min-h-11 items-center self-end rounded-md px-2 text-sm font-semibold">Forgot password?</Link>
      } />
      {process.env.PORTAL_BACKEND_URL && dataMode() !== "fastapi" && (
        <Link href="/shared-student" className="text-sm font-semibold">Sign in to shared Student assignments</Link>
      )}
    </>
  );
}
