"use client";
// Opens Razorpay's own test checkout. Card details are entered on Razorpay's side, never in this app.
import { useRouter } from "next/navigation";
import { useState } from "react";
import { confirmPayment } from "@/features/actions";
import { toast } from "./client";
import { button } from "./ui";

type Response = { razorpay_payment_id: string; razorpay_signature: string };
declare global {
  interface Window { Razorpay?: new (options: object) => { open: () => void } }
}

const loadScript = () => new Promise<void>((resolve, reject) => {
  if (window.Razorpay) return resolve();
  const script = document.createElement("script");
  script.src = "https://checkout.razorpay.com/v1/checkout.js";
  script.onload = () => resolve();
  script.onerror = () => reject(new Error("blocked"));
  document.head.append(script);
});

export function RazorpayButton({ keyId, orderId, providerOrderId, amount }: { keyId: string; orderId: string; providerOrderId: string; amount: number }) {
  const router = useRouter();
  const [failure, setFailure] = useState("");
  const pay = async () => {
    setFailure("");
    try {
      await loadScript();
      new window.Razorpay!({
        key: keyId, order_id: providerOrderId, amount: amount * 100, currency: "INR", name: "Sample College (test)",
        handler: async (response: Response) => {
          const result = await confirmPayment(orderId, response.razorpay_payment_id, response.razorpay_signature);
          if (!result.ok) return setFailure(result.message);
          toast(result.message);
          router.push(result.redirect!);
        },
      }).open();
    } catch {
      setFailure("Could not open the payment window. Check your connection.");
    }
  };
  return (
    <>
      <button type="button" className={button.primary} onClick={pay}>Pay with Razorpay (test)</button>
      {failure && <p role="alert" className="mt-2 font-semibold text-red">{failure}</p>}
    </>
  );
}
