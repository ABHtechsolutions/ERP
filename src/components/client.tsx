"use client";
import { zodResolver } from "@hookform/resolvers/zod";
import { Eye, EyeOff, LogOut, Printer } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useState, useTransition, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { logout, runAction, submitForm, type Result } from "@/features/actions";
import { forms, type Field, type FormKey, type Option } from "@/features/forms";
import type { ActionName } from "@/features/handlers";
import { button } from "./ui";

const TOAST = "portal:toast";
export const toast = (message: string) => window.dispatchEvent(new CustomEvent(TOAST, { detail: message }));

/** One live region for success messages, so they survive the page refreshing around a form. */
export function Toaster() {
  const [message, setMessage] = useState("");
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const show = (event: Event) => {
      clearTimeout(timer);
      setMessage((event as CustomEvent<string>).detail);
      timer = setTimeout(() => setMessage(""), 8000);
    };
    window.addEventListener(TOAST, show);
    return () => { window.removeEventListener(TOAST, show); clearTimeout(timer); };
  }, []);
  return (
    <div role="status" aria-live="polite" className="no-print pointer-events-none fixed inset-x-4 bottom-20 z-20 flex justify-center md:bottom-6">
      {message && <p className="glass-soft pointer-events-auto max-w-md rounded-md px-4 py-3 font-semibold text-green">{message}</p>}
    </div>
  );
}

function useFinish() {
  const router = useRouter();
  return (result: Result) => {
    if (result.ok && result.message) toast(result.message);
    if (result.ok && result.redirect) router.push(result.redirect);
  };
}

type FormProps = {
  form: FormKey; options?: Record<string, Option[]>; defaults?: Record<string, string | boolean>; hidden?: Record<string, string>;
  fields?: Field[]; submitLabel?: string; keepValues?: boolean; secondary?: boolean;
  /** Rounded fields with floating labels, for the sign-in screens. */
  pill?: boolean; beforeSubmit?: ReactNode;
};

