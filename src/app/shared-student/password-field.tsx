"use client";
import { Eye, EyeOff } from "lucide-react";
import { useState } from "react";

export function PasswordField({ className }: { className: string }) {
  const [shown, setShown] = useState(false);
  return (
    <div className="relative">
      <input className={className + " pr-12"} name="password" type={shown ? "text" : "password"}
        autoComplete="current-password" required maxLength={256} placeholder="Your password" />
      <button type="button" onClick={() => setShown(!shown)} aria-label={shown ? "Hide password" : "Show password"}
        className="absolute inset-y-0 right-0 grid w-12 place-items-center text-[#6b7280]">
        {shown ? <EyeOff size={20} strokeWidth={1.5} /> : <Eye size={20} strokeWidth={1.5} />}
      </button>
    </div>
  );
}
