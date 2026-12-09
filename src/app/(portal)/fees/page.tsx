import { dataMode } from "@/lib/data/mode";
import { SharedFees } from "@/features/portal/screens";
import type { Metadata } from "next";
import Link from "next/link";
import { ActionButton, ActionForm } from "@/components/client";
import { Buddy, type Tip } from "@/components/pixel";
import { Disclosure, button, ListOr, PageHeader, Row, Section, Status } from "@/components/ui";
import { byId, load, sortBy, time } from "@/features/data";
import { dayKey, fmtDate } from "@/lib/domain/dates";
import { rupees } from "@/lib/domain/money";

export const metadata: Metadata = { title: "Fees" };

export default async function Fees() {
  if(dataMode() === "fastapi")return <SharedFees/>;
  const [items, payments, refunds] = await Promise.all([load("fee_items"), load("payments"), load("refunds")]);
  const today = dayKey();
  const due = sortBy(items.filter((i) => i.status === "due"), (i) => i.due_date);
  const total = due.reduce((sum, i) => sum + i.amount, 0);
  const paid = byId(payments);
  const refunded = new Set(refunds.map((r) => r.payment_id));
  const refundable = payments.filter((p) => !refunded.has(p.id));
  const dueLabel = (date: string) => (date < today ? <Status tone="red">Overdue since {fmtDate(date)}</Status> : <Status tone="amber">Due {fmtDate(date)}</Status>);
  const status = (s: string) => <Status tone={s === "paid" ? "green" : s === "refunded" ? "neutral" : "amber"}>{s === "paid" ? "Paid" : s === "refunded" ? "Refunded" : "Due"}</Status>;

  const late = due.filter((i) => i.due_date < today);
  const tips: Tip[] = [
    total > 0
      ? { text: `You owe ${rupees(total)} across ${due.length} ${due.length === 1 ? "item" : "items"}. "Pay all dues" clears everything in one go. "Pay this only" pays a single line.` }
      : { text: "You have nothing due right now. Past payments and receipts are further down this page." },
    ...(late.length ? [{ text: `${late.length} ${late.length === 1 ? "item is" : "items are"} overdue, the oldest since ${fmtDate(late[0].due_date)}. Pay ${late.length === 1 ? "it" : "those"} first.` }] : []),
    { text: "This is test mode, so no real money moves when you pay." },
  ];

  return (
    <>
      <PageHeader title="Fees" subtitle="Test mode: no real money moves" />
      <div className="mb-8"><Buddy persona="penny" tips={tips} /></div>
      <section aria-label="Amount due" className="mb-8 flex flex-wrap items-center justify-between gap-4 rounded-xl bg-lime on-lime p-6 motion-safe:animate-rise sm:p-8">
        <p>
          <span className="block font-semibold">Total due</span>
          <span className="block text-4xl font-light tabular-nums">{rupees(total)}</span>
          {due.length > 0 && <span className="block text-sm">{due.length} {due.length === 1 ? "item" : "items"} · earliest {fmtDate(due[0].due_date)}</span>}
        </p>
        {due.length > 0 ? <span className="[&_button]:bg-night! [&_button]:text-white! [&_button]:hover:bg-night-soft!"><ActionButton action="payAll" variant="primary">Pay all dues</ActionButton></span> : <span className="font-semibold">Nothing to pay</span>}
      </section>

      <Section title="Dues and fines">
        <ListOr items={due} empty="No dues" render={(i) => (
          <Row key={i.id} title={i.title} meta={i.kind === "fine" ? "Fine" : undefined} status={dueLabel(i.due_date)} figure={rupees(i.amount)}>
            <ActionButton action="payItem" id={i.id}>Pay this only</ActionButton>
          </Row>
        )} />
      </Section>

      <Section title="Tuition instalments" action={{ href: "/more/requests", label: "Request a plan" }}>
        <ListOr items={sortBy(items.filter((i) => i.kind === "tuition"), (i) => i.due_date)} empty="No instalments" render={(i) => (
          <Row key={i.id} title={i.title} meta={`Due ${fmtDate(i.due_date)}`} status={status(i.status)} figure={rupees(i.amount)} />
        )} />
      </Section>

      <Section title="Receipts">
        <ListOr items={sortBy(payments, (p) => -time(p.paid_at))} empty="No payments yet" render={(p) => (
          <Row key={p.id} href={`/fees/receipts/${p.id}`} title={p.receipt_no} meta={fmtDate(p.paid_at)} figure={rupees(p.amount)} />
        )} />
      </Section>

      <Section title="Refunds">
        <ListOr items={refunds} empty="No refunds" render={(r) => (
          <Row key={r.id} title={`For ${paid.get(r.payment_id)?.receipt_no}`} meta={r.reason} figure={rupees(r.amount)}
            status={<Status tone={r.status === "approved" ? "green" : r.status === "rejected" ? "red" : "amber"}>{r.status === "pending" ? "Under review" : r.status === "approved" ? "Approved" : "Rejected"}</Status>} />
        )} />
        {refundable.length > 0 && (
          <Disclosure label="Request a refund">
            <ActionForm form="refund" secondary options={{ paymentId: refundable.map((p) => ({ value: p.id, label: `${p.receipt_no}, ${rupees(p.amount)}` })) }} />
          </Disclosure>
        )}
      </Section>
      <Link href="/more/help" className={button.text}>Problem with a payment?</Link>
    </>
  );
}