export function ActionForm({ form, options = {}, defaults = {}, hidden = {}, fields, submitLabel, keepValues, secondary, pill, beforeSubmit }: FormProps) {
  const definition = forms[form];
  const list = fields ?? definition.fields;
  const prefix = useId();
  const finish = useFinish();
  const [pending, start] = useTransition();
  const [failure, setFailure] = useState("");
  const [shown, setShown] = useState<Record<string, boolean>>({});
  const initial = { ...Object.fromEntries(list.filter((f) => f.type !== "file").map((f) => [f.name, f.type === "checkbox" ? false : ""])), ...defaults, ...hidden };
  const { register, handleSubmit, reset, setError, clearErrors, formState: { errors } } = useForm<Record<string, unknown>>({
    resolver: zodResolver(definition.schema as never) as never, defaultValues: initial,
  });

  const submit = (event: React.FormEvent<HTMLFormElement>) => {
    const element = event.currentTarget;
    setFailure("");
    void handleSubmit(() => {
      const data = new FormData(element);
      for (const field of list.filter((f) => f.type === "file")) {
        const file = data.get(field.name) as File | null;
        if (!file?.size && field.optional) continue;
        const problem = !file?.size ? "Choose a file." : file.size > 10 * 1024 * 1024 ? "That file is over the 10 MB limit." : "";
        if (problem) return setError(field.name, { message: problem });
      }
      start(async () => {
        try {
          const result = await submitForm(form, data);
          if (result.errors) for (const [name, message] of Object.entries(result.errors)) setError(name, { message });
          if (!result.ok) return setFailure(result.message);
          clearErrors();
          if (!keepValues) { reset(); element.reset(); }
          finish(result);
        } catch {
          setFailure("Could not reach the server. Check your connection and try again.");
        }
      });
    })(event);
  };

  return (
    <form method="post" onSubmit={submit} noValidate className={`flex flex-col gap-4 ${pill ? "w-full" : "max-w-md"}`}>
      {Object.keys(hidden).map((name) => <input key={name} type="hidden" {...register(name)} />)}
      {list.map((field) => {
        const id = `${prefix}-${field.name}`;
        const error = errors[field.name]?.message as string | undefined;
        const describe = [field.hint && `${id}-hint`, error && `${id}-error`].filter(Boolean).join(" ") || undefined;
        const shared = { id, "aria-invalid": error ? true : undefined, "aria-describedby": describe, ...register(field.name) };
        const box = `w-full border bg-field text-base ${pill ? "rounded-md shadow-sm" : field.type === "textarea" ? "rounded-lg px-5" : "rounded-full px-5"} ${error ? "border-red" : "border-edge"}`;
        let control: ReactNode;
        if (field.type === "textarea") control = <textarea {...shared} rows={4} className={`${box} py-2`} />;
        else if (field.type === "select" || field.type === "rating") {
          const choices = field.type === "rating"
            ? [1, 2, 3, 4, 5].map((n) => ({ value: String(n), label: `${n}${n === 1 ? " (poor)" : n === 5 ? " (very good)" : ""}` }))
            : (options[field.name] ?? field.options ?? []);
          control = (
            <select {...shared} className={`${box} h-12`}>
              <option value="">Choose…</option>
              {choices.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          );
        } else if (field.type === "checkbox") control = null;
        else if (field.type === "file") control = <input {...shared} type="file" accept={field.accept} className={`${box.replace("px-5", "px-2")} min-h-12 py-2 file:mr-3 file:rounded-full file:border-0 file:bg-surface file:px-4 file:py-1 file:font-semibold file:text-ink`} />;
        else {
          const secret = field.type === "password";
          const visible = Boolean(shown[field.name]);
          control = (
            <div className="relative">
              <input {...shared} type={secret && visible ? "text" : (field.type ?? "text")} autoComplete={field.autoComplete}
                placeholder={pill ? " " : undefined} autoCapitalize={secret ? "off" : undefined} spellCheck={secret ? false : undefined}
                className={`${box} ${pill ? "peer h-14 px-6 pt-4" : "h-12"} ${secret ? "pr-14" : ""}`} />
              {/* Looks like a placeholder when empty, then moves up so the field stays labelled while typing. */}
              {pill && (
                <label htmlFor={id} className="pointer-events-none absolute top-2 left-6 text-sm text-muted peer-placeholder-shown:top-4 peer-placeholder-shown:text-base peer-focus:top-2 peer-focus:text-sm">
                  {field.label}
                </label>
              )}
              {secret && (
                <button type="button" aria-label={`${visible ? "Hide" : "Show"} ${field.label.toLowerCase()}`} aria-pressed={visible}
                  onClick={() => setShown((s) => ({ ...s, [field.name]: !visible }))}
                  className={`absolute top-1/2 right-1 flex size-11 -translate-y-1/2 items-center justify-center text-muted ${pill ? "right-2 rounded-full" : "rounded-md"}`}>
                  {visible ? <Eye size={20} strokeWidth={1.5} aria-hidden /> : <EyeOff size={20} strokeWidth={1.5} aria-hidden />}
                </button>
              )}
            </div>
          );
        }

        return (
          <div key={field.name} className="flex flex-col gap-1">
            {field.type === "checkbox" ? (
              <label className="flex min-h-11 items-center gap-3">
                <input type="checkbox" {...shared} className="size-5 accent-accent" />
                {field.label}
              </label>
            ) : !pill && (
              <label htmlFor={id} className="text-sm font-semibold">{field.label}</label>
            )}
            {control}
            {field.hint && <p id={`${id}-hint`} className={`text-sm text-muted ${pill ? "px-6" : ""}`}>{field.hint}</p>}
            {error && <p id={`${id}-error`} className={`text-sm font-semibold text-red ${pill ? "px-6" : ""}`}>{error}</p>}
          </div>
        );
      })}
      {failure && <p role="alert" className="rounded-md border border-red-line bg-red-soft p-3 text-red">{failure}</p>}
      {beforeSubmit}
      <button type="submit" disabled={pending}
        className={pill ? "min-h-14 rounded-md bg-blue text-on-blue px-6 font-semibold shadow-sm hover:bg-blue-deep disabled:opacity-60" : secondary ? button.secondary : button.primary}>
        {pending ? "Please wait…" : (submitLabel ?? definition.submit)}
      </button>
    </form>
  );
}

export function ActionButton({ action, id, children, variant = "secondary", confirm }: { action: ActionName; id?: string; children: ReactNode; variant?: keyof typeof button; confirm?: string }) {
  const finish = useFinish();
  const [pending, start] = useTransition();
  const [failure, setFailure] = useState("");
  return (
    <span className="no-print inline-flex flex-col items-start gap-1">
      <button type="button" disabled={pending} className={button[variant]}
        onClick={() => {
          if (confirm && !window.confirm(confirm)) return;
          setFailure("");
          start(async () => {
            try {
              const result = await runAction(action, id);
              if (!result.ok) setFailure(result.message);
              finish(result);
            } catch {
              setFailure("Could not reach the server. Try again.");
            }
          });
        }}>
        {pending ? "Please wait…" : children}
      </button>
      {failure && <span role="alert" className="text-sm font-semibold text-red">{failure}</span>}
    </span>
  );
}

export function PrintButton() {
  return (
    <button type="button" className={`no-print ${button.secondary}`} onClick={() => window.print()}>
      <Printer size={20} strokeWidth={1.5} aria-hidden /> Print or save as PDF
    </button>
  );
}

export function LogoutButton() {
  const router = useRouter();
  const [pending, start] = useTransition();
  return (
    <button type="button" disabled={pending} className={button.secondary}
      onClick={() => start(async () => { await logout(); router.replace("/login"); router.refresh(); })}>
      <LogOut size={20} strokeWidth={1.5} aria-hidden /> {pending ? "Signing out…" : "Sign out"}
    </button>
  );
}

/** Re-reads the page on a timer, for the simulated live tracking. */
export function AutoRefresh({ seconds }: { seconds: number }) {
  const router = useRouter();
  useEffect(() => {
    const timer = setInterval(() => router.refresh(), seconds * 1000);
    return () => clearInterval(timer);
  }, [router, seconds]);
  return null;
}
