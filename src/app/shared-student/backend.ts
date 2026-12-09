import "server-only";

export const sessionPath = "/shared-student";
export const sessionCookie = "erp_student_access";
export const enabled = () => Boolean(process.env.PORTAL_BACKEND_URL);

export { portalRequest as backendRequest } from "@/lib/portal/client";

export const recordId = (id?: string) => Boolean(id && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id));
