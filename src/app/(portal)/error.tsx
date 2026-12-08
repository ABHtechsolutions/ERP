"use client";
import { button, Notice } from "@/components/ui";

export default function PortalError({ retry }: { error: Error; retry: () => void }) {
  return (
    <div role="alert">
      <Notice tone="red" title="This page could not load">Check your connection and try again.</Notice>
      <button type="button" className={button.primary} onClick={() => retry()}>Try again</button>
    </div>
  );
}
