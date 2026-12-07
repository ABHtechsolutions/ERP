const login = document.querySelector("#login");
const workspace = document.querySelector("#workspace");
const roles = document.querySelector("#roles");
const dashboard = document.querySelector("#dashboard");
const message = document.querySelector("#message");
const metrics = document.querySelector("#metrics");
const nav = document.querySelector("#workflow-nav");
const panel = document.querySelector("#workflow-panel");
let access;
let refresh;

async function api(path, method = "GET", body) {
  const token = access;
  const headers = { Accept: "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/v1/staff" + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 204) return;
  const data = await response.json();
  if (token !== access) throw new Error("The active workspace changed.");
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please check your entries.");
  return data;
}

function render(data) {
  document.querySelector("#welcome").textContent = "Welcome, " + data.name;
  roles.replaceChildren(new Option("Choose your role", ""));
  roles.firstChild.disabled = true;
  for (const role of data.roles) roles.add(new Option(role.title, role.id));
  roles.value = data.active_role?.id ?? "";
  metrics.replaceChildren();
  nav.replaceChildren();
  panel.replaceChildren();
  if (data.active_role) {
    nav.append(button("Approvals", approvalPanel), button("Notifications", inboxPanel));
    if (data.active_role.code === "management") nav.append(button("Audit log", auditPanel));
    if (["admissions", "management", "finance"].includes(data.active_role.code)) {
      nav.append(button("Admissions", () => admissionsPanel(data.active_role.code)));
    }
    if (data.active_role.code === "mentor") nav.append(button("Mentees", menteesPanel));
    if (data.active_role.code === "user_admin") nav.append(button("Staff accounts", staffAccountsPanel));
    if (data.active_role.code === "finance") nav.append(button("Payment review", financePanel));
    if (data.active_role.code === "support") nav.append(button("Support", supportPanel));
  }
  dashboard.textContent = data.active_role ? data.active_role.title + " dashboard" : "";
}

async function selectRole(id) {
  const result = await api("/workspace/role", "PUT", { binding_id: id });
  access = result.access_token;
  render(result.workspace);
  const data = await api("/dashboard");
  for (const [label, value] of Object.entries(data.metrics)) {
    const term = document.createElement("dt");
    const count = document.createElement("dd");
    term.textContent = label;
    count.textContent = String(value);
    metrics.append(term, count);
  }
}

function reset() {
  access = undefined;
  refresh = undefined;
  login.reset();
  login.hidden = false;
  workspace.hidden = true;
}

login.addEventListener("submit", async (event) => {
  event.preventDefault();
  message.textContent = "";
  try {
    const tokens = await api("/auth/login", "POST", Object.fromEntries(new FormData(login)));
    access = tokens.access_token;
    refresh = tokens.refresh_token;
    const data = await api("/workspace");
    render(data);
    if (data.roles.length === 1) await selectRole(data.roles[0].id);
    login.reset();
    login.hidden = true;
    workspace.hidden = false;
  } catch (error) {
    reset();
    message.textContent = error.message;
  }
});

roles.addEventListener("change", async () => {
  const id = roles.value;
  roles.disabled = true;
  message.textContent = "";
  try {
    await selectRole(id);
  } catch (error) {
    message.textContent = error.message;
    try { render(await api("/workspace")); } catch { reset(); }
  } finally {
    roles.disabled = false;
  }
});

document.querySelector("#logout").addEventListener("click", async () => {
  message.textContent = "";
  try {
    try {
      await api("/auth/logout", "POST");
    } catch {
      const tokens = await api("/auth/refresh", "POST", { refresh_token: refresh });
      access = tokens.access_token;
      await api("/auth/logout", "POST");
    }
  } catch (error) {
    message.textContent = error.message;
  } finally {
    reset();
  }
});

function element(tag, value) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  return node;
}

