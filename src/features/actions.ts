"use server";
import { dataMode } from "../lib/data/mode.ts";
import { portalJson } from "../lib/portal/client.ts";
import { studentToken } from "../lib/portal/session.ts";
import { portalForm, portalAction, portalError } from "../lib/portal/actions.ts";
import { revalidatePath } from "next/cache";
import { changePassword, getContext, requestPasswordReset, resetPassword, signIn, signOut } from "../lib/auth/index.ts";
import { find, ConflictError } from "../lib/data/types.ts";
import { systemDb } from "../lib/data/index.ts";
import { saveFile } from "../lib/files.ts";
import { UserError } from "./errors.ts";
import { forms, type FormKey } from "./forms.ts";
import { actionHandlers, formHandlers, submitQuizAttempt, type ActionName, type Ctx, type Done } from "./handlers.ts";
import { confirmRazorpay } from "./payments.ts";

export type Result = { ok: boolean; message: string; redirect?: string; errors?: Record<string, string> };

async function context(): Promise<Ctx> {
  const session = await getContext();
  if (!session) throw new UserError("Your session has ended. Sign in again.");
  return { ...session, write: systemDb(), saveFile: (bytes, ext, mime) => saveFile(session.student.id, bytes, ext, mime) };
}

async function run(work: () => Promise<Done>): Promise<Result> {
  try {
    const result = await work();
    revalidatePath("/", "layout");
    return { ok: true, ...result };
  } catch (error) {
    if (error instanceof UserError) { revalidatePath("/", "layout"); return { ok: false, message: error.message }; }
    if (error instanceof ConflictError) return { ok: false, message: "This has already been done. Refresh the page." };
    console.error(error);
    return { ok: false, message: "Something went wrong. Try again." };
  }
}

export async function submitForm(key: FormKey, formData: FormData): Promise<Result> {
  if (!Object.hasOwn(forms, key)) return { ok: false, message: "Unknown form." };
  const values = Object.fromEntries([...formData].filter(([, value]) => typeof value === "string"));
  const parsed = forms[key].schema.safeParse(values);
  if (!parsed.success) {
    const errors = Object.fromEntries(parsed.error.issues.map((i) => [String(i.path[0]), i.message]));
    return { ok: false, message: "Check the highlighted fields.", errors };
  }
  const data = parsed.data as never;
  return run(async () => {
    if (key === "login") {
      const { collegeId, password } = data as { collegeId: string; password: string };
      const error = await signIn(collegeId, password);
      if (error) throw new UserError(error);
      return { message: "Signed in.", redirect: "/" };
    }
    if (key === "forgot") {
      if(dataMode() === "fastapi")throw new UserError("Contact your administrator for manual account recovery. Email delivery is not enabled.");
      await requestPasswordReset((data as { collegeId: string }).collegeId);
      return { message: "If that college ID exists, a reset link has been sent." };
    }
    if (key === "reset") {
      if(dataMode() === "fastapi")throw new UserError("Contact your administrator for manual account recovery.");
      const { token, password } = data as { token: string; password: string };
      const error = await resetPassword(token, password);
      if (error) throw new UserError(error);
      return { message: "Password changed. You can sign in now.", redirect: "/login?reset=done" };
    }
    if (dataMode() === "fastapi" && key !== "changePassword") {
      try { return await portalForm(key, parsed.data as Record<string,unknown>, formData); }
      catch(error) { return portalError(error); }
    }
    const session = dataMode() === "fastapi" ? await getContext() : null;
    const ctx = session ?? await context();
    if (key === "changePassword") {
      const { current, password } = data as { current: string; password: string };
      const error = await changePassword(ctx.student, current, password);
      if (error) throw new UserError(error);
      return { message: "Password changed. Sign in again.", ...(dataMode() === "fastapi" ? {redirect:"/login"} : {}) };
    }
    return formHandlers[key](await context(), data, formData);
  });
}

export async function runAction(name: ActionName, id = ""): Promise<Result> {
  if (!Object.hasOwn(actionHandlers, name) || typeof id !== "string") return { ok: false, message: "Unknown action." };
  return run(async () => {
    if(dataMode() === "fastapi") {try{return await portalAction(name,id);}catch(error){return portalError(error);}}
    return actionHandlers[name](await context(), id);
  });
}

export async function submitQuiz(attemptId: string, answers: Record<string, number>): Promise<Result> {
  return run(async () => {
    if(dataMode() === "fastapi"){
      const token=await studentToken();if(!token)throw new UserError("Your session has ended. Sign in again.");
      const selected=Object.fromEntries(Object.entries(answers??{}).map(([position,choice])=>[position,choice+1]));
      try{await portalJson(`/me/quiz-attempts/${encodeURIComponent(attemptId)}`,token,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({answers:selected})});return {message:"Quiz submitted."};}catch(error){return portalError(error);}
    }
    return submitQuizAttempt(await context(), String(attemptId), answers ?? {});
  });
}

export async function confirmPayment(orderId: string, paymentId: string, signature: string): Promise<Result> {
  return run(async () => {
    if(dataMode() === "fastapi")throw new UserError("Online payment is unavailable here. Contact Finance for an offline payment.");
    const ctx = await context();
    const order = await find(ctx.db, "payment_orders", { id: String(orderId) });
    if (!order) throw new UserError("Order not found.");
    const payment = await confirmRazorpay(ctx.write, order, String(paymentId), String(signature));
    return { message: "Payment successful.", redirect: `/fees/receipts/${payment.id}` };
  });
}

export async function logout() {
  await signOut();
  revalidatePath("/", "layout");
}
