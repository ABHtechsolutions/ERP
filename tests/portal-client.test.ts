import { afterEach, describe, expect, it, vi } from "vitest";
import { portalBackendUrl, portalJson, portalRequest } from "../src/lib/portal/client";

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });
describe("shared FastAPI connection", () => {
  it("keeps the deployed service prefix and disables caching and redirects", async () => {
    vi.stubEnv("PORTAL_BACKEND_URL", "https://portal.example.test/backend");
    const transport = vi.fn().mockResolvedValue(new Response('{}'));
    vi.stubGlobal("fetch", transport);
    await portalRequest("/me/profile");
    expect(String(transport.mock.calls[0][0])).toBe("https://portal.example.test/backend/api/v1/me/profile");
    expect(transport.mock.calls[0][1]).toMatchObject({cache:"no-store",redirect:"error"});
  });
  it("rejects insecure hosted URLs and URLs containing credentials", () => {
    for (const url of ["http://portal.example.test", "https://user:secret@portal.example.test", "https://portal.example.test/?key=secret"]) {
      vi.stubEnv("PORTAL_BACKEND_URL", url);
      expect(() => portalBackendUrl("/me/profile")).toThrow();
    }
    vi.stubEnv("PORTAL_BACKEND_URL", "http://127.0.0.1:8015");
    expect(portalBackendUrl("/me/profile").pathname).toBe("/api/v1/me/profile");
    for (const path of ["//outside.example", "/../outside", "/%2e%2e/outside", "/me\\outside"]) {
      expect(() => portalBackendUrl(path)).toThrow();
    }
  });
  it("returns the required invalid-login message without exposing the provider response or sample data", async () => {
    vi.stubEnv("PORTAL_BACKEND_URL", "https://portal.example.test");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('private upstream details', {status:401})));
    await expect(portalJson("/me/profile", "synthetic-token")).rejects.toMatchObject({status:401,message:"Invalid ID or password."});
  });
});

it("normalizes transport errors without leaking connection details or propagating immutable DOMException objects",async()=>{vi.stubEnv("PORTAL_BACKEND_URL","http://127.0.0.1:8028");vi.stubGlobal("fetch",vi.fn().mockRejectedValue(new DOMException("private database host","TimeoutError")));await expect(portalRequest("/me/profile")).rejects.toMatchObject({status:503,message:"The portal is temporarily unavailable. Please try again."});});
