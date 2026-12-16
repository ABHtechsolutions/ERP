import {expect,it} from "vitest";
import {legacyStudentDestination,studentOidcRoute} from "../src/lib/portal/legacy-route";
it("opens original Student screens for old testing bookmarks",()=>{
 expect(legacyStudentDestination("dashboard")).toBe("/");
 expect(legacyStudentDestination("attendance")).toBe("/academics/attendance");
 expect(legacyStudentDestination("unknown")).toBe("/");
 expect(legacyStudentDestination("assignments","../../login")).toBe("/assignments");
 expect(legacyStudentDestination("assignments","12345678-1234-1234-1234-123456789012")).toBe("/assignments/12345678-1234-1234-1234-123456789012");
});
it("permits only the two Student SSO handoff routes through the API guard",()=>{
 expect(studentOidcRoute("/api/v1/auth/oidc/start")).toBe(true);
 expect(studentOidcRoute("/api/v1/auth/oidc/callback")).toBe(true);
 expect(studentOidcRoute("/api/v1/auth/oidc/finish")).toBe(false);
 expect(studentOidcRoute("/api/v1/staff/auth/login")).toBe(false);
});