function button(label, callback) {
  const control = element("button", label);
  control.type = "button";
  control.addEventListener("click", async () => {
    control.disabled = true;
    message.textContent = "";
    try { await callback(); }
    catch (error) { message.textContent = error.message; }
    finally { control.disabled = false; }
  });
  return control;
}

function field(label, name, type = "text") {
  const wrapper = element("label", label);
  const input = element(type === "textarea" ? "textarea" : "input");
  if (type !== "textarea") input.type = type;
  input.name = name;
  input.required = true;
  wrapper.append(input);
  return wrapper;
}

function form(label, fields, submit) {
  const box = element("form");
  const save = element("button", label);
  box.append(...fields, save);
  box.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    try { await submit(Object.fromEntries(new FormData(box))); }
    catch (error) { message.textContent = error.message; }
    finally { save.disabled = false; }
  });
  return box;
}

async function approvalPanel() {
  const items = await api("/approvals");
  panel.replaceChildren(element("h3", "Approvals"));
  const notice = form("Request notice approval", [
    field("Title", "title"), field("Message", "message", "textarea"),
  ], async (data) => {
    await api("/approvals", "POST", { ...data, id: crypto.randomUUID(), kind: "institution_notice" });
    await approvalPanel();
  });
  panel.append(notice);
  const record = element("select");
  record.name = "kind";
  record.add(new Option("Course publication", "course_publication"));
  record.add(new Option("Result publication", "result_publication"));
  const choice = element("label", "Approval type");
  choice.append(record);
  panel.append(form("Request record approval", [choice, field("Record ID", "target")], async (data) => {
    await api("/approvals", "POST", { ...data, id: crypto.randomUUID() });
    await approvalPanel();
  }));
  for (const item of items) {
    const card = element("article");
    card.append(element("h4", item.title ?? item.kind.replaceAll("_", " ")),
      element("p", item.status.replaceAll("_", " ")), element("p", item.body ?? item.target_id));
    if (item.reason) card.append(element("p", item.reason));
    if (item.may_decide) {
      const outcome = element("select");
      outcome.name = "outcome";
      for (const [value, label] of [["approved", "Approve"], ["rejected", "Reject"],
        ["changes_requested", "Request changes"]]) outcome.add(new Option(label, value));
      const decisionLabel = element("label", "Decision");
      decisionLabel.append(outcome);
      card.append(form("Save decision", [decisionLabel, field("Reason", "reason")], async (data) => {
        await api("/approvals/" + item.id + "/decision", "PUT", data);
        await approvalPanel();
      }));
    }
    panel.append(card);
  }
}

async function inboxPanel() {
  const notices = await api("/notifications");
  panel.replaceChildren(element("h3", "Notifications"));
  if (!notices.length) panel.append(element("p", "No notifications."));
  for (const item of notices) {
    const card = element("article");
    card.append(element("p", item.kind === "approval_requested" ? "Approval requested" : "Approval decision available"),
      button("View approvals", approvalPanel));
    if (!item.read_at) card.append(button("Mark read", async () => {
      await api("/notifications/" + item.id + "/read", "PUT");
      await inboxPanel();
    }));
    panel.append(card);
  }
}

async function auditPanel() {
  const events = await api("/audit");
  panel.replaceChildren(element("h3", "Audit log"));
  if (!events.length) panel.append(element("p", "No audit entries."));
  const list = element("ul");
  for (const entry of events) {
    list.append(element("li", [new Date(entry.occurred_at).toLocaleString(), entry.role,
      entry.module, entry.action, entry.after_state, entry.record_id].filter(Boolean).join(" · ")));
  }
  panel.append(list);
}

async function menteesPanel() {
  const students = await api("/mentees");
  panel.replaceChildren(element("h3", "Assigned mentees"));
  if (!students.length) panel.append(element("p", "No assigned mentees."));
  for (const student of students) {
    const card = element("article");
    card.append(element("h4", student.full_name),
      element("p", student.attendance_percent == null ? "No published attendance." : "Attendance: " + student.attendance_percent + "%"),
      button("Follow-ups (" + student.open_follow_ups + " open)", () => mentorCases(student)));
    panel.append(card);
  }
}

