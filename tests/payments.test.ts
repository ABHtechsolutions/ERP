// Gateway verification and the webhook. Razorpay itself is faked here: no real gateway is contacted.
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST } from "@/app/api/payments/webhook/route";
import { confirmRazorpay, createOrder } from "@/features/payments";
import { resetSample, sampleSystemDb } from "@/lib/data/sample";
import { sign } from "@/lib/domain/money";
import { MEERA } from "@/lib/seed";

const folder = mkdtempSync(path.join(tmpdir(), "portal-pay-"));
const db = sampleSystemDb();
const reply = (body: object) => Promise.resolve(new Response(JSON.stringify(body)));
let amount = 6000;

beforeEach(() => {
  vi.stubEnv("DATA_SOURCE", "sample");
  process.env.DATA_DIR = path.join(folder, "data");
  resetSample();
  vi.stubEnv("RAZORPAY_KEY_ID", "rzp_test_fake");
  vi.stubEnv("RAZORPAY_KEY_SECRET", "secret");
  vi.stubEnv("RAZORPAY_WEBHOOK_SECRET", "hook");
  vi.stubGlobal("fetch", vi.fn((url: string) => url.endsWith("/orders") ? reply({ id: "order_ABC" }) : reply({ order_id: "order_ABC", amount, status: "captured" })));
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); amount = 6000; });
afterAll(() => rmSync(folder, { recursive: true, force: true }));

const order = async () => createOrder(db, MEERA, await db.list("fee_items", { id: "fee-fine-1" }));
const fineStatus = async () => (await db.list("fee_items", { id: "fee-fine-1" }))[0].status;

describe("Razorpay test mode", () => {
  it("refuses live keys", async () => {
    vi.stubEnv("RAZORPAY_KEY_ID", "rzp_live_abc");
    await expect(order()).rejects.toThrow("Only Razorpay test keys");
  });
  it("rejects a forged signature and leaves the fee due", async () => {
    await expect(confirmRazorpay(db, await order(), "pay_123", "forged")).rejects.toThrow("could not be verified");
    expect(await fineStatus()).toBe("due");
  });
  it("rejects a payment whose amount differs", async () => {
    amount = 100;
    await expect(confirmRazorpay(db, await order(), "pay_123", sign("secret", "order_ABC|pay_123"))).rejects.toThrow("do not match");
    expect(await fineStatus()).toBe("due");
  });
  it("records a verified payment", async () => {
    const payment = await confirmRazorpay(db, await order(), "pay_123", sign("secret", "order_ABC|pay_123"));
    expect(payment.amount).toBe(60);
    expect(await fineStatus()).toBe("paid");
  });
});

describe("webhook", () => {
  const body = JSON.stringify({ event: "payment.captured", payload: { payment: { entity: { id: "pay_9", order_id: "order_ABC", amount: 6000, status: "captured" } } } });
  const call = (signature: string) => POST(new Request("http://x/api/payments/webhook", { method: "POST", body, headers: { "x-razorpay-signature": signature } }));

  it("rejects a bad signature", async () => {
    await order();
    expect((await call("nope")).status).toBe(401);
    expect(await fineStatus()).toBe("due");
  });
  it("records the payment once even if delivered twice", async () => {
    await order();
    expect((await call(sign("hook", body))).status).toBe(200);
    expect((await call(sign("hook", body))).status).toBe(200);
    expect(await fineStatus()).toBe("paid");
    expect(await db.list("payments", { provider_payment_id: "pay_9" })).toHaveLength(1);
  });
});
