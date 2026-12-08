import { getContext } from "@/lib/auth";
import { simplePdf } from "@/lib/domain/pdf";
import { readStoredFile } from "@/lib/files";
import { find } from "@/lib/data/types";

// The lookup uses the student's own database handle, so another student's file is "not found".
export async function GET(_request: Request, { params }: { params: Promise<{ kind: string; id: string }> }) {
  const context = await getContext();
  if (!context) return new Response("Sign in first.", { status: 401 });
  const { kind, id } = await params;
  const { db } = context;
  const send = (bytes: Uint8Array | string, name: string, type: string) =>
    new Response(bytes as BodyInit, {
      headers: { "Content-Type": type, "Content-Disposition": `attachment; filename="${name.replace(/[^A-Za-z0-9._ -]/g, "_")}"`, "Cache-Control": "private, no-store" },
    });

  if (kind === "submission" || kind === "document") {
    const row = await find(db, kind === "submission" ? "submissions" : "documents", { id });
    if (row) return send(await readStoredFile(row.file_path), row.file_name, "application/octet-stream");
  } else if (kind === "attachment") {
    const row = await find(db, "assignments", { id });
    if (row?.attachment_name && row.attachment_body) return send(row.attachment_body, row.attachment_name, "text/plain; charset=utf-8");
  } else if (kind === "certificate") {
    const row = await find(db, "requests", { id });
    if (row?.status === "approved") {
      const { student } = context;
      return send(simplePdf(["Sample College", "SAMPLE - NOT A VALID CERTIFICATE", "", row.kind, `Name: ${student.name}`, `College ID: ${student.college_id}`, `Program: ${student.program}`]), `${row.kind}.pdf`, "application/pdf");
    }
  } else if (kind === "award") {
    const row = await find(db, "certificates", { id });
    if (row) return send(simplePdf(["Sample College", "SAMPLE - NOT A VALID CERTIFICATE", "", row.title, `Awarded to: ${context.student.name}`, `Serial: ${row.serial}`]), `${row.serial}.pdf`, "application/pdf");
  } else if (kind === "material") {
    const row = await find(db, "materials", { id });
    if (row?.body) return send(simplePdf(row.body.split("\n")), `${row.title}.pdf`, "application/pdf");
  }
  return new Response("File not found.", { status: 404 });
}