async function mentorCases(student) {
  const path = "/mentees/" + student.student_id + "/cases";
  const cases = await api(path);
  panel.replaceChildren(element("h3", student.full_name), button("Back to mentees", menteesPanel),
    form("Add follow-up", [field("Counseling note", "note", "textarea")], async (data) => {
      await api(path, "POST", { ...data, id: crypto.randomUUID() });
      await mentorCases(student);
    }));
  for (const item of cases) {
    const card = element("article");
    card.append(element("p", item.note));
    if (item.resolved_at) card.append(element("p", "Resolved"));
    else card.append(button("Resolve", async () => {
      await api("/mentor-cases/" + item.id + "/resolve", "PUT");
      await mentorCases(student);
    }));
    panel.append(card);
  }
}

async function supportPanel() {
  const tickets = await api("/support");
  panel.replaceChildren(element("h3", "Assigned support tickets"));
  if (!tickets.length) panel.append(element("p", "No assigned support tickets."));
  for (const ticket of tickets) panel.append(button(ticket.subject, () => supportTicket(ticket.id)));
}

async function supportTicket(id) {
  const path = "/support/" + id;
  const ticket = await api(path);
  panel.replaceChildren(element("h3", ticket.subject), button("Back to tickets", supportPanel),
    element("p", ticket.body));
  for (const entry of ticket.messages) panel.append(element("p", entry.detail));
  if (ticket.status === "in_progress") {
    const actions = element("select");
    actions.name = "action";
    actions.add(new Option("Reply", "reply"));
    actions.add(new Option("Resolve", "resolved"));
    const label = element("label", "Action");
    label.append(actions);
    panel.append(form("Update ticket", [label, field("Message", "detail", "textarea")], async (data) => {
      await api(path + "/actions", "POST", { ...data, id: crypto.randomUUID() });
      await supportTicket(id);
    }));
  }
}

async function financePanel() {
  const payments = await api("/fees/offline");
  panel.replaceChildren(element("h3", "Payments awaiting verification"));
  if (!payments.length) panel.append(element("p", "No payments awaiting verification."));
  for (const payment of payments) {
    const path = "/fees/offline/" + payment.id;
    const card = element("article");
    const amount = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" })
      .format(payment.amount_paise / 100);
    card.append(element("h4", payment.reference), element("p", payment.student + " · " + amount),
      button("Download proof", async () => {
        const result = await fetch("/api/v1/staff" + path + "/proof", {
          headers: { Authorization: "Bearer " + access },
        });
        if (!result.ok) throw new Error("Payment proof is unavailable.");
        const url = URL.createObjectURL(await result.blob());
        const link = element("a");
        link.href = url;
        link.download = "transfer-proof.pdf";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }));
    const decision = element("select");
    decision.name = "outcome";
    decision.add(new Option("Verify payment", "settled"));
    decision.add(new Option("Reject proof", "failed"));
    const decisionLabel = element("label", "Decision");
    decisionLabel.append(decision);
    card.append(form("Save payment decision", [decisionLabel, field("Reason", "note")], async (data) => {
      await api(path + "/decision", "PUT", { settled: data.outcome === "settled", note: data.note });
      await financePanel();
    }));
    panel.append(card);
  }
}

const admissionsSteps = {
  inquiry: "contacted", contacted: "counseled", counseled: "applied",
  applied: "documents_verified", documents_verified: "interviewed",
};

function choices(label, name, options) {
  const wrapper = element("label", label);
  const input = element("select");
  input.name = name;
  for (const [value, caption] of options) input.add(new Option(caption, value));
  wrapper.append(input);
  return wrapper;
}

function labelFor(stage) {
  return stage.charAt(0).toUpperCase() + stage.slice(1).replaceAll("_", " ");
}

