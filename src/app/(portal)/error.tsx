"use client";
import { button, Notice } from "@/components/ui";

export default function PortalError({ reset }: { error: Error; reset: () => void }) {
  return (
    <div role="alert">
      <Notice tone="red" title="This page could not load">Check your connection and try again.</Notice>
      <button type="button" className={button.primary} onClick={() => reset()}>Try again</button>
    </div>
  );
}
