import "server-only";
import { portalRequest } from "./client";
import { forwardedClientIp } from "./client-ip";

export type PortalTokens = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  token_type: "bearer";
};

export type PortalLoginResult =
  | { ok: true; tokens: PortalTokens }
  | { ok: false; message: string; status: number };

/** The existing login form supplies an ID, not a separate Supabase Auth identity. */
export async function authenticatePortal(
  institution: string, identifier: string, password: string, kind: "student" | "staff" = "student",
): Promise<PortalLoginResult> {
  const path = kind === "staff" ? "/staff/auth/login" : "/auth/login";
  let response: Response;
  try {
    response = await portalRequest(path, {
      method: "POST", headers: {"Content-Type":"application/json", ...await forwardedClientIp()},
      body: JSON.stringify({institution:institution.trim(),identifier:identifier.trim(),password}),
    });
  } catch {
    return {ok:false,status:503,message:"The portal is temporarily unavailable. Please try again."};
  }
  if (!response.ok) {
    // Server-side log only (visible in Vercel Logs): the status and the API's short error text, never credentials.
    if (response.status !== 401 && response.status !== 429) {
      const detail = await response.text().then((text) => text.replace(/\s+/g, " ").slice(0, 200)).catch(() => "");
      console.error(`[portal sign-in] backend answered ${response.status} ${response.statusText} at ${response.url}: ${detail}`);
    }
  }
  if (!response.ok) return {
    ok:false,status:response.status,
    message:response.status === 401 ? "Invalid ID or password." : response.status === 429 ?
      "Too many sign-in attempts. Please try again later." : `The portal could not complete sign-in (code ${response.status}).`,
  };
  try {
    const tokens = await response.json() as Partial<PortalTokens>;
    if (typeof tokens.access_token !== "string" || !tokens.access_token ||
        typeof tokens.refresh_token !== "string" || !tokens.refresh_token ||
        typeof tokens.expires_in !== "number" || tokens.expires_in <= 0 || tokens.token_type !== "bearer") {
      throw new Error("Invalid session response");
    }
    return {ok:true,tokens:tokens as PortalTokens};
  } catch {
    return {ok:false,status:502,message:"The portal returned an invalid sign-in response. Please try again."};
  }
}
