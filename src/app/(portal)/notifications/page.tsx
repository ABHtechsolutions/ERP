import type { Metadata } from "next";
import { ActionButton } from "@/components/client";
import { ListOr, PageHeader, Row } from "@/components/ui";
import { load, sortBy, time } from "@/features/data";
import { fmtDateTime } from "@/lib/domain/dates";

export const metadata: Metadata = { title: "Notifications" };

export default async function Notifications() {
  const notifications = sortBy(await load("notifications"), (n) => (n.read_at ? 0 : -1e15) - time(n.created_at)) // unread first, then newest;
  return (
    <>
      <PageHeader title="Notifications" back={{ href: "/", label: "Home" }} />
      {notifications.some((n) => !n.read_at) && <div className="mb-4"><ActionButton action="readNotifications">Mark all as read</ActionButton></div>}
      <ListOr items={notifications} empty="No notifications" render={(n) => (
        <Row key={n.id} href={n.link} title={<span className={n.read_at ? "" : "font-semibold"}>{n.title}</span>}
          meta={`${n.body} ${fmtDateTime(n.created_at)}`} status={n.read_at ? undefined : <span className="inline-flex items-center gap-2 text-sm font-semibold text-blue"><span aria-hidden className="size-2.5 rounded-full bg-blue text-on-blue" />Unread</span>} />
      )} />
    </>
  );
}
