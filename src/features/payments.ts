// Payments. Card details are never collected or stored by this app.
import { randomBytes } from "node:crypto";
import type { Row } from "../lib/schema.ts";
import { sign, signatureMatches } from "../lib/domain/money.ts";
import { ConflictError, find, type Writer } from "../lib/data/types.ts";
import { UserError } from "./errors.ts";

export function razorpayKeys() {
  const id = process.env.RAZORPAY_KEY_ID, secret = process.env.RAZORPAY_KEY_SECRET;
  if (!id || !secret) return null;
  if (!id.startsWith("rzp_test_")) throw new UserError("Only Razorpay test keys are allowed. Live keys are rejected.");
  return { id, secret };
}

async function razorpay<T>(path: string, body?: object): Promise<T> {
  const keys = razorpayKeys()!;
  const response = await fetch(`https://api.razorpay.com/v1/${path}`, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Basic ${Buffer.from(`${keys.id}:${keys.secret}`).toString("base64")}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(15_000),
  });
  if (!response.ok) throw new UserError("The payment gateway did not accept the request. Try again.");
  return response.json() as Promise<T>;
}

export async function createOrder(write: Writer, studentId: string, items: Row<"fee_items">[]) {
  if (!items.length) throw new UserError("Choose at least one due item.");
  const amount = items.reduce((sum, item) => sum + item.amount, 0);
  const provider = razorpayKeys() ? "razorpay" : "simulated";
  const providerOrderId = provider === "razorpay"
    ? (await razorpay<{ id: string }>("orders", { amount: amount * 100, currency: "INR" })).id
    : `order_sim_${randomBytes(8).toString("hex")}`;
  return write.insert("payment_orders", {
    student_id: studentId, item_ids: items.map((i) => i.id), amount, provider, provider_order_id: providerOrderId,
    status: "created", created_at: new Date().toISOString(),
  });
}

/** Records a verified payment once. Safe to call again for the same order (browser and webhook both do). */
export async function settle(write: Writer, order: Row<"payment_orders">, providerPaymentId: string) {
  const existing = await find(write, "payments", { order_id: order.id });
  if (existing) return existing;
  let payment: Row<"payments">;
  try {
    payment = await write.insert("payments", {
      student_id: order.student_id, order_id: order.id, provider_payment_id: providerPaymentId, amount: order.amount,
      receipt_no: `SC-RCT-${randomBytes(4).toString("hex").toUpperCase()}`, paid_at: new Date().toISOString(),
    });
  } catch (error) {
    // The browser and the webhook can arrive together; the unique order_id lets only one of them record it.
    const recorded = error instanceof ConflictError && (await find(write, "payments", { order_id: order.id }));
    if (recorded) return recorded;
    throw error;
  }
  await write.update("payment_orders", order.id, { status: "paid" });
  let paidTwice = 0;
  for (const itemId of order.item_ids) {
    const item = await find(write, "fee_items", { id: itemId, student_id: order.student_id });
    if (!item) continue;
    if (item.status === "paid") paidTwice += item.amount;
    else await write.update("fee_items", item.id, { status: "paid" });
  }
  if (paidTwice) await write.insert("refunds", {
    student_id: order.student_id, payment_id: payment.id, amount: paidTwice, reason: "Automatic: item was already paid",
    status: "pending", created_at: new Date().toISOString(),
  });
  return payment;
}

const simulatorSecret = randomBytes(32).toString("hex");

/** The built-in test gateway: it signs on the server and the result goes through the same check as a real one. */
export async function simulatePayment(write: Writer, order: Row<"payment_orders">, succeed: boolean) {
  if (order.provider !== "simulated") throw new UserError("This order must be paid through the gateway.");
  if (order.status === "paid") throw new UserError("This order is already paid.");
  if (!succeed) {
    await write.update("payment_orders", order.id, { status: "failed" });
    throw new UserError("Payment failed. Nothing was charged. You can try again.");
  }
  const paymentId = `pay_sim_${randomBytes(8).toString("hex")}`;
  const message = `${order.provider_order_id}|${paymentId}`;
  if (!signatureMatches(simulatorSecret, message, sign(simulatorSecret, message))) throw new UserError("Payment could not be verified.");
  return settle(write, order, paymentId);
}

export async function confirmRazorpay(write: Writer, order: Row<"payment_orders">, paymentId: string, signature: string) {
  const keys = razorpayKeys();
  if (!keys || order.provider !== "razorpay") throw new UserError("Razorpay is not set up for this order.");
  if (!/^pay_[A-Za-z0-9]+$/.test(paymentId) || !signatureMatches(keys.secret, `${order.provider_order_id}|${paymentId}`, signature))
    throw new UserError("Payment could not be verified. If money was taken, raise a help ticket.");
  let payment = await razorpay<{ order_id: string; amount: number; status: string }>(`payments/${paymentId}`);
  if (payment.order_id !== order.provider_order_id || payment.amount !== order.amount * 100) throw new UserError("Payment details do not match this order.");
  if (payment.status === "authorized") payment = await razorpay(`payments/${paymentId}/capture`, { amount: order.amount * 100, currency: "INR" });
  if (payment.status !== "captured") throw new UserError("The payment is not complete yet.");
  return settle(write, order, paymentId);
}
