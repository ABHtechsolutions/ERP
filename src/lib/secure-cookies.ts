/** Login cookies are marked secure on https, and on any production deployment unless it is explicitly running on localhost. */
export function secureCookies(): boolean {
  const url = process.env.APP_URL ?? "";
  if (url.startsWith("https://")) return true;
  const local = /^http:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/.test(url);
  return process.env.NODE_ENV === "production" && !local;
}
