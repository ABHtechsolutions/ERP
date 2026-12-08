import { AuthArt } from "@/components/auth-art";
import { Glyph } from "@/components/icons";

// The whole window: artwork on the left, the sign-in form on the right. On a phone, only the form.
export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="stage grid min-h-dvh lg:grid-cols-[1.15fr_1fr]">
      <AuthArt />
      <main className="flex min-h-dvh flex-col items-center justify-between gap-10 bg-card px-6 py-10 sm:px-12 lg:px-16">
        <Glyph name="cap" size={44} />
        <div className="flex w-full max-w-sm flex-col items-center gap-6">{children}</div>
        <p className="text-center text-sm text-muted">New student? Ask the college office for your login.</p>
      </main>
    </div>
  );
}
