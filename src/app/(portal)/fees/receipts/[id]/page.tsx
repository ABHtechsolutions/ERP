import {dataMode} from "@/lib/data/mode";
import {redirect} from "next/navigation";
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PrintButton } from "@/components/client";
import { Details, List, PageHeader, Row } from "@/components/ui";
import { byId, load } from "@/features/data";
import { requireStudent } from "@/lib/auth";
import { fmtDateTime } from "@/lib/domain/dates";
import { rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Receipt" };

export default async function Receipt({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if(dataMode() === "fastapi")redirect(`/api/portal/fees/receipts/${encodeURIComponent(id)}`);
  const [{ student }, payments, orders, items] = await Promise.all([requireStudent(), load("payments"), load("payment_orders"), load("fee_items")]);
  const payment = payments.find((p) => p.id === id);
  if (!payment) notFound();
  const item = byId(items);
  const order = orders.find((o) => o.id === payment.order_id)!;
  return (
    <>
      <PageHeader title="Receipt" back={{ href: "/fees", label: "Fees" }} actions={<PrintButton />} />
      <section aria-label="Payment receipt" className="max-w-xl rounded-md border border-edge p-6">
        <p className="mb-4 text-lg font-semibold">Sample College · Test receipt</p>
        <Details items={[["Receipt no.", payment.receipt_no], ["Paid", fmtDateTime(payment.paid_at)], ["Name", student.name], ["College ID", student.college_id],
          ["Method", order.provider === "razorpay" ? "Razorpay test mode" : "Simulated gateway"], ["Reference", payment.provider_payment_id]]} />
        <div className="mt-4">
          <List>{order.item_ids.map((itemId) => <Row key={itemId} title={item.get(itemId)?.title} aside={rupees(item.get(itemId)?.amount ?? 0)} />)}</List>
          <p className="mt-4 flex justify-between text-lg font-semibold"><span>Total paid</span><span>{rupees(payment.amount)}</span></p>
        </div>
        <p className="mt-4 text-sm text-muted">Test payment. Not proof of money received.</p>
      </section>
    </>
  );
}
