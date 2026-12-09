import {dataMode} from "@/lib/data/mode";
import {UnavailableScreen} from "@/features/portal/unavailable";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ActionButton } from "@/components/client";
import { RazorpayButton } from "@/components/razorpay";
import { button, List, Notice, PageHeader, Row } from "@/components/ui";
import { byId, load } from "@/features/data";
import { rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Pay" };

export default async function Pay({ params }: { params: Promise<{ id: string }> }) {
  if(dataMode() === "fastapi")return <UnavailableScreen title="Payments" reason="Online checkout is disabled. Contact Finance for offline payment processing."/>;
  const { id } = await params;
  const [orders, items, payments] = await Promise.all([load("payment_orders"), load("fee_items"), load("payments")]);
  const order = orders.find((o) => o.id === id);
  if (!order) notFound();
  const item = byId(items);
  const payment = payments.find((p) => p.order_id === order.id);

  return (
    <>
      <PageHeader title="Payment" back={{ href: "/fees", label: "Fees" }} />
      <div className="max-w-md">
        <List>{order.item_ids.map((itemId) => <Row key={itemId} title={item.get(itemId)?.title} aside={rupees(item.get(itemId)?.amount ?? 0)} />)}</List>
        <p className="my-4 flex justify-between text-lg font-semibold"><span>Total</span><span>{rupees(order.amount)}</span></p>
        {payment ? (
          <Notice tone="green" title="Paid"><Link href={`/fees/receipts/${payment.id}`} className={button.text}>View receipt</Link></Notice>
        ) : order.provider === "razorpay" ? (
          <RazorpayButton keyId={process.env.RAZORPAY_KEY_ID!} orderId={order.id} providerOrderId={order.provider_order_id} amount={order.amount} />
        ) : (
          <>
            {order.status === "failed" && <Notice tone="red" title="The last attempt failed"><p>Nothing was charged.</p></Notice>}
            <Notice tone="neutral" title="Simulated test gateway"><p>No card details are asked for and no money moves.</p></Notice>
            <div className="flex flex-col items-start gap-4">
              <ActionButton action="simulatePaymentSuccess" id={order.id} variant="primary">Simulate successful payment</ActionButton>
              <ActionButton action="simulatePaymentFailure" id={order.id}>Simulate failed payment</ActionButton>
            </div>
          </>
        )}
      </div>
    </>
  );
}
