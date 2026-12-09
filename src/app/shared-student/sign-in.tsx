import { GraduationCap } from "lucide-react";
import { sharedSignIn } from "./actions";
import { PasswordField } from "./password-field";

const steps = [
  ["Sign in", "Use your institution code and college login."],
  ["See your day", "Classes, assignments and notices in one place."],
  ["Stay on track", "Attendance, fees and results at a glance."],
];

const field = "block w-full rounded-[14px] bg-[#f6f6f7] px-4 py-3.5 text-[15px] text-[#111827] outline-none placeholder:text-[#9ca3af] focus:ring-2 focus:ring-[#1d4ed8]";

export function SignIn({ error, unavailable }: { error?: string; unavailable: boolean }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-[#222222] p-4 sm:p-8">
      <div className="grid w-full max-w-[1040px] overflow-hidden rounded-[32px] bg-white p-2 md:grid-cols-[1.05fr_1fr]">
        <section className="relative hidden min-h-[560px] flex-col justify-between overflow-hidden rounded-[24px] p-8 text-white md:flex"
          style={{ background: "radial-gradient(60% 45% at 30% 22%, #a9d3ff 0%, rgba(169,211,255,0) 70%), linear-gradient(160deg, #2b44b8 0%, #3f8cf0 38%, #4cc3ff 62%, #3b82f6 82%, #1e2a8f 100%)" }}>
          <div className="flex items-center gap-2 text-lg font-semibold"><GraduationCap size={26} strokeWidth={1.6} /> Student Portal</div>
          <div>
            <span className="inline-block rounded-full bg-white/25 px-4 py-2 text-sm font-medium backdrop-blur">Your college, in one place</span>
            <h2 className="mt-5 text-[44px] font-medium leading-[1.05] tracking-tight">Welcome back</h2>
            <p className="mt-3 max-w-xs text-white/90">Sign in to pick up where you left off.</p>
            <ol className="mt-8 grid grid-cols-3 gap-3">
              {steps.map(([title, text], i) => (
                <li key={title} className={"flex min-h-32 flex-col justify-between rounded-[18px] p-3 text-sm " +
                  (i === 0 ? "bg-white text-[#111827]" : "bg-white/20 text-white/90 backdrop-blur")}>
                  <span className={"grid size-7 place-items-center rounded-full text-xs font-semibold " +
                    (i === 0 ? "bg-[#1d4ed8] text-white" : "border border-white/60")}>{i + 1}</span>
                  <span><strong className="block font-semibold">{title}</strong><span className="mt-1 block text-xs leading-4 opacity-90">{text}</span></span>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="flex flex-col justify-center px-6 py-10 text-[#111827] sm:px-12">
          <div className="mx-auto w-full max-w-sm">
            <h1 className="text-center text-3xl font-medium tracking-tight">Sign in</h1>
            {unavailable && <p role="alert" className="mt-5 rounded-[14px] bg-[#fef3f2] p-3 text-sm text-[#b42318]">The service is unavailable right now. Try again in a few minutes.</p>}
            {error === "1" && <p role="alert" className="mt-5 rounded-[14px] bg-[#fef3f2] p-3 text-sm text-[#b42318]">Sign-in failed. Check your institution code and login details.</p>}
            <form action={sharedSignIn} className="mt-6 grid gap-5">
              <label className="grid gap-2 text-sm font-semibold">Institution code
                <input className={field} name="institution" autoComplete="organization" required maxLength={64} placeholder="e.g. your college code" />
              </label>
              <label className="grid gap-2 text-sm font-semibold">Email or roll number
                <input className={field} name="identifier" autoComplete="username" required maxLength={254} placeholder="you@college.edu or roll number" />
              </label>
              <label className="grid gap-2 text-sm font-semibold">Password
                <PasswordField className={field} />
              </label>
              <button className="mt-1 min-h-12 rounded-[14px] bg-[#1d40d8] px-4 text-base font-semibold text-white hover:bg-[#1640b3]">Continue</button>
            </form>
            <p className="mt-6 text-center text-xs text-[#6b7280]">Forgot your password or don&rsquo;t have an account? Contact your college office.</p>
          </div>
        </section>
      </div>
    </main>
  );
}
