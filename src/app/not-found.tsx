import Link from "next/link";
import { button, Empty } from "@/components/ui";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-sm px-4 py-12">
      <Empty title="Page not found"><Link href="/" className={button.text}>Go to Home</Link></Empty>
    </main>
  );
}
