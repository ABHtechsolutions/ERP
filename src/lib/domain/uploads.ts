export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

const kinds = {
  pdf: { mime: "application/pdf", magic: [0x25, 0x50, 0x44, 0x46, 0x2d] },
  png: { mime: "image/png", magic: [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a] },
  jpg: { mime: "image/jpeg", magic: [0xff, 0xd8, 0xff] },
} as const;
export type FileKind = keyof typeof kinds;

export type CheckedUpload = { ok: true; kind: FileKind; mime: string; name: string } | { ok: false; error: string };

/** Checks size, extension and the file's first bytes. The browser's content type is not trusted. */
export function checkUpload(name: string, bytes: Uint8Array, allowed: FileKind[]): CheckedUpload {
  const label = allowed.map((k) => k.toUpperCase()).join(", ");
  if (bytes.length === 0) return { ok: false, error: "Choose a file." };
  if (bytes.length > MAX_UPLOAD_BYTES) return { ok: false, error: `That file is ${(bytes.length / 1048576).toFixed(1)} MB. The limit is 10 MB.` };
  const extension = name.toLowerCase().split(".").pop() ?? "";
  const kind = (extension === "jpeg" ? "jpg" : extension) as FileKind;
  if (!allowed.includes(kind)) return { ok: false, error: `Only ${label} files are accepted.` };
  if (!kinds[kind].magic.every((byte, i) => bytes[i] === byte)) return { ok: false, error: `That file is not a real ${kind.toUpperCase()} file.` };
  const safe = name.replace(/^.*[\\/]/, "").replace(/[^A-Za-z0-9._ -]/g, "_").slice(-80);
  return { ok: true, kind, mime: kinds[kind].mime, name: safe };
}
