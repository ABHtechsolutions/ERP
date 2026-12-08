// Razorpay calls this after a payment, so a payment is recorded even if the browser closes.
import { settle } from "@/features/payments";
import { systemDb } from "@/lib/data";
import { find } from "@/lib/data/types";
import { signatureMatches } from "@/lib/domain/money";

export async function POST(request: Request) {
  const secret = process.env.RAZORPAY_WEBHOOK_SECRET;
  if (!secret) return new Response("Webhook is not configured.", { status: 404 });
  const body = await request.text();
  if (!signatureMatches(secret, body, request.headers.get("x-razorpay-signature") ?? "")) return new Response("Bad signature.", { status: 401 });
  const event = JSON.parse(body) as { event: string; payload?: { payment?: { entity?: { id: string; order_id: string; amount: number; status: string } } } };
  const payment = event.payload?.payment?.entity;
  if (event.event === "payment.captured" && payment?.status === "captured") {
    const db = systemDb();
    const order = await find(db, "payment_orders", { provider_order_id: payment.order_id });
    if (order && order.provider === "razorpay" && payment.amount === order.amount * 100) await settle(db, order, payment.id);
  }
  return new Response("ok");
}