async function pdfBody(file) {
  if (!file || file.size === 0 || file.size > 5 * 1024 * 1024) throw new Error("Choose a PDF up to 5 MB.");
  const encoded = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = () => reject(new Error("The PDF could not be read."));
    reader.readAsDataURL(file);
  });
  return { attachment: { filename: "upload.pdf", data: encoded } };
}

async function downloadPdf(path) {
  const token = access;
  const result = await fetch("/api/v1/staff" + path, { headers: { Authorization: "Bearer " + token } });
  if (!result.ok || token !== access) throw new Error("The PDF is unavailable.");
  const url = URL.createObjectURL(await result.blob());
  const link = element("a");
  link.href = url;
  link.download = "admission-document.pdf";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function admissionsPanel(role) {
  const items = await api("/admissions");
  panel.replaceChildren(element("h3", "Admissions"));
  if (role === "admissions") {
    const programs = await api("/admissions/programs");
    if (programs.length) {
      panel.append(form("Create lead", [
        field("Applicant name", "full_name"), field("Email", "email", "email"), field("Inquiry source", "source"),
        choices("Program", "program_id", programs.map(p => [p.id, p.name])),
      ], async (data) => {
        await api("/admissions", "POST", { ...data, id: crypto.randomUUID() });
        await admissionsPanel(role);
      }));
    }
  }
  if (!items.length) panel.append(element("p", "No applicants in this workspace."));
  for (const entry of items) {
    const card = element("article");
    card.append(element("h4", entry.full_name), element("p", labelFor(entry.stage)),
      button("Open application", () => admissionDetails(role, entry.id)));
    panel.append(card);
  }
}

function showApplicantCode(target, type, grant) {
  const link = element("a", "Open Applicant Portal");
  link.href = "/demo/applicant";
  target.append(element("p", type + ": share the application ID and one-use code with the applicant."),
    element("p", "Application ID: " + grant.admission_id),
    element("code", grant.token), element("p"), link);
}

async function admissionDetails(role, id) {
  const entry = (await api("/admissions")).find(item => item.id === id);
  if (!entry) throw new Error("Application unavailable.");
  const path = "/admissions/" + entry.id;
  panel.replaceChildren(element("h3", entry.full_name), element("p", labelFor(entry.stage)),
    element("p", entry.email ?? ""), button("Back to admissions", () => admissionsPanel(role)));
  if (role === "admissions" && admissionsSteps[entry.stage]) {
    const destination = admissionsSteps[entry.stage];
    panel.append(form("Move to " + labelFor(destination), [field("Note", "note")], async (data) => {
      await api(path + "/stage", "PUT", { ...data, stage: destination });
      await admissionDetails(role, id);
    }));
  }
  if (role === "management" && ["interviewed", "waitlisted"].includes(entry.stage)) {
    panel.append(form("Record decision", [
      choices("Decision", "stage", [["selected", "Select"], ["waitlisted", "Waitlist"], ["rejected", "Reject"]]),
      field("Reason", "note"),
    ], async (data) => {
      await api(path + "/stage", "PUT", data);
      await admissionDetails(role, id);
    }));
  }
  if (role === "management" && !["enrolled", "rejected"].includes(entry.stage)) {
    panel.append(form("Reassign counselor", [field("Counselor account ID", "counselor_id")], async (data) => {
      await api(path + "/counselor", "PUT", data);
      await admissionDetails(role, id);
    }));
  }
  if (["management", "admissions"].includes(role)) {
    for (const document of await api(path + "/documents")) {
      const row = element("article");
      const filePath = path + "/documents/" + document.id;
      row.append(element("p", labelFor(document.kind) + " · " + labelFor(document.state)),
        button("Download", () => downloadPdf(filePath)));
      if (role === "admissions" && document.state === "pending") {
        for (const state of ["verified", "rejected"]) {
          row.append(button(state === "verified" ? "Verify" : "Reject", async () => {
            await api(filePath + "/review", "PUT", { state });
            await admissionDetails(role, id);
          }));
        }
      }
      panel.append(row);
    }
  }
  if (role === "admissions" && entry.stage === "applied") {
    panel.append(form("Upload document", [
      choices("Document type", "kind", [["identity", "Identity"], ["prior_marksheet", "Prior marksheet"]]),
      field("PDF file", "pdf", "file"),
    ], async (data) => {
      await api(path + "/documents/" + crypto.randomUUID() + "?kind=" + data.kind, "PUT", await pdfBody(data.pdf));
      await admissionDetails(role, id);
    }));
  }
  if (role === "admissions" && ["selected", "offered"].includes(entry.stage)) {
    panel.append(form("Generate offer code", [field("Roll number", "roll_number"), field("Admission fee in rupees", "fee", "number")],
      async (data) => {
        const fee_paise = Math.round(Number(data.fee) * 100);
        if (fee_paise < 1) throw new Error("Enter a positive admission fee.");
        const grant = await api(path + "/offer", "PUT", { roll_number: data.roll_number, fee_paise });
        await admissionDetails(role, id);
        showApplicantCode(panel, "Offer", grant);
      }));
  }
  if (role === "finance" && entry.stage === "accepted" && entry.fees_due_paise > 0) {
    panel.append(form("Record transfer proof", [field("PDF proof", "pdf", "file")], async (data) => {
      await api(path + "/transfers/" + crypto.randomUUID(), "PUT", await pdfBody(data.pdf));
      await financePanel();
    }));
  }
  if (role === "admissions" && ["accepted", "enrolled"].includes(entry.stage) && !entry.claimed) {
    panel.append(button("Generate Student activation code", async () => {
      const grant = await api(path + "/enrollment", "PUT");
      await admissionDetails(role, id);
      showApplicantCode(panel, "Student activation", grant);
    }));
  }
}

const operationalRoles = [
  "professor", "assistant_professor", "mentor", "hod", "admissions", "finance",
  "exam_cell", "academic_coordinator", "hr", "support", "hostel_transport",
];

function operationalRoleChoices() {
  return choices("Role", "role", operationalRoles.map(role => [role, labelFor(role)]));
}

async function staffAccountsPanel() {
  const accounts = await api("/accounts");
  panel.replaceChildren(element("h3", "Staff accounts"));
  const inviteId = crypto.randomUUID();
  panel.append(form("Generate invitation", [
    field("Full name", "full_name"), field("Email", "email", "email"),
    field("Staff ID", "staff_identifier"), operationalRoleChoices(),
  ], async (data) => {
    const invitation = await api("/invitations", "PUT", { ...data, id: inviteId });
    await staffAccountsPanel();
    const link = element("a", "Open account setup");
    link.href = "/demo/applicant";
    panel.prepend(element("p", "One-use invitation code: " + invitation.token),
      element("p", "Invitation ID: " + invitation.invitation_id), link);
  }));
  for (const entry of accounts) {
    const card = element("article");
    const state = entry.active ? "Active" : entry.accepted_at ? "Awaiting activation" : "Inactive";
    card.append(element("h4", entry.full_name), element("p", state),
      element("p", entry.roles.map(labelFor).join(", ")));
    if (!entry.roles.some(role => ["management", "user_admin"].includes(role))) {
      const path = "/accounts/" + entry.user_id;
      if (entry.active || entry.accepted_at) card.append(button(entry.active ? "Deactivate" : "Activate", async () => {
        await api(path + "/status", "PUT", { enabled: !entry.active });
        await staffAccountsPanel();
      }));
      card.append(form("Save role change", [
        operationalRoleChoices(), choices("Change", "action", [["grant", "Grant"], ["revoke", "Revoke"]]),
      ], async (data) => {
        await api(path + "/roles", "PUT", { role: data.role, enabled: data.action === "grant" });
        await staffAccountsPanel();
      }));
    }
    panel.append(card);
  }
}
