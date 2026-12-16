const login = document.querySelector("#login");
const signInScreen = document.querySelector("#sign-in-screen");
const loginFeedback = document.querySelector("#sign-in-feedback");
const workspaceFeedback = document.querySelector("#workspace-feedback");
const overview = document.querySelector("#overview");
const cards = document.querySelector("#tool-cards");
const toolsSection = document.querySelector("#workspace-tools");
const password = document.querySelector("#staff-password");
const passwordToggle = document.querySelector("#show-password");
const workspace = document.querySelector("#workspace");
const roles = document.querySelector("#roles");
const dashboard = document.querySelector("#dashboard");
const message = document.querySelector("#message");
const metrics = document.querySelector("#metrics");
const nav = document.querySelector("#workflow-nav");
const panel = document.querySelector("#workflow-panel");
let access;
let refresh;
let mentorRiskTimer;
let workspaceBusy = false;
let workspaceActionStates;
const factorRow = document.querySelector("#staff-factor-row");

async function api(path, method = "GET", body) {
  const token = access;
  const headers = { Accept: "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  if (body) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch("/api/v1/staff" + path, {
      method, headers, body: body ? JSON.stringify(body) : undefined,
      redirect: "error", signal: AbortSignal.timeout(30000),
    });
  } catch {
    const error = new Error("The Staff portal is temporarily unavailable. Please try again.");
    error.status = 503;
    throw error;
  }
  if (token !== access) throw new Error("The active workspace changed.");
  if (response.status === 401) {
    const expiredSession = Boolean(token) && !path.startsWith("/auth/");
    if (expiredSession) reset();
    const error = new Error(expiredSession ? "Your Staff session has ended. Sign in again." : "Invalid ID or password.");
    error.status = 401;
    throw error;
  }
  let data = null;
  if (response.status !== 204) {
    try { data = await response.json(); }
    catch {
      const error = new Error("The Staff portal returned an unavailable response. Please try again.");
      error.status = 503;
      throw error;
    }
  }
  if (response.status === 204) return;
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Please check your entries.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function setScreen(signedIn) {
  signInScreen.hidden = signedIn;
  workspace.hidden = !signedIn;
  (signedIn ? workspaceFeedback : loginFeedback).append(message);
}

function showOverview() {
  overview.hidden = false;
  panel.hidden = true;
  panel.replaceChildren();
  for (const item of nav.children) {
    if (item.dataset.tool === "Overview") item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
}

function addTool(label, description, handler) {
  const open = async () => {
    overview.hidden = true;
    panel.hidden = false;
    panel.replaceChildren(element("p", "Loading…"));
    for (const item of nav.children) {
      if (item.dataset.tool === label) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    }
    try {
      await handler();
      const heading = panel.querySelector("h3");
      if (heading) {
        heading.tabIndex = -1;
        heading.focus({ preventScroll: true });
      }
    } catch (error) {
      panel.replaceChildren(element("h3", label));
      throw error;
    }
  };
  const menuItem = button(label, open);
  menuItem.dataset.tool = label;
  nav.append(menuItem);
  const card = button("", open);
  card.className = "tool-card";
  const text = element("span");
  text.append(element("strong", label), element("small", description));
  const arrow = element("span", "→");
  arrow.setAttribute("aria-hidden", "true");
  card.append(text, arrow);
  cards.append(card);
  return card;
}

async function showMentorRisk(label) {
  try {
    const alerts = await api("/mentor-risk-alerts");
    label.textContent = alerts.length ? "Risk alerts (" + alerts.length + ")" : "Risk alerts";
  } catch {
    label.textContent = "Risk alerts";
  }
}

function render(data) {
  clearInterval(mentorRiskTimer);
  document.querySelector("#welcome").textContent = data.name;
  document.querySelector("#initials").textContent = data.name.trim().split(/\s+/)
    .slice(0, 2).map(word => Array.from(word)[0]).join("").toUpperCase();
  const singleRole = data.roles.length === 1;
  const roleLabel = document.querySelector('label[for="roles"]');
  roleLabel.textContent = singleRole ? "Assigned role" : "Active role";
  roles.replaceChildren();
  if (!singleRole) {
    const placeholder = new Option("Choose your role", "");
    placeholder.disabled = true;
    roles.add(placeholder);
  }
  for (const role of data.roles) roles.add(new Option(role.title, role.id));
  roles.value = data.active_role?.id ?? (singleRole ? data.roles[0].id : "");
  roles.disabled = singleRole;
  if (workspaceBusy) { workspaceActionStates.set(roles, singleRole); lockActionControl(roles); }
  metrics.replaceChildren();
  nav.replaceChildren();
  cards.replaceChildren();
  toolsSection.hidden = !data.active_role;
  const home = button("Overview", showOverview);
  home.dataset.tool = "Overview";
  nav.append(home);
  const role = data.active_role?.code;
  if (role) {
    if (document.body.dataset.walkthrough !== "true") {
      addTool("Authenticator", "Set up or replace your authentication device", staffMfaPanel);
    }
    addTool("Change password", "Update your Staff sign-in password", staffPasswordPanel);
    addTool("Staff tasks", "View assigned work", () => staffTasksPanel(role));
    addTool("Approvals", "Submit and review requests", approvalPanel);
    addTool("Notifications", "Read updates and decisions", inboxPanel);
    if (["mentor", "professor", "assistant_professor"].includes(role)) {
      addTool("Student chat", "Message assigned students", staffChatPanel);
    }
    if (["management", "mentor", "professor", "assistant_professor"].includes(role)) {
      addTool("Targeted notices", "Send portal notices and see delivery and reads", () => targetedNoticePanel(role));
    }
    if (role === "hod") {
      addTool("Department students", "View students enrolled in your department’s courses", hodDepartmentStudents);
      addTool("Department leave review", "Review delegated leave requests", () => leavePanel(true, "hod"));
    }
    addTool("My leave", "Request leave and see decisions", () => leavePanel(false));
    if (role === "hr") addTool("Leave review", "Review staff leave requests", () => leavePanel(true));
    if (["hr", "management"].includes(role)) {
      addTool("Payroll inputs", "Record or review payroll inputs", () => payrollPanel(role));
    }
    if (["hostel_transport", "management"].includes(role)) {
      addTool("Hostel and transport", "Rooms, routes, and allocations", () => logisticsPanel(role));
    }
    if (role === "management") {
      addTool("Management analytics", "Campus metrics, breakdowns, and CSV reports", managementAnalyticsPanel);
      addTool("Academic structure", "Assign programs to departments", () => academicStructurePanel(role));
      addTool("Student batches", "Open program and semester rosters and student course history", () => staffReport("student-batches"));
      addTool("Faculty allocations", "Review teaching assignments by offering", () => staffReport("faculty-allocations"));
      addTool("Teaching feedback", "Review aggregate course ratings", teachingFeedbackPanel);
      addTool("HOD leave delegation", "Choose departments authorized to review leave", hodLeaveDelegationPanel);
      addTool("Grading bands", "Set the grading scale for new marks decisions", gradingBandsPanel);
      addTool("Staff action permissions", "Request or review institution restrictions", staffActionPolicyPanel);
      addTool("Support routing", "Assign ticket categories to active Support staff", supportRoutingPanel);
      addTool("Operations queues", "See open work across campus teams", managementWork);
      addTool("Guardian authorizations", "Register or revoke approved contact", guardianAuthorizations);
      addTool("Mentor risk policy", "Set overdue work, quiz, and marks thresholds", mentorRiskPolicy);
      addTool("Audit log", "Review recorded staff activity", auditPanel);
    }
    if (["management", "professor", "assistant_professor", "hod", "academic_coordinator"].includes(role)) {
      addTool("Course performance", "Published attendance, assignment submissions, and quiz scores", () => staffReport("course-performance"));
    }
    if (role === "academic_coordinator") {
      addTool("Timetable and faculty", "Allocate faculty and schedule classes", coordinatorPanel);
      addTool("Batch sections", "Manage program and semester sections", () => academicStructurePanel(role));
      addTool("Admission course plans", "Choose courses for new Student enrollment", admissionCoursePlans);
    }
    if (["management","user_admin"].includes(role)) addTool("Alumni community", "Review alumni profiles and posts",alumniCommunityPanel);
    if (["management","user_admin"].includes(role)) addTool("Events and clubs", "Publish activities and review participation", campusActivitiesPanel);
    if (["management", "academic_coordinator"].includes(role)) addTool("Academic calendar", "Author dates and review publication", () => academicCalendarPanel(role));
    if (["admissions", "management", "finance"].includes(role)) {
      addTool("Admissions", "Applications, offers, and enrollment", () => admissionsPanel(role));
    }
    if (role === "mentor") {
      addTool("Mentor appointments","Publish availability and view assigned bookings",mentorAppointmentsPanel);
      addTool("Mentee progress", "Review assigned mentees by semester and export CSV", () => staffReport("mentee-progress"));
      addTool("Mentees", "View assigned students and follow-ups", menteesPanel);
      const riskCard = addTool("Risk alerts", "Review attendance and overdue work", mentorRiskPanel);
      const riskLabel = riskCard.querySelector("strong");
      void showMentorRisk(riskLabel);
      mentorRiskTimer = setInterval(() => {
        if (riskCard.isConnected && access) void showMentorRisk(riskLabel);
        else clearInterval(mentorRiskTimer);
      }, 60000);
    }
    if (["management", "user_admin"].includes(role)) {
      addTool("Privileged roles", "Request or review privileged access changes", () => privilegedRolesPanel(role));
    }
    if (role === "user_admin") addTool("Staff accounts", "Invite staff and manage accounts", staffAccountsPanel);
    if (["professor", "assistant_professor"].includes(role)) {
      addTool("Faculty dashboard", "Assigned courses, upcoming classes, and teaching work", () => facultyDashboard(role));
      addTool("Bulk attendance", "Mark and publish a class roster", attendanceDraftsPanel);
      addTool("Assessment authoring", "Create and publish assignments and quizzes", staffAssessments);
      addTool("Assignment reviews", "Download submissions and provide grades or feedback", facultyReviewsPanel);
    }
    if (["professor","assistant_professor","hod","academic_coordinator"].includes(role)) {
      addTool("Curriculum", "Author and review course content", () => curriculumPanel(role));
    }
    if (["hod","academic_coordinator"].includes(role)) {
      addTool("Student registration","Publish windows and review semester or course requests",studentRegistrationPanel);
      addTool("Attendance corrections", "Review and correct published marks", attendanceCorrectionsPanel);
    }
    if (["professor","assistant_professor","hod"].includes(role)) {
      addTool("Course discussions", "Respond to and resolve student questions", discussionPanel);
    }
    if (role === "exam_cell") addTool("Exams and hall tickets", "Schedules, eligibility, and tickets", examCellPanel);
    if (["professor", "assistant_professor", "hod", "exam_cell"].includes(role)) {
      addTool("Marks and results", "Enter, review, and prepare marks for publication", () => marksPanel(role));
    }
    if(role==="finance")addTool("Student scholarships","Publish schemes and review applications",scholarshipApplicationsPanel);
    if (["finance", "management"].includes(role)) {
      addTool("Finance", "Invoices, adjustments, and reconciliation", () => financeLedgerPanel(role));
      addTool("Fee reminder emails", "Configure consent-based reminders and review delivery", () => feeEmailPanel(role));
    }
    if (role === "finance") addTool("Payment review", "Verify submitted transfer proofs", financePanel);
    if (role === "support") addTool("Support", "Work on assigned tickets", supportPanel);
  }
  dashboard.textContent = data.active_role?.title ?? "Choose your workspace";
  document.querySelector("#workspace-description").textContent = role
    ? "Open a tool to manage work for this role."
    : "Select an active role to see its dashboard and tools.";
  showOverview();
}

function setPasswordVisibility(visible) {
  password.type = visible ? "text" : "password";
  passwordToggle.textContent = visible ? "Hide" : "Show";
  passwordToggle.setAttribute("aria-pressed", String(visible));
}

passwordToggle.addEventListener("click", () => setPasswordVisibility(password.type === "password"));
new MutationObserver(() => { message.hidden = !message.textContent; })
  .observe(message, { childList: true, characterData: true, subtree: true });

async function selectRole(id) {
  const result = await api("/workspace/role", "PUT", { binding_id: id });
  access = result.access_token;
  render(result.workspace);
  let data;
  try {
    data = await api("/dashboard");
  } catch (error) {
    if (error.status !== 412) throw error;
    message.textContent = error.message;
    const selectedAccess = access;
    setTimeout(() => { if (access === selectedAccess) nav.querySelector('[data-tool="Authenticator"]')?.click(); }, 0);
    return;
  }
  for (const [label, value] of Object.entries(data.metrics)) {
    const term = document.createElement("dt");
    const count = document.createElement("dd");
    term.textContent = label;
    count.textContent = String(value);
    const metric = element("div");
    metric.append(term, count);
    metrics.append(metric);
  }
}

function reset() {
  access = undefined;
  refresh = undefined;
  panel.replaceChildren();
  showStaffRecoveryLink();
  login.reset();
  factorRow.hidden = true;
  login.elements.factor.disabled = true;
  setPasswordVisibility(false);
  setScreen(false);
}

async function completeStaffLogin(tokens) {
  access = tokens.access_token;
  refresh = tokens.refresh_token;
  const data = await api("/workspace");
  render(data);
  if (data.roles.length === 1) await selectRole(data.roles[0].id);
  login.reset();
  factorRow.hidden = true;
  login.elements.factor.disabled = true;
  setPasswordVisibility(false);
  setScreen(true);
  if (data.roles.length === 1) {
    dashboard.tabIndex = -1;
    dashboard.focus();
  } else roles.focus();
}

async function setupStaffSso() {
  const {institution} = await api("/auth/oidc");
  if (!institution) return;
  const link = element("a", "Sign in with " + institution + " SSO");
  link.href = "/api/v1/staff/auth/oidc/start";
  login.after(link);
  const query = new URLSearchParams(window.location.search);
  if (query.get("sso") !== "1") return;
  window.history.replaceState(null, "", window.location.pathname);
  const finish = async factor => completeStaffLogin(await api("/auth/oidc/finish", "POST", {factor}));
  try {
    await finish(null);
  } catch (error) {
    message.textContent = error.message;
    if (error.status !== 428) return;
    const challenge = form("Verify Staff SSO", [field("Authenticator or recovery code", "factor")], async data => {
      try {
        await finish(data.factor);
      } finally {
        challenge.remove();
      }
    });
    link.before(challenge);
    challenge.querySelector("input").focus();
  }
}

login.addEventListener("submit", async (event) => {
  event.preventDefault();
  message.textContent = "";
  const submit = login.querySelector("[type=submit]");
  submit.disabled = true;
  message.textContent = "";
  try {
    const tokens = await api("/auth/login", "POST", Object.fromEntries(new FormData(login)));
    await completeStaffLogin(tokens);
  } catch (error) {
    if (error.status === 428) {
      factorRow.hidden = false;
      login.elements.factor.disabled = false;
      login.elements.factor.focus();
      message.textContent = error.message;
      return;
    }
    reset();
    message.textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

roles.addEventListener("change", async () => {
  const id = roles.value;
  roles.disabled = true;
  message.textContent = "";
  try {
    await runWorkspaceAction(() => selectRole(id));
  } catch (error) {
    message.textContent = error.message;
    if (error.status === 401) return;
    try { render(await api("/workspace")); } catch { reset(); }
  } finally {
    roles.disabled = roles.options.length === 1;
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

function lockActionControl(control) {
  if (workspaceBusy && workspaceActionStates && control.id !== "logout") {
    if (!workspaceActionStates.has(control)) workspaceActionStates.set(control, control.disabled);
    control.disabled = true;
  }
  return control;
}

async function runWorkspaceAction(action) {
  if (workspaceBusy) return;
  workspaceBusy = true;
  workspaceActionStates = new Map();
  workspace.querySelectorAll("button:not(#logout), input, select, textarea").forEach(lockActionControl);
  workspace.setAttribute("aria-busy", "true");
  try { return await action(); }
  finally {
    const states = workspaceActionStates;
    workspaceActionStates = undefined;
    workspaceBusy = false;
    for (const [control, disabled] of states) if (control.isConnected) control.disabled = disabled;
    workspace.removeAttribute("aria-busy");
  }
}

function button(label, callback) {
  const control = element("button", label);
  control.type = "button";
  control.addEventListener("click", async () => {
    control.disabled = true;
    message.textContent = "";
    try { await runWorkspaceAction(callback); }
    catch (error) { message.textContent = error.message; }
    finally { control.disabled = false; }
  });
  return lockActionControl(control);
}

function field(label, name, type = "text") {
  const wrapper = element("label", label);
  const input = element(type === "textarea" ? "textarea" : "input");
  if (type !== "textarea") input.type = type;
  if (type === "number" && ["amount", "fee"].includes(name)) input.step = "0.01";
  input.name = name;
  input.required = true;
  wrapper.append(input);
  lockActionControl(input);
  return wrapper;
}

function form(label, fields, submit) {
  const box = element("form");
  const save = lockActionControl(element("button", label));
  box.append(...fields, save);
  box.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(box));
    save.disabled = true;
    try { await runWorkspaceAction(() => submit(values)); }
    catch (error) { message.textContent = error.message; }
    finally { save.disabled = false; }
  });
  return box;
}

async function approvalPanel() {
  const items = await api("/approvals");
  panel.replaceChildren(element("h3", "Approvals"));
  const notice = form("Request notice approval", [
    field("Title", "title"), field("Message", "message", "textarea"), noticeAttachmentField(),
  ], async ({title, message, pdf}) => {
    const attachment = pdf?.size ? (await pdfBody(pdf)).attachment : null;
    await api("/approvals", "POST", {title, message, attachment, id: crypto.randomUUID(), kind: "institution_notice"});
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
    if (item.has_attachment) card.append(button("Download notice PDF",
      () => downloadStaffFile("/notices/" + item.id + "/attachment", "notice-attachment.pdf")));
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
    const routes = {
      approval_requested: ["Approval requested", "View approvals", approvalPanel],
      approval_decided: ["Approval decision available", "View approvals", approvalPanel],
      hr_leave_decided: ["Leave decision available", "View my leave", () => leavePanel(false)],
      mentor_risk: ["Mentee risk detected", "View risk alerts", mentorRiskPanel],
      payroll_input_reviewed: ["Payroll input reviewed", "View payroll inputs", () => payrollPanel("hr")],
    };
    const [title, actionLabel, open] = routes[item.kind];
    card.append(element("p", title), button(actionLabel, open));
    if (!item.read_at) card.append(button("Mark read", async () => {
      await api("/notifications/" + item.id + "/read", "PUT");
      await inboxPanel();
    }));
    panel.append(card);
  }
}

async function legacyDecisionPanel(offset = 0) {
  const entries = await api("/audit/legacy-decisions?offset=" + offset);
  panel.replaceChildren(element("h3", "Legacy service decisions"), button("Back to audit log", auditPanel));
  if (!entries.length) panel.append(element("p", "No decisions recorded on this page."));
  for (const entry of entries) panel.append(element("p", [new Date(entry.occurred_at).toLocaleString(),
    labelFor(entry.service), entry.actor_id, entry.before_status + " → " + entry.after_status, entry.record_id].join(" · ")));
  if (offset) panel.append(button("Previous page", () => legacyDecisionPanel(Math.max(0, offset - 100))));
  if (entries.length === 100) panel.append(button("Next page", () => legacyDecisionPanel(offset + 100)));
}

async function auditPanel(query = "", offset = 0) {
  const params = new URLSearchParams({offset});
  if (query) params.set("q", query);
  const events = await api("/audit?" + params);
  const form = element("form");
  const label = element("label", "Search role, module, action, or ID");
  const search = element("input");
  search.type = "search";
  search.maxLength = 100;
  search.value = query;
  label.append(search);
  const searchButton = element("button", "Search");
  searchButton.type = "submit";
  form.append(label, searchButton);
  form.addEventListener("submit", async event => {
    event.preventDefault();
    try { await auditPanel(search.value.trim()); }
    catch (error) { message.textContent = error.message; }
  });
  panel.replaceChildren(element("h3", "Audit log"), form,
    button("Export this page CSV", () => downloadStaffFile("/audit-summary.csv?" + params, "audit-activity.csv")));
  panel.append(button("Staff sign-in failures", async () => {
    const days = await api("/audit/sign-in-failures");
    panel.replaceChildren(element("h3", "Staff sign-in failures"),
      button("Back to audit log", auditPanel));
    if (!days.length) panel.append(element("p", "No failed Staff sign-ins recorded in the past 30 days."));
    for (const day of days) panel.append(element("p", day.failure_day + " UTC · " + day.attempts));
  }));
  panel.append(button("Legacy service decisions", () => legacyDecisionPanel(0)));
  panel.append(button("Legacy proof downloads", async () => {
    const downloads = await api("/audit/legacy-downloads");
    panel.replaceChildren(element("h3", "Legacy proof downloads"), button("Back to audit log", auditPanel));
    if (!downloads.length) panel.append(element("p", "No legacy proof downloads recorded."));
    for (const entry of downloads) panel.append(element("p", [
      new Date(entry.occurred_at).toLocaleString(), labelFor(entry.artifact), entry.actor_id, entry.record_id,
    ].join(" · ")));
  }));
  if (!events.length) panel.append(element("p", "No audit entries."));
  const list = element("ul");
  for (const entry of events) {
    list.append(element("li", [new Date(entry.occurred_at).toLocaleString(), entry.role,
      entry.module, entry.action, entry.actor_id, entry.after_state, entry.record_id].filter(Boolean).join(" · ")));
  }
  panel.append(list);
  if (offset > 0) panel.append(button("Previous page", () => auditPanel(query, offset - 100)));
  if (events.length === 100) panel.append(button("Next page", () => auditPanel(query, offset + 100)));
}

async function mentorRiskPanel() {
  const alerts = await api("/mentor-risk-alerts");
  panel.replaceChildren(element("h3", "Mentee risk alerts"),
    button("Fee, quiz and marks alerts", () => staffReport("mentor-alerts")));
  if (!alerts.length) panel.append(element("p", "No current risk alerts."));
  for (const student of alerts) {
    const card = element("article");
    const signals = [];
    if (student.attendance_risk) signals.push("Attendance below the institutional minimum");
    if (student.assignment_risk) signals.push("Overdue work meets the configured threshold");
    card.append(element("h4", student.full_name), element("p", signals.join(" · ")),
      button("Student 360", () => mentorProfile(student)));
    panel.append(card);
  }
}

async function menteesPanel() {
  const students = await api("/mentees");
  panel.replaceChildren(element("h3", "Assigned mentees"));
  if (!students.length) panel.append(element("p", "No assigned mentees."));
  for (const student of students) {
    const card = element("article");
    card.append(element("h4", student.full_name),
      element("p", student.attendance_percent == null ? "No published attendance." : "Attendance: " + student.attendance_percent + "%"),
      button("Student 360", () => mentorProfile(student)),
      button("Follow-ups (" + student.open_follow_ups + " open)", () => mentorCases(student)));
    panel.append(card);
  }
}

async function mentorCases(student) {
  const path = "/mentees/" + student.student_id + "/cases";
  const cases = await api(path);
  panel.replaceChildren(element("h3", student.full_name), button("Back to mentees", menteesPanel),
    form("Add follow-up", [
      field("Counseling note", "note", "textarea"), fillField("Follow-up date and time", "follow_up_at", "", "datetime-local", false),
    ], async (data) => {
      await api(path, "POST", {note:data.note,id:crypto.randomUUID(),
        follow_up_at:data.follow_up_at ? new Date(data.follow_up_at).toISOString() : null});
      await mentorCases(student);
    }));
  for (const item of cases) {
    const card = element("article");
    card.append(element("p", item.note));
    if (item.follow_up_at) card.append(element("p", "Scheduled: " + new Date(item.follow_up_at).toLocaleString()));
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
    element("p", labelFor(ticket.status)), element("p", ticket.body));
  for (const entry of ticket.messages) {
    panel.append(element("p", labelFor(entry.action) + " · " + entry.detail));
  }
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
  if (ticket.assignees.length) {
    const actionId = crypto.randomUUID();
    panel.append(form("Escalate to another responder", [
      choices("Responder", "assignee_id", ticket.assignees.map(person => [person.user_id, person.identifier])),
      field("Reason for escalation", "detail", "textarea"),
    ], async data => {
      await api(path + "/actions", "POST", {...data, id: actionId, action: "assigned"});
      await supportPanel();
      message.textContent = "Ticket reassigned.";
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

function choices(label, name, options, selected = null) {
  const wrapper = element("label", label);
  const input = element("select");
  input.name = name;
  for (const [value, caption] of options) input.add(new Option(caption, value));
  if (selected !== null) input.value = selected;
  wrapper.append(input);
  lockActionControl(input);
  return wrapper;
}

function labelFor(stage) {
  return stage.charAt(0).toUpperCase() + stage.slice(1).replaceAll("_", " ");
}

function noticeAttachmentField() {
  const wrapper = field("PDF attachment (optional, up to 5 MB)", "pdf", "file");
  const input = wrapper.querySelector("input");
  input.required = false;
  input.accept = "application/pdf,.pdf";
  return wrapper;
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

async function downloadStaffFile(path, filename) {
  const token = access;
  const result = await fetch("/api/v1/staff" + path, { headers: { Authorization: "Bearer " + token } });
  if (!result.ok) throw new Error("The download is unavailable.");
  const contents = await result.blob();
  if (token !== access) throw new Error("The active workspace changed.");
  const url = URL.createObjectURL(contents);
  const link = element("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function admissionsPanel(role) {
  const items = await api("/admissions");
  panel.replaceChildren(element("h3", "Admissions"));
  if (role === "management") {
    const [programs, counselors] = await Promise.all([api("/admissions/programs"), api("/admissions/counselors")]);
    if (programs.length) panel.append(form("Save public inquiry routing", [
      choices("Program", "program", programs.map(program => [program.id, program.name])),
      choices("Public intake", "action", [["enable", "Enable"], ["disable", "Disable"]]),
      choices("Counselor", "counselor", [["", "Select counselor"], ...counselors.map(row => [row.id, row.name])]),
    ], async ({program, action, counselor}) => {
      await api("/admissions/public-routes/" + program, "PUT", {
        enabled: action === "enable", counselor_id: counselor || null,
      });
      message.textContent = "Public inquiry routing saved.";
    }));
  }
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

async function applicantCommunications(role, id) {
  const path = "/admissions/" + id + "/communications";
  const items = await api(path);
  panel.replaceChildren(element("h3", "Applicant communication history"),
    button("Back to application", () => admissionDetails(role, id)));
  if (role === "admissions") {
    const contactId = crypto.randomUUID();
    panel.append(form("Log contact", [
      choices("Channel", "method", [["phone", "Phone"], ["email", "Email"], ["meeting", "Meeting"]]),
      field("Contact summary", "details", "textarea"),
    ], async data => {
      await api(path, "POST", {...data, id: contactId});
      await applicantCommunications(role, id);
    }));
  }
  if (!items.length) panel.append(element("p", "No communication history yet."));
  for (const item of items) {
    const card = element("article");
    card.append(element("h4", labelFor(item.kind) + " · " + labelFor(item.channel)),
      element("p", labelFor(item.status) + " · " + new Date(item.created_at).toLocaleString()));
    if (item.note) card.append(element("p", item.note));
    panel.append(card);
  }
}

async function admissionDetails(role, id) {
  const entry = (await api("/admissions")).find(item => item.id === id);
  if (!entry) throw new Error("Application unavailable.");
  const path = "/admissions/" + entry.id;
  panel.replaceChildren(element("h3", entry.full_name), element("p", labelFor(entry.stage)),
    element("p", entry.email ?? ""), button("Back to admissions", () => admissionsPanel(role)));
  if (["management", "admissions"].includes(role)) {
    const interview = await api(path + "/interview");
    if (interview) panel.append(element("p", "Interview " + new Date(interview.starts_at).toLocaleString() +
      " – " + new Date(interview.ends_at).toLocaleString() + " · " + interview.location),
      button("Download calendar event", () => downloadStaffFile(path + "/interview.ics", "admissions-interview.ics")));
    if (interview) {
      const sync = await api(path + "/calendar-status");
      panel.append(element("p", sync.synced_sequence === sync.sequence
        ? "Calendar provider synchronized" : sync.attempts >= 5 ? "Calendar sync needs operator review"
          : sync.synced_sequence === null ? "Calendar provider sync has not run" : "Calendar sync pending"));
    }
    if (role === "admissions" && entry.stage === "documents_verified") {
      panel.append(form(interview ? "Reschedule interview" : "Schedule interview", [
        field("Start", "starts_at", "datetime-local"), field("End", "ends_at", "datetime-local"),
        fillField("Location or meeting details", "location", interview?.location),
      ], async ({starts_at, ends_at, location}) => {
        await api(path + "/interview", "PUT", {
          starts_at: new Date(starts_at).toISOString(), ends_at: new Date(ends_at).toISOString(), location,
        });
        await admissionDetails(role, id);
      }));
    }
    if (entry.stage === "offered") panel.append(button("Download offer PDF",
      () => downloadStaffFile(path + "/offer.pdf", "admission-offer.pdf")));
  }
  if (role === "admissions") {
    panel.append(button("Generate applicant status code", async () => {
      const grant = await api(path + "/status-code", "PUT");
      await admissionDetails(role, id);
      panel.prepend(element("p", "Share this 30-day status code and application ID securely."),
        element("p", "Application ID: " + grant.admission_id), element("code", grant.token));
    }));
  }
  if (["management", "admissions"].includes(role)) {
    panel.append(button("Communication history", () => applicantCommunications(role, id)));
  }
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
    const counselors = await api("/admissions/counselors");
    panel.append(form("Reassign counselor", [
      choices("Counselor", "counselor_id", counselors.map(row => [row.id, row.name]), entry.counselor_id),
    ], async (data) => {
      await api(path + "/counselor", "PUT", data);
      await admissionDetails(role, id);
    }));
  }
  if (["management", "admissions"].includes(role)) {
    for (const document of await api(path + "/documents")) {
      const row = element("article");
      const filePath = path + "/documents/" + document.id;
      row.append(element("p", labelFor(document.kind) + " · " + labelFor(document.state)),
        button("Download", () => downloadStaffFile(filePath, "admission-document.pdf")));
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
    const readiness = await api(path + "/readiness");
    if (!readiness.can_enroll) {
      panel.append(element("p", !readiness.payment_settled
        ? "Finance must settle the admission invoice before enrollment."
        : "Academic Coordination must link a published course to this program before enrollment."));
    } else panel.append(button("Generate Student activation code", async () => {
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

async function staffAccountsPanel(filters = {}, offset = 0) {
  const pageSize = 25;
  const query = new URLSearchParams({limit: pageSize + 1, offset});
  for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value);
  const entries = await api("/accounts?" + query);
  const accounts = entries.slice(0, pageSize);
  const roles = [...operationalRoles, "management", "user_admin"];
  panel.replaceChildren(element("h3", "Staff accounts"),
    form("Filter accounts", [
      fillField("Name, Staff ID, or email", "q", filters.q || "", "search", false),
      choices("Role", "role", [["", "All roles"], ...roles.map(role => [role, labelFor(role)])], filters.role || ""),
      choices("Status", "status", [["", "All statuses"], ["active", "Active"], ["invited", "Invited"],
        ["awaiting_activation", "Awaiting activation"], ["inactive", "Inactive"]], filters.status || ""),
    ], values => staffAccountsPanel(values)),
    button("Clear filters", () => staffAccountsPanel()));
  const inviteId = crypto.randomUUID();
  panel.append(form("Create and send invitation", [
    field("Full name", "full_name"), field("Email", "email", "email"),
    field("Staff ID", "staff_identifier"), operationalRoleChoices(),
  ], async (data) => {
    const invitation = await api("/invitations", "PUT", { ...data, id: inviteId });
    await staffAccountsPanel();
    const link = element("a", "Open account setup");
    link.href = "/demo/applicant";
    if (invitation.emailed) {
      message.textContent = "Invitation sent.";
    } else {
      panel.prepend(element("p", "Automatic delivery unavailable. Share the invitation code securely."),
        element("p", "One-use invitation code: " + invitation.token),
        element("p", "Invitation ID: " + invitation.invitation_id), link);
    }
  }));
  if (filters.department) panel.append(element("p", "Filtered by department"));
  if (!accounts.length) panel.append(element("p", "No matching staff accounts."));
  for (const entry of accounts) {
    const card = element("article");
    const state = entry.active ? "Active" : entry.verified_at ? "Inactive"
      : entry.accepted_at ? "Awaiting activation" : entry.invitation_id ? "Invited" : "Inactive";
    card.append(element("h4", entry.full_name), element("p", state),
      element("p", entry.roles.map(labelFor).join(", ")));
    for (const department of entry.departments) {
      card.append(button(department.name, () => staffAccountsPanel({...filters, department: department.id})));
    }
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
  if (offset) panel.append(button("Previous page", () => staffAccountsPanel(filters, offset - pageSize)));
  if (entries.length > pageSize) panel.append(button("Next page", () => staffAccountsPanel(filters, offset + pageSize)));
}

async function privilegedRolesPanel(role) {
  const path = "/privileged-roles";
  const requests = await api(path);
  panel.replaceChildren(element("h3", "Privileged role requests"));
  if (role === "user_admin") {
    const accounts = (await api("/accounts")).filter(account => account.active);
    if (accounts.length) {
      panel.append(form("Request a role change", [
        choices("Staff member", "target", accounts.map(account => [account.user_id, account.full_name])),
        choices("Privileged role", "role_code", [["management", "Management"], ["user_admin", "User Administration"]]),
        choices("Change", "change", [["grant", "Grant"], ["revoke", "Revoke"]]),
        field("Reason", "explanation", "textarea"),
      ], async ({target, role_code, change, explanation}) => {
        await api(path, "POST", {id: crypto.randomUUID(), target, role_code, enable: change === "grant", explanation});
        await privilegedRolesPanel(role);
      }));
    }
  }
  if (!requests.length) panel.append(element("p", "No privileged role requests."));
  for (const entry of requests) {
    const card = element("article");
    card.append(element("h4", entry.target_name + " · " + labelFor(entry.target_role)),
      element("p", (entry.enabled ? "Grant" : "Revoke") + " · " + labelFor(entry.status)),
      element("p", entry.reason));
    if (entry.may_decide) {
      card.append(element("p", "Expires " + new Date(entry.expires_at).toLocaleString()),
        form("Save decision", [
          choices("Decision", "decision", [["approve", "Approve"], ["reject", "Reject"]]),
          field("Reason", "explanation", "textarea"),
        ], async ({decision, explanation}) => {
          await api(path + "/" + entry.id + "/decision", "PUT", {approve: decision === "approve", explanation});
          await privilegedRolesPanel(role);
        }));
    }
    panel.append(card);
  }
}

async function staffActionPolicyPanel() {
  const path = "/action-policy";
  const [requests, actions] = await Promise.all([api(path), api(path + "/catalog")]);
  panel.replaceChildren(element("h3", "Staff action permissions"));
  for (const {id: capability, label: title, roles} of actions) {
    const section = element("section");
    section.append(element("h4", title), form("Request a change", [
      choices("Staff role", "role", roles.map(role => [role, labelFor(role)])),
      choices("Change", "change", [["restrict", "Restrict"], ["restore", "Restore default access"]]),
      field("Reason", "reason", "textarea"),
    ], async ({role, change, reason}) => {
      await api(path, "POST", {id: crypto.randomUUID(), capability, role, blocked: change === "restrict", reason});
      await staffActionPolicyPanel();
    }));
    for (const entry of requests.filter(request => request.capability === capability)) {
      const card = element("article");
      card.append(element("h5", labelFor(entry.role) + " · " + labelFor(entry.state)),
        element("p", entry.blocked ? "Restrict" : "Restore default access"), element("p", entry.reason));
      if (entry.decision_note) card.append(element("p", entry.decision_note));
      if (entry.may_decide) card.append(form("Save decision", [
        choices("Decision", "decision", [["approve", "Approve"], ["reject", "Reject"]]),
        field("Reviewer note", "note", "textarea"),
      ], async ({decision, note}) => {
        await api(path + "/" + entry.id + "/decision", "PUT", {approve: decision === "approve", note});
        await staffActionPolicyPanel();
      }));
      section.append(card);
    }
    panel.append(section);
  }
}

async function leavePanel(review, reviewer = "hr") {
  const path = "/hr/leave";
  const records = await api(path + (review ? "?for_review=true" : ""));
  panel.replaceChildren(element("h3", review ? "Leave review" : "My leave"));
  if (reviewer !== "hod") panel.append(button("Leave balances", () => staffLeaveBalances(review)));
  if (review && reviewer === "hr") panel.append(button("Leave calendar", () => leaveCalendarPanel()));
  if (!review) {
    panel.append(form("Submit leave request", [
      choices("Leave type", "kind", [["annual", "Annual"], ["sick", "Sick"], ["personal", "Personal"], ["unpaid", "Unpaid"]]),
      field("First day", "start_on", "date"), field("Last day", "end_on", "date"), field("Reason", "reason", "textarea"),
    ], async (data) => {
      await api(path, "POST", { ...data, id: crypto.randomUUID() });
      await leavePanel(false);
    }));
  }
  if (!records.length) panel.append(element("p", "No leave requests."));
  for (const record of records) {
    const card = element("article");
    card.append(element("h4", review ? record.employee : labelFor(record.kind)),
      element("p", [labelFor(record.kind), record.start_on + " to " + record.end_on, labelFor(record.status)].join(" · ")),
      element("p", record.reason));
    if (record.decision_reason) card.append(element("p", record.decision_reason));
    if (record.status === "pending") {
      const fields = review ? [choices("Decision", "outcome", [["approved", "Approve"], ["rejected", "Reject"]])] : [];
      fields.push(field("Reason", "reason"));
      card.append(form(review ? "Save decision" : "Withdraw request", fields, async (data) => {
        await api(path + "/" + record.id + "/decision", "PUT", {
          outcome: review ? data.outcome : "withdrawn", reason: data.reason,
        });
        await leavePanel(review, reviewer);
      }));
    }
    panel.append(card);
  }
}

async function leaveCalendarPanel(year = new Date().getFullYear()) {
  const path = "/hr/leave-calendar/" + year;
  const calendar = await api(path);
  panel.replaceChildren(element("h3", "Leave calendar"),
    button("Back to leave", () => leavePanel(true)),
    form("View year", [fillField("Calendar year", "year", year, "number")],
      data => leaveCalendarPanel(data.year)),
    form("Save workdays and holidays", [
      fillField("Workdays (1 = Monday, 7 = Sunday, comma-separated)", "weekdays", calendar.weekdays.join(",")),
      fillField("Holidays (YYYY-MM-DD, one per line)", "holidays", calendar.holidays.join("\n"), "textarea", false),
    ], async data => {
      await api(path, "PUT", {weekdays: data.weekdays.split(",").map(Number),
        holidays: data.holidays.split(/\r?\n/).map(line => line.trim()).filter(Boolean)});
      await leaveCalendarPanel(year);
    }));
  panel.append(form("Save annual carryover policy", [
    fillField("Maximum carried days (0 disables)", "maximum", 5, "number"),
    fillField("Last date to use carryover", "expiry", year + "-03-31", "date"),
  ], async data => {
    await api("/hr/leave-carryover/" + year, "PUT", {maximum: Number(data.maximum), expiry: data.expiry});
    message.textContent = "Annual carryover policy saved.";
  }));

}

async function staffLeaveBalances(review, year = new Date().getFullYear(), employee = "") {
  const path = "/hr/leave-balances";
  const query = new URLSearchParams({year});
  if (employee) query.set("employee", employee);
  const balances = await api(path + "?" + query);
  panel.replaceChildren(element("h3", "Leave balances"),
    button("Back to leave", () => leavePanel(review)));
  const filters = [fillField("Calendar year", "year", year, "number")];
  if (review) {
    const employees = await api("/hr/employees");
    filters.push(choices("Staff member", "employee", [["", "My balance"],
      ...employees.map(entry => [entry.id, entry.full_name])], employee));
  }
  panel.append(form("View balances", filters, data => staffLeaveBalances(review, data.year, data.employee || "")));
  if (!balances.length) panel.append(element("p", "No calendar-day allocations for this year."));
  for (const row of balances) panel.append(element("p", labelFor(row.kind) + " · " + row.remaining_days +
    " remaining of " + row.allocated_days + " leave days · " + row.used_days + " used"));
  if (review && employee) {
    panel.append(form("Adjust allocation", [
      choices("Leave type", "category", [["annual", "Annual"], ["sick", "Sick"], ["personal", "Personal"]]),
      field("Calendar days to add or deduct", "days", "number"), field("Reason", "explanation", "textarea"),
    ], async ({category, days, explanation}) => {
      await api(path, "POST", {id: crypto.randomUUID(), employee, year_no: Number(year), category,
        change_days: Number(days), explanation});
      await staffLeaveBalances(review, year, employee);
    }));
  }
}

function formatStaffMoney(paise) {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(paise / 100);
}

async function payrollPanel(role, month = new Date().toISOString().slice(0, 7)) {
  const path = "/hr/payroll";
  const records = await api(path + "?period=" + month + "-01");
  const monthField = field("Payroll month", "month", "month");
  monthField.querySelector("input").value = month;
  panel.replaceChildren(element("h3", "Payroll inputs"),
    form("View month", [monthField], data => payrollPanel(role, data.month)),
    button("Export approved payroll CSV", () => downloadStaffFile(path + "/export?period=" + month + "-01",
      "approved-payroll-" + month + ".csv")));
  if (role === "hr") {
    const employees = await api("/hr/employees");
    const leave = await api("/hr/leave?for_review=true");
    const eligible = leave.filter(item => item.kind === "unpaid" && item.status === "approved");
    if (employees.length) {
      panel.append(form("Submit payroll input", [
        choices("Employee", "employee_id", employees.map(item => [item.id, item.full_name])),
        choices("Input type", "kind", [["allowance","Allowance"],["deduction","Deduction"],
          ["overtime","Overtime"],["unpaid_leave","Unpaid leave"]]),
        field("Amount in rupees", "amount", "number"), field("Note", "note", "textarea"),
        choices("Approved unpaid leave (if applicable)", "leave_id",
          [["", "None"], ...eligible.map(l => [l.id, l.employee + " · " + l.start_on])]),
      ], async (data) => {
        await api(path, "POST", {
          id: crypto.randomUUID(), employee_id: data.employee_id, period: month + "-01",
          kind: data.kind, amount_paise: Math.round(Number(data.amount) * 100),
          note: data.note, leave_id: data.leave_id || null,
        });
        await payrollPanel(role, month);
      }));
    }
  }
  if (!records.length) panel.append(element("p", "No payroll inputs for this month."));
  for (const row of records) {
    const card = element("article");
    card.append(element("h4", row.employee),
      element("p", [labelFor(row.kind), formatStaffMoney(row.amount_paise), labelFor(row.status)].join(" · ")),
      element("p", row.note));
    if (row.review_note) card.append(element("p", row.review_note));
    if (row.may_review) {
      card.append(form("Save payroll review", [
        choices("Decision", "outcome", [["approved", "Approve"], ["rejected", "Reject"]]),
        field("Reason", "reason"),
      ], async (data) => {
        await api(path + "/" + row.id + "/decision", "PUT", data);
        await payrollPanel(role, month);
      }));
    }
    panel.append(card);
  }
}

function resourceFields(resource = {}) {
  const stops = field("Route stops, one per line", "stops", "textarea");
  const input = stops.querySelector("textarea");
  input.required = false;
  input.value = (resource.stops || []).join("\n");
  const fields = [
    choices("Resource type", "kind", [["hostel","Hostel room"],["transport","Transport route"]]),
    field("Code", "code"), field("Name", "title"), field("Capacity", "capacity", "number"),
    field("Fee per booking in rupees", "fee", "number"), stops,
    choices("Availability", "active", [["true","Active"],["false","Inactive"]]),
  ];
  const values = { ...resource, fee: resource.fee_paise == null ? "" : resource.fee_paise / 100,
    active: String(resource.active ?? true) };
  for (const wrapper of fields) {
    const control = wrapper.querySelector("input,select");
    if (control && values[control.name] !== undefined) control.value = values[control.name];
  }
  return fields;
}

async function saveResource(id, data) {
  await api("/logistics/resources/" + id, "PUT", {
    code: data.code, title: data.title, kind: data.kind, active: data.active === "true",
    capacity: Number(data.capacity), fee_paise: Math.round(Number(data.fee) * 100),
    stops: data.stops.split("\n").map(line => line.trim()).filter(Boolean),
  });
}

async function logisticsPanel(role) {
  const resources = await api("/logistics/resources");
  panel.replaceChildren(element("h3", "Hostel and transport"));
  if (role === "hostel_transport") {
    panel.append(form("Add room or route", resourceFields(), async (data) => {
      await saveResource(crypto.randomUUID(), data);
      await logisticsPanel(role);
    }));
  }
  if (!resources.length) panel.append(element("p", "No rooms or routes configured."));
  for (const resource of resources) {
    const card = element("article");
    card.append(element("h4", resource.code + " · " + resource.title),
      element("p", (resource.active ? "Active" : "Inactive") + " · " + resource.occupied_today + "/" + resource.capacity + " occupied today"),
      button("View allocations", () => logisticsResourcePanel(role, resource)));
    panel.append(card);
  }
}

async function logisticsResourcePanel(role, resource, search = "") {
  const path = "/logistics/allocations";
  const rows = await api(path + "?resource_id=" + resource.id);
  panel.replaceChildren(element("h3", resource.title), button("Back to rooms and routes", () => logisticsPanel(role)));
  const pricingPath = "/logistics/resources/" + resource.id + "/fee-rule";
  const rule = await api(pricingPath);
  panel.append(element("p", formatStaffMoney(rule.fee_paise) +
    (rule.mode === "monthly" ? " per calendar month" : rule.mode === "daily" ? " per booked day" : " per booking") + " · Due " + rule.due_offset + " days after start"));
  if (resource.kind === "transport") {
    const stopPath = "/logistics/resources/" + resource.id + "/stop-prices";
    const rates = await api(stopPath);
    for (const rate of rates) panel.append(element("p", rate.stop + " · " + formatStaffMoney(rate.fee_paise)));
    if (role === "management" && resource.stops.length) {
      panel.append(form("Save stop rate", [
        choices("Pickup stop", "stop", resource.stops.map(stop => [stop, stop])),
        fillField("Rate in rupees (blank uses the route rate)", "fee", "", "number", false),
      ], async ({stop, fee}) => {
        await api(stopPath, "PUT", {stop, fee_paise: fee === "" ? null : Math.round(Number(fee) * 100)});
        await logisticsResourcePanel(role, resource, search);
      }));
    }
  }
  if (role === "management") {
    panel.append(form("Save pricing for new allocations", [
      choices("Pricing", "mode", [["flat", "Per booking"], ["daily", "Per booked day"], ["monthly", "Per calendar month"]], rule.mode),
      fillField("Rate in rupees", "fee", rule.fee_paise / 100, "number"),
      fillField("Days after start until due", "due_offset", rule.due_offset, "number"),
    ], async data => {
      await api(pricingPath, "PUT", {mode: data.mode, fee_paise: Math.round(Number(data.fee) * 100),
        due_offset: Number(data.due_offset)});
      await logisticsResourcePanel(role, resource, search);
    }));
  }

  if (role === "hostel_transport") {
    panel.append(form("Save room or route", resourceFields(resource), async (data) => {
      await saveResource(resource.id, data);
      await logisticsPanel(role);
    }));
    if (resource.active) {
      panel.append(form("Find student", [field("Student name or roll number", "term")],
        data => logisticsResourcePanel(role, resource, data.term)));
      if (search) {
        const students = await api("/logistics/students?term=" + encodeURIComponent(search));
        if (students.length) {
          const fields = [
            choices("Student", "student_id", students.map(s => [s.id,s.name + " · " + s.roll_number])),
            field("Start date", "start_on", "date"), field("Departure date", "end_on", "date"),
          ];
          if (resource.kind === "transport") {
            fields.push(choices("Pickup stop", "pickup_stop", resource.stops.map(stop => [stop,stop])));
          }
          panel.append(form("Allocate", fields, async (data) => {
            await api(path,"POST",{...data,id:crypto.randomUUID(),resource_id:resource.id});
            await logisticsResourcePanel(role,resource);
          }));
        } else panel.append(element("p", "No students match that search."));
      }
    }
  }
  if (!rows.length) panel.append(element("p", "No allocations."));
  for (const row of rows) {
    const card = element("article");
    card.append(element("h4", row.student + " · " + row.roll_number),
      element("p", row.start_on + " to " + (row.release_on || row.end_on)),
      element("p", "Fee: " + formatStaffMoney(row.fee_paise) + " · Paid: " + formatStaffMoney(row.paid_paise)));
    if (row.pickup_stop) card.append(element("p", "Pickup: " + row.pickup_stop));
    if (row.release_on) card.append(element("p", "Released. The fee record is retained."));
    else if (role === "hostel_transport") {
      card.append(form("Release allocation", [field("Departure date", "end_on", "date")], async (data) => {
        await api(path + "/" + row.id + "/release", "PUT", data);
        await logisticsResourcePanel(role,resource);
      }));
    }
    panel.append(card);
  }
}

async function coordinatorPanel() {
  const offerings = await api("/academic/offerings");
  panel.replaceChildren(element("h3", "Timetable and faculty"));
  if (!offerings.length) panel.append(element("p", "No offerings in your departments."));
  for (const offering of offerings) {
    const row = element("article");
    row.append(element("h4", offering.code + " · " + offering.title),
      element("p", offering.department),button("Open offering", () => coordinatorOffering(offering)));
    panel.append(row);
  }
}

function dateTimeInput(label, name, timestamp) {
  const wrapper = field(label,name,"datetime-local");
  if (timestamp) {
    const value = new Date(timestamp);
    const local = new Date(value.getTime() - value.getTimezoneOffset() * 60_000);
    wrapper.querySelector("input").value = local.toISOString().slice(0,16);
  }
  return wrapper;
}

function scheduleClassForm(path, offering, faculty, current = {}) {
  const title = field("Class title","title");
  title.querySelector("input").value = current.title || "";
  const room = field("Room","classroom");
  room.querySelector("input").required = false;
  room.querySelector("input").value = current.classroom || "";
  const instructor = choices("Allocated faculty","instructor_binding_id",
    [["","None"],...faculty.filter(f => f.allocated).map(f => [f.binding_id,f.name])]);
  instructor.querySelector("select").value = current.instructor_binding_id || "";
  const visibility = choices("Visibility","published",[["false","Draft"],["true","Publish to students"]]);
  visibility.querySelector("select").value = String(current.published || false);
  return form(current.id ? "Save class" : "Create class",[
    title,dateTimeInput("Starts","starts_at",current.starts_at),dateTimeInput("Ends","ends_at",current.ends_at),
    room,instructor,visibility,
  ],async (data) => {
    await api(path + "/" + (current.id || crypto.randomUUID()),"PUT",{
      title:data.title,starts_at:new Date(data.starts_at).toISOString(),ends_at:new Date(data.ends_at).toISOString(),
      classroom:data.classroom || null,instructor_binding_id:data.instructor_binding_id || null,
      live_url:current.live_url || null,published:data.published==="true",
    });
    await coordinatorOffering(offering);
  });
}

async function coordinatorOffering(offering) {
  const base = "/academic/offerings/" + offering.id;
  const [faculty, classes] = await Promise.all([api(base + "/faculty"),api(base + "/classes")]);
  panel.replaceChildren(element("h3",offering.title),button("Back to offerings",coordinatorPanel));
  for (const instructor of faculty) {
    const row = element("article");
    row.append(element("p",instructor.name + " · " + labelFor(instructor.role)),
      button(instructor.allocated ? "Remove allocation" : "Allocate faculty",async () => {
        await api(base + "/faculty/" + instructor.binding_id,"PUT",{enabled:!instructor.allocated});
        await coordinatorOffering(offering);
      }));
    panel.append(row);
  }
  if (offering.published) panel.append(scheduleClassForm(base + "/classes",offering,faculty));
  for (const session of classes) {
    const row = element("article");
    row.append(element("h4",session.title),
      element("p",new Date(session.starts_at).toLocaleString() + " · " + (session.published ? labelFor(session.status) : "Draft")));
    if (session.status !== "cancelled") {
      row.append(scheduleClassForm(base + "/classes",offering,faculty,session),
        button("Cancel class",async () => {
          const {title,starts_at,ends_at,classroom,instructor_binding_id,live_url,published} = session;
          await api(base + "/classes/" + session.id,"PUT",{
            title,starts_at,ends_at,classroom,instructor_binding_id,live_url,published,status:"cancelled",
          });
          await coordinatorOffering(offering);
        }));
    }
    panel.append(row);
  }
}

async function examCellPanel() {
  const offerings = await api("/exam-cell/offerings");
  panel.replaceChildren(element("h3","Exams and hall tickets"));
  if (!offerings.length) panel.append(element("p","No published offerings in your departments."));
  for (const offering of offerings) {
    const row = element("article");
    row.append(element("h4",offering.code + " · " + offering.title),
      element("p",offering.department),button("View exams",() => examsForOffering(offering)));
    panel.append(row);
  }
}

function examForm(path, offering, current = {}) {
  const title = field("Exam title","title");
  title.querySelector("input").value = current.title || "";
  const room = field("Room","room");
  room.querySelector("input").required = false;
  room.querySelector("input").value = current.room || "";
  const visibility = choices("Visibility","published",[["false","Draft"],["true","Publish to students"]]);
  visibility.querySelector("select").value = String(current.published || false);
  if (current.published) visibility.querySelector("select").options[0].disabled = true;
  return form(current.id ? "Save exam" : "Create exam",[
    title,dateTimeInput("Starts","starts_at",current.starts_at),dateTimeInput("Ends","ends_at",current.ends_at),room,visibility,
  ],async (data) => {
    await api(path + "/" + (current.id || crypto.randomUUID()),"PUT",{
      title:data.title,room:data.room || null,starts_at:new Date(data.starts_at).toISOString(),
      ends_at:new Date(data.ends_at).toISOString(),published:data.published==="true",
    });
    await examsForOffering(offering);
  });
}

async function examsForOffering(offering) {
  const path = "/exam-cell/offerings/" + offering.id + "/exams";
  const exams = await api(path);
  panel.replaceChildren(element("h3",offering.title),button("Back to offerings",examCellPanel),
    examForm(path,offering));
  for (const exam of exams) {
    const row = element("article");
    row.append(element("h4",exam.title),
      element("p",new Date(exam.starts_at).toLocaleString() + " · " + (exam.published ? labelFor(exam.status) : "Draft")),
      button("View roster",() => examRoster(offering,exam)));
    if (exam.status!=="cancelled") {
      row.append(examForm(path,offering,exam),button("Cancel exam",async () => {
        const {title,starts_at,ends_at,room,published} = exam;
        await api(path + "/" + exam.id,"PUT",{title,starts_at,ends_at,room,published,status:"cancelled"});
        await examsForOffering(offering);
      }));
    }
    panel.append(row);
  }
}

async function examRoster(offering, exam) {
  const base = "/exam-cell/exams/" + exam.id;
  const rows = await api(base + "/roster");
  panel.replaceChildren(element("h3",exam.title),button("Back to exams",() => examsForOffering(offering)));
  if (!rows.length) panel.append(element("p","No students are enrolled in this offering."));
  for (const row of rows) {
    const card = element("article");
    card.append(element("h4",row.student + " · " + row.roll_number),element("p",labelFor(row.eligibility)));
    if (row.eligibility_note) card.append(element("p",row.eligibility_note));
    if (exam.status!=="cancelled") {
      const statusField = choices("Eligibility","eligibility",[["pending","Pending"],["eligible","Eligible"],
        ["ineligible","Ineligible"]]);
      statusField.querySelector("select").value = row.eligibility==="unregistered" ? "pending" : row.eligibility;
      card.append(form("Save eligibility",[statusField,field("Reason","reason")],async (data) => {
        await api(base + "/eligibility/" + row.user_id,"PUT",data);
        await examRoster(offering,exam);
      }));
      if (row.has_ticket) card.append(element("p","Current hall ticket is available in the Student Portal."));
      else if (exam.published && row.eligibility==="eligible") {
        card.append(button("Issue hall ticket",async () => {
          await api(base + "/hall-tickets/" + row.user_id,"PUT");
          await examRoster(offering,exam);
        }));
      }
    }
    panel.append(card);
  }
}

async function financeLedgerPanel(role, term = "", overdue = false) {
  const params = new URLSearchParams({term, overdue});
  const invoices = await api("/finance/invoices?" + params);
  const search = field("Search reference, name or roll number","term");
  search.querySelector("input").value = term;
  search.querySelector("input").required = false;
  const pastDue = choices("Invoice view","overdue",[["false","All invoices"],["true","Overdue only"]]);
  pastDue.querySelector("select").value = String(overdue);
  panel.replaceChildren(element("h3","Finance ledger"),
    form("Filter invoices",[search,pastDue],data => financeLedgerPanel(role,data.term,data.overdue==="true")),
    button("Reconciliation",() => financeReconciliation(role)),
    button("Adjustment queue",() => financeAdjustments(role)));
  panel.append(form("Export invoice details CSV", [
    field("Due from", "from_on", "date"), field("Due through", "through_on", "date"),
    choices("Invoices", "overdue", [["false", "All invoices"], ["true", "Overdue only"]], String(overdue)),
  ], data => downloadStaffFile("/finance/invoices/export?" + new URLSearchParams(data), "invoice-details.csv")));
  if (role==="management") {
    const {enabled} = await api("/finance/reminder-policy");
    panel.append(button(enabled ? "Disable scheduled fee reminders" : "Enable scheduled fee reminders", async () => {
      await api("/finance/reminder-policy", "PUT", {enabled: !enabled});
      await financeLedgerPanel(role, term, overdue);
    }));
  }
  if (role==="finance") panel.append(button("Issue invoice",financeInvoiceForm),
    button("Bulk invoicing",financeBulkInvoices));
  if (!invoices.length) panel.append(element("p","No matching invoices."));
  for (const invoice of invoices) {
    const card = element("article");
    card.append(element("h4",invoice.reference + " · " + invoice.student),
      element("p","Due " + invoice.due_on + " · Outstanding " + formatStaffMoney(invoice.outstanding_paise)),
      button("Open invoice",() => financeInvoiceDetails(role,invoice)));
    panel.append(card);
  }
}

async function financeBulkInvoices() {
  const path = "/finance/invoices/bulk";
  panel.replaceChildren(element("h3", "Bulk invoicing"),
    button("Back to ledger", () => financeLedgerPanel("finance")),
    element("p", "Paste up to 100 rows from a spreadsheet. Columns in order: Student ID, invoice reference, description, due date (YYYY-MM-DD), amount in paise."),
    form("Preview invoices", [field("Spreadsheet rows without headers", "data", "textarea")], async ({data}) => {
      const lines = data.trim().split(/\r?\n/);
      const invoices = lines.map((line, index) => {
        const values = line.split("\t").map(value => value.trim());
        if (values.length !== 5 || !/^[0-9]+$/.test(values[4])) {
          throw new Error("Check the five columns on row " + (index + 1) + ".");
        }
        const [student_id, reference, description, due_on, amount] = values;
        return {id: crypto.randomUUID(), student_id, reference, description, due_on, amount_paise: Number(amount)};
      });
      const batch = {invoices};
      const preview = await api(path + "/preview", "POST", batch);
      panel.replaceChildren(element("h3", "Invoice preview"), button("Edit batch", financeBulkInvoices));
      preview.forEach((row, index) => {
        panel.append(element("p", [invoices[index].reference, row.student, row.roll_number,
          reportMoney(invoices[index].amount_paise), labelFor(row.status)].filter(Boolean).join(" · ")));
      });
      if (preview.every(row => ["ready", "already_issued"].includes(row.status))) {
        panel.append(button("Issue " + preview.length + " invoices", async () => {
          await api(path, "POST", batch);
          await financeLedgerPanel("finance");
          message.textContent = "Invoice batch issued.";
        }));
      }
    }));
}

async function financeInvoiceForm(term = "") {
  panel.replaceChildren(element("h3","Issue invoice"),button("Back to ledger",() => financeLedgerPanel("finance")),
    form("Find student",[field("Name or roll number","term")],data => financeInvoiceForm(data.term)));
  if (!term) return;
  const students = await api("/finance/students?term=" + encodeURIComponent(term));
  if (!students.length) {
    panel.append(element("p","No students match the search."));
    return;
  }
  panel.append(form("Issue invoice",[
    choices("Student","student_id",students.map(s => [s.id,s.student + " · " + s.roll_number])),
    field("Invoice reference","reference"),field("Description","description"),
    field("Due date","due_on","date"),field("Amount in rupees","amount","number"),
  ],async (data) => {
    await api("/finance/invoices","POST",{
      id:crypto.randomUUID(),student_id:data.student_id,reference:data.reference,description:data.description,
      due_on:data.due_on,amount_paise:Math.round(Number(data.amount)*100),
    });
    await financeLedgerPanel("finance",data.reference);
  }));
}

async function financeInvoiceDetails(role, invoice) {
  const payments = await api("/finance/invoices/" + invoice.id + "/payments");
  panel.replaceChildren(element("h3",invoice.reference),element("p",invoice.description),
    element("p",invoice.student + " · " + invoice.roll_number),button("Back to ledger",() => financeLedgerPanel(role)),
    button("View adjustments",() => financeAdjustments(role,invoice.id)));
  for (const payment of payments) {
    const card = element("article");
    card.append(element("p",[labelFor(payment.method),labelFor(payment.status),formatStaffMoney(payment.amount_paise)].join(" · ")));
    panel.append(card);
  }
  if (role==="finance") {
    if (invoice.outstanding_paise>0) {
      panel.append(button("Send Student reminder",async () => {
        await api("/finance/invoices/" + invoice.id + "/reminder","PUT");
        message.textContent = "Reminder available in the Student inbox.";
      }));
    }
    const refundable = payments.filter(p => p.refundable_paise>0);
    const kinds = [["concession","Concession"],["discount","Discount"],["scholarship","Scholarship"]];
    if (refundable.length) kinds.push(["refund","Refund"]);
    panel.append(form("Request adjustment",[
      choices("Adjustment type","kind",kinds),
      choices("Original payment for refunds","payment_id",[["","None"],...refundable.map(p =>
        [p.id,labelFor(p.method) + " · " + formatStaffMoney(p.refundable_paise) + " refundable"])]),
      field("Amount in rupees","amount","number"),field("Reason","reason","textarea"),
    ],async (data) => {
      await api("/finance/adjustments","POST",{
        id:crypto.randomUUID(),invoice_id:invoice.id,payment_id:data.payment_id || null,kind:data.kind,
        amount_paise:Math.round(Number(data.amount)*100),reason:data.reason,
      });
      await financeAdjustments(role,invoice.id);
    }));
  }
}

async function financeAdjustments(role, invoice = null) {
  const path = "/finance/adjustments";
  const rows = await api(path + (invoice ? "?invoice_id=" + invoice : ""));
  panel.replaceChildren(element("h3","Fee adjustment queue"),button("Back to ledger",() => financeLedgerPanel(role)));
  if (!rows.length) panel.append(element("p","No fee adjustment requests."));
  for (const row of rows) {
    const card = element("article");
    card.append(element("h4",row.reference + " · " + row.student),
      element("p",[labelFor(row.kind),formatStaffMoney(row.amount_paise),labelFor(row.status)].join(" · ")),
      element("p",row.reason));
    if (row.decision_reason) card.append(element("p",row.decision_reason));
    if (row.external_reference) card.append(element("p","External refund reference: " + row.external_reference));
    if (row.may_review) {
      card.append(form("Save decision",[
        choices("Outcome","outcome",[["approved","Approve"],["rejected","Reject"]]),field("Reason","reason"),
      ],async (data) => {
        await api(path + "/" + row.id + "/decision","PUT",data);
        await financeAdjustments(role,invoice);
      }));
    } else if (role==="finance" && row.kind==="refund" && row.status==="approved") {
      card.append(form("Record completed refund",[field("External transaction reference","reference")],async (data) => {
        await api(path + "/" + row.id + "/refund","PUT",data);
        await financeAdjustments(role,invoice);
      }));
    }
    panel.append(card);
  }
}

async function financeReconciliation(role, from = "", through = "") {
  const start = field("From","from_on","date");
  const end = field("Through","through_on","date");
  start.querySelector("input").value = from;
  end.querySelector("input").value = through;
  panel.replaceChildren(element("h3","Payment reconciliation"),
    button("Back to ledger",() => financeLedgerPanel(role)),
    form("View reconciliation",[start,end],data => financeReconciliation(role,data.from_on,data.through_on)));
  if (!from || !through) return;
  const range = new URLSearchParams({from_on:from,through_on:through});
  const rows = await api("/finance/reconciliation?" + range);
  panel.append(button("Export reconciliation CSV", () => downloadStaffFile(
    "/finance/reconciliation/export?" + range, "finance-reconciliation.csv")));
  if (!rows.length) panel.append(element("p","No transactions in this date range."));
  for (const row of rows) {
    panel.append(element("p",[labelFor(row.method),labelFor(row.mode),labelFor(row.status),
      row.payments + " transactions",formatStaffMoney(row.amount_paise)].join(" · ")));
  }
}

function scoreField(label, name, current = null) {
  const wrapper = field(label, name, "number");
  const input = wrapper.querySelector("input");
  input.min = "0";
  input.step = "0.01";
  if (current !== null) input.value = current;
  return wrapper;
}

async function gradingBandsPanel() {
  const path = "/marks/grade-policy";
  const {bands} = await api(path);
  panel.replaceChildren(element("h3", "Grading bands"),
    element("p", "Enter one grade and minimum percentage per line, such as A 80. Include a band starting at 0. An empty form restores manual grade entry."),
    form("Save grading bands", [
      fillField("Grade and minimum percentage", "bands", bands.map(band => band.grade + " " + band.minimum).join("\n"), "textarea", false),
    ], async data => {
      const grades = data.bands.split("\n").map(row => row.trim()).filter(Boolean).map(row => {
        const [grade, minimum, extra] = row.split(/\s+/);
        if (!minimum || extra || !/^\d+$/.test(minimum)) throw new Error("Enter a grade and a whole-number percentage per line.");
        return {grade, minimum: Number(minimum)};
      });
      await api(path, "PUT", {bands: grades});
      await gradingBandsPanel();
      message.textContent = "Grading bands saved.";
    }));
}

async function marksPanel(role) {
  const rows = await api("/marks");
  panel.replaceChildren(element("h3", "Marks and results"));
  const bands = role === "exam_cell" ? (await api("/marks/grade-policy")).bands : [];
  if (bands.length) {
    panel.append(element("p", "Grade bands: " + bands.map(band => band.grade + " from " + band.minimum + "%").join(" · ")));
  }
  if (role === "exam_cell") {
    const candidates = await api("/marks/candidates");
    if (candidates.length) {
      panel.append(form("Open a result draft", [
        choices("Student and term", "target", candidates.map(c => [
          c.student_id + "/" + c.semester_id, c.roll_number + " · " + c.student + " · " + c.semester,
        ])),
        scoreField("Institution GPA scale", "gpa_scale"),
      ], async (data) => {
        const [student_id, semester_id] = data.target.split("/");
        await api("/marks", "POST", {id: crypto.randomUUID(), student_id, semester_id, gpa_scale: data.gpa_scale});
        await marksPanel(role);
      }));
    }
  }
  if (!rows.length) panel.append(element("p", "No marks records are assigned to this workspace."));
  const offeredReviews = new Set();
  for (const row of rows) {
    const card = element("article");
    const status = row.published ? "Published" : row.locked ? "Awaiting Management" : labelFor(row.mark_state);
    card.append(element("h4", row.student + " · " + row.course_title),
      element("p", row.roll_number + " · " + row.semester + " · Version " + row.version + " · " + status));
    if (row.internal_marks != null) card.append(element("p", "Internal: " + row.internal_marks + " / " + row.internal_limit));
    if (row.external_marks != null) card.append(element("p", "External: " + row.external_marks + " / " + row.external_limit + " · " + row.grade));
    const update = async (action, data = {}) => {
      await api("/marks/" + row.result_id + "/offerings/" + row.offering_id, "PUT", {action, ...data});
      await marksPanel(role);
    };
    if (!row.published && !row.locked) {
      if (role === "exam_cell" && row.mark_state === "unconfigured") {
        card.append(form("Set marks limits", [scoreField("Maximum internal marks", "value"),
          scoreField("Maximum external marks", "external_limit")], data => update("limits", data)));
      }
      if (["professor", "assistant_professor"].includes(role) && row.mark_state === "draft") {
        card.append(form("Submit internal marks", [scoreField("Internal marks", "value")], data => update("submit", data)));
      }
      if (row.reviewable) {
        card.append(button("Accept internal marks", () => update("accept")),
          button("Return for correction", () => update("return")));
      }
      if (role === "exam_cell" && ["reviewed", "ready"].includes(row.mark_state)) {
        const grade = bands.length
          ? choices("Official grade", "grade", bands.map(band => [band.grade, band.grade + " · " + band.minimum + "% minimum"]),
              row.grade)
          : fillField("Official grade", "grade", row.grade);
        card.append(form("Finalize course marks", [scoreField("External marks", "value", row.external_marks), grade],
          data => update("finalize", data)));
      }
      if (row.ready_to_request && !offeredReviews.has(row.result_id)) {
        offeredReviews.add(row.result_id);
        card.append(button("Request result publication", async () => {
          await api("/approvals", "POST", {id: crypto.randomUUID(), kind: "result_publication", target: row.result_id});
          await marksPanel(role);
        }));
      }
    }
    panel.append(card);
  }
}

async function curriculumPanel(role) {
  const data = await api("/curriculum");
  panel.replaceChildren(element("h3", "Curriculum"));
  if (!data.offerings.length) panel.append(element("p", "No courses are available for this role."));
  for (const offering of data.offerings) {
    const card = element("article");
    card.append(element("h4", offering.title), button("Open curriculum", () => editCurriculum(role, offering)));
    panel.append(card);
  }
  for (const row of data.requests) {
    const card = element("article");
    const payload = row.payload;
    card.append(element("h4", row.course + " · " + labelFor(row.kind)),
      element("p", labelFor(row.status) + (payload.title ? " · " + payload.title : "")));
    if (payload.body) card.append(element("p", payload.body));
    if (payload.media_url) card.append(element("p", payload.media_url));
    if (row.review_reason) card.append(element("p", row.review_reason));
    if (row.may_review) {
      card.append(form("Save review", [
        choices("Decision", "approve", [["true","Approve and publish"],["false","Reject"]]), field("Reason", "reason"),
      ], async data => {
        await api("/curriculum/requests/" + row.id + "/decision", "PUT",
          {approve: data.approve === "true", reason: data.reason});
        await curriculumPanel(role);
      }));
    }
    panel.append(card);
  }
}

function fillField(label, name, current, type = "text", required = true) {
  const wrapper = field(label, name, type);
  const input = wrapper.querySelector("input,textarea");
  input.value = current ?? "";
  input.required = required;
  return wrapper;
}

function curriculumForm(role, offering, kind, parent = null, existing = {}) {
  const input = [];
  if (kind === "unit" || kind === "lesson") {
    input.push(fillField("Title", "title", existing.title), fillField("Display order", "position", existing.position, "number"));
  }
  if (kind === "material") input.push(fillField("File name (.txt)", "filename", existing.filename));
  if (kind !== "unit") input.push(fillField("Content", "body", existing.body, "textarea"));
  if (kind === "lesson") {
    const media = choices("Media", "media_type", [["","None"],["video","Video"],["pdf","PDF"],["presentation","Presentation"]]);
    media.querySelector("select").value = existing.media_type ?? "";
    input.push(media, fillField("HTTPS media link", "media_url", existing.media_url, "url", false));
  }
  return form("Submit " + kind + " for review", input, async data => {
    if (data.position !== undefined) data.position = Number(data.position);
    if (kind === "lesson") {
      data.media_type ||= null;
      data.media_url ||= null;
    }
    if (kind !== "syllabus") data.id = existing.id ?? crypto.randomUUID();
    if (parent) data.parent_id = parent;
    await api("/curriculum/requests", "POST", {
      id: crypto.randomUUID(), offering_id: offering.offering_id, change: {kind, ...data},
    });
    await curriculumPanel(role);
  });
}

function editCurriculum(role, offering) {
  const senior = role !== "assistant_professor";
  panel.replaceChildren(element("h3", offering.title), button("Back to curriculum", () => curriculumPanel(role)));
  if (senior) {
    panel.append(curriculumForm(role, offering, "syllabus", null, {body: offering.syllabus}),
      curriculumForm(role, offering, "unit"));
  }
  for (const unit of offering.units) {
    const section = element("article");
    section.append(element("h4", unit.title));
    if (senior) section.append(curriculumForm(role, offering, "unit", null, unit));
    section.append(curriculumForm(role, offering, "lesson", unit.id));
    for (const lesson of unit.lessons) {
      const tools = element("details");
      tools.append(element("summary", lesson.title), curriculumForm(role, offering, "lesson", unit.id, lesson),
        curriculumForm(role, offering, "material", lesson.id));
      for (const material of lesson.materials) {
        tools.append(curriculumForm(role, offering, "material", lesson.id, material));
      }
      section.append(tools);
    }
    panel.append(section);
  }
}

async function attendanceCorrectionsPanel() {
  const rows = await api("/attendance-corrections");
  panel.replaceChildren(element("h3", "Attendance corrections"));
  const requests = await api("/attendance-requests");
  for (const request of requests) {
    const row = rows.find(mark => mark.session_id === request.session_id && mark.student_id === request.user_id);
    const card = element("article");
    card.append(element("h4", "Student correction request · " + (row?.student || "Student")),
      element("p", request.reason + " · " + labelFor(request.status)));
    if (request.note) card.append(element("p", request.note));
    if (request.status === "pending" && row) {
      const status = choices("Corrected status", "status", ["present","absent","late","excused"].map(value => [value,labelFor(value)]));
      const credit = fillField("Credit from 0 to 1 (blank excludes it)", "credit", row.credit, "number", false);
      credit.querySelector("input").step = "0.0001";
      card.append(form("Record decision", [choices("Decision", "decision", [["approved","Approve"],["rejected","Reject"]]),status,credit,field("Decision reason", "reason")], async data => {
        await api("/attendance-requests/" + request.id + "/decision", "PUT", {
          approve:data.decision === "approved", reason:data.reason, expected_status:row.status,
          expected_credit:row.credit, status:data.status, credit:data.credit || null,
        });
        await attendanceCorrectionsPanel();
      }));
    }
    panel.append(card);
  }

  if (!rows.length) panel.append(element("p", "No published marks are available for your departments."));
  for (const row of rows) {
    const card = element("article");
    const statuses = ["present","absent","late","excused"];
    const state = choices("Corrected status", "status", statuses.map(value => [value, labelFor(value)]));
    state.querySelector("select").value = row.status;
    const credit = fillField("Credit from 0 to 1 (blank excludes it)", "credit", row.credit, "number", false);
    credit.querySelector("input").step = "0.0001";
    card.append(element("h4", row.student + " · " + row.course),
      element("p", new Date(row.starts_at).toLocaleString() + " · " + labelFor(row.status)),
      form("Save correction", [state, credit, field("Reason", "reason")], async data => {
        await api("/attendance-corrections/" + row.session_id + "/" + row.student_id, "PUT", {
          operation_id: crypto.randomUUID(), status: data.status, credit: data.credit || null, reason: data.reason,
          expected_status: row.status, expected_credit: row.credit,
        });
        await attendanceCorrectionsPanel();
      }));
    panel.append(card);
  }
}

async function discussionPanel() {
  const rows = await api("/discussions");
  panel.replaceChildren(element("h3", "Course discussions"));
  if (!rows.length) panel.append(element("p", "No student questions to review."));
  for (const row of rows) {
    const card = element("article");
    card.append(element("h4", row.subject), element("p", row.course + " · " + row.student + " · " + labelFor(row.status)),
      button("Open discussion", () => discussionDetail(row.id)));
    panel.append(card);
  }
}

async function discussionDetail(id) {
  const path = "/discussions/" + id;
  const row = await api(path);
  panel.replaceChildren(element("h3", row.subject), button("Back to discussions", discussionPanel),
    element("p", row.course + " · " + row.student + " · " + labelFor(row.status)), element("p", row.body));
  for (const entry of row.messages) {
    const card = element("article");
    card.append(element("h4", entry.from_student ? "Student" : "Staff"), element("p", entry.detail));
    panel.append(card);
  }
  if (row.status !== "closed") {
    const actions = row.status === "resolved" ? [["reopened","Reopen"]] : [["reply","Reply"],["resolved","Resolve"]];
    panel.append(form("Save action", [choices("Action", "action", actions), field("Message", "message", "textarea")],
      async data => {
        await api(path + "/actions", "POST", {id: crypto.randomUUID(), ...data});
        await discussionDetail(id);
      }));
  }
}

const managementQueueLabels = {
  approvals: "Pending approvals",
  admissions: "Admissions decisions",
  payments: "Offline payments awaiting Finance",
  support: "Open support tickets",
};

function reportMoney(value) {
  if (value == null) return "—";
  const paise = BigInt(value);
  const units = (paise < 0n ? -paise : paise).toString().padStart(3, "0");
  const rupees = new Intl.NumberFormat("en-IN").format(BigInt(units.slice(0, -2)));
  return (paise < 0n ? "−" : "") + "₹" + rupees + "." + units.slice(-2);
}

async function managementAnalyticsPanel() {
  const {summary, reports} = await api("/management/analytics");
  panel.replaceChildren(element("h3", "Management analytics"));
  const overviewCards = element("section");
  overviewCards.className = "analytics-grid";
  for (const [label, value, open] of [
    ["Active applications", summary.active_applications, () => managementReport("admissions")],
    ["Students with open mentor risks", summary.students_at_risk, () => managementReport("risk")],
    ["Overdue fees", reportMoney(summary.overdue_paise), () => managementReport("fees")],
    ["Open operations items", summary.open_operations, managementWork],
  ]) {
    const card = element("article");
    card.append(element("h4", label), element("p", String(value)), button("View breakdown", open));
    overviewCards.append(card);
  }
  const reportCards = element("section");
  reportCards.className = "analytics-grid";
  for (const report of reports) {
    const card = element("article");
    card.append(element("h4", report.title), button("Open report", () => managementReport(report.topic)));
    reportCards.append(card);
  }
  panel.append(overviewCards, element("h4", "Reports"), reportCards);
}

const feeAgingLabels = {
  settled: "Settled", current: "Not yet overdue", overdue_1_30: "1–30 days overdue",
  overdue_31_60: "31–60 days overdue", overdue_61_plus: "61+ days overdue",
};

function managementReportLabel(topic, row, grouping) {
  if (topic === "fees" && grouping === "Payment status") return feeAgingLabels[row.group_key] || row.label;
  if (["Current stage", "Role"].includes(grouping)) return labelFor(row.label);
  return row.label;
}

function monthlyActivityChart(items) {
  const section = element("section");
  const options = choices("Show monthly trend", "series", [
    ["applications_created", "Applications created"],
    ["student_records_created", "Student records created"],
  ]);
  const series = options.querySelector("select");
  const chart = element("div");
  chart.className = "activity-chart";
  const draw = () => {
    const values = items.map(item => item.metrics[series.value]);
    const maximum = Math.max(1, ...values);
    chart.replaceChildren();
    for (const [index, item] of items.entries()) {
      const row = element("div");
      const bar = element("meter");
      bar.max = maximum;
      bar.value = values[index];
      bar.setAttribute("aria-label", item.label + " " + series.selectedOptions[0].textContent);
      row.append(element("span", item.label), bar, element("span", String(values[index])));
      chart.append(row);
    }
  };
  series.addEventListener("change", draw);
  draw();
  section.append(options, chart);
  return section;
}

async function staffReport(report, filters = {}, offset = 0) {
  const path = "/reports/" + report;
  const view = await api(path + "?" + new URLSearchParams({...filters, offset}));
  panel.replaceChildren(element("h3", view.title),
    button("Export CSV", () => downloadStaffFile(path + "/export?" + new URLSearchParams(filters), report + ".csv")));
  if (["mentee-progress", "mentor-alerts"].includes(report)) {
    const form = element("form");
    const label = element("label", "Semester");
    const semester = element("input");
    semester.type = "number";
    semester.min = "1";
    semester.value = filters.semester ?? "";
    label.append(semester);
    const submit = element("button", "Apply filter");
    submit.type = "submit";
    form.append(label, submit);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      try { await staffReport(report, semester.value ? {semester: semester.value} : {}); }
      catch (error) { message.textContent = error.message; }
    });
    panel.append(form);
  }
  const drilldowns = {
    "faculty-allocations": ["View offering", item => staffReport("course-performance", {offering: item.offering_id})],
    "course-performance": ["View students", item => staffReport("course-students", {offering: item.offering_id})],
    "student-batches": ["View batch", item => staffReport("batch-students", {program: item.program_id, semester: item.semester})],
    "batch-students": ["View course history", item => staffReport("student-academics", {student: item.student_id})],
    "course-students": ["Message student", item => staffChatThread(item.chat_contact)],
    "mentor-alerts": ["Student 360", item => mentorProfile(item)],
    "mentee-progress": ["Student 360", item => mentorProfile(item)],
  };
  const drilldown = drilldowns[report];
  if (report === "course-students") {
    panel.append(button("Back to offering", () => staffReport("course-performance", {offering: filters.offering})));
  }
  if (["student-academics", "batch-students"].includes(report)) {
    panel.append(button("All student batches", () => staffReport("student-batches")));
  }
  if (report === "course-performance" && filters.offering) {
    panel.append(button("All offerings", () => staffReport(report)));
  }
  if (["mentee-progress", "mentor-alerts"].includes(report)) {
    panel.append(element("p", "Scores below the institution’s thresholds are flagged for review. Quiz alerts use the best submitted attempt."));
  }
  if (!view.items.length) {
    panel.append(element("p", "No records in this report."));
    return;
  }
  const wrapper = element("div");
  wrapper.className = "analytics-table";
  const table = element("table");
  const header = table.createTHead().insertRow();
  for (const {label} of view.fields) {
    const heading = element("th", label);
    heading.scope = "col";
    header.append(heading);
  }
  if (drilldown) {
    const heading = element("th", "Details");
    heading.scope = "col";
    header.append(heading);
  }
  const body = table.createTBody();
  for (const item of view.items) {
    const row = body.insertRow();
    for (const {key} of view.fields) {
      const value = item[key];
      row.insertCell().textContent = typeof value === "boolean" ? (value ? "Yes" : "No") : value ?? "—";
    }
    if (drilldown) {
      const cell = row.insertCell();
      if (report !== "course-students" || item.chat_contact) cell.append(button(drilldown[0], () => drilldown[1](item)));
    }
  }
  wrapper.append(table);
  panel.append(wrapper, element("p", (offset + 1) + "–" + (offset + view.items.length) + " of " + view.total));
  if (offset > 0) panel.append(button("Previous page", () => staffReport(report, filters, offset - view.page_size)));
  if (offset + view.items.length < view.total) {
    panel.append(button("Next page", () => staffReport(report, filters, offset + view.page_size)));
  }
}

async function managementReport(topic, group = null, selectedLabel = null, offset = 0) {
  const path = "/management/analytics/" + topic;
  const params = new URLSearchParams({offset});
  const exportParams = new URLSearchParams();
  if (group !== null) {
    params.set("group", group);
    exportParams.set("group", group);
  }
  const view = await api(path + "?" + params);
  panel.replaceChildren(element("h3", view.title),
    button("All reports", managementAnalyticsPanel),
    ...[["CSV", "csv"], ["PDF", "pdf"], ["Excel", "xlsx"]].map(([label, format]) =>
      button("Export " + label, () => {
        const query = new URLSearchParams(exportParams);
        query.set("format", format);
        return downloadStaffFile(path + "/export?" + query, "management-" + topic + "." + format);
      })));
  if (group !== null) panel.append(button("Back to breakdown", () => managementReport(topic)),
    element("h4", selectedLabel));
  if (!view.items.length) {
    panel.append(element("p", "No records in this breakdown."));
    return;
  }
  if (topic === "activity") panel.append(monthlyActivityChart(view.items));
  const batchBreakdown = topic === "students" && group !== null;
  const wrapper = element("div");
  wrapper.className = "analytics-table";
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const label of [view.grouping, ...view.fields.map(field => field.label.replace(" (paise)", "")),
    ...(view.drilldown || batchBreakdown ? ["Breakdown"] : [])]) {
    const heading = element("th", label);
    heading.scope = "col";
    head.append(heading);
  }
  const body = table.createTBody();
  for (const item of view.items) {
    const row = body.insertRow();
    const label = managementReportLabel(topic, item, view.grouping);
    const heading = element("th", label);
    heading.scope = "row";
    row.append(heading);
    for (const {key} of view.fields) {
      const value = item.metrics[key];
      row.insertCell().textContent = key.endsWith("_paise") ? reportMoney(value) : value ?? "—";
    }
    if (view.drilldown) {
      row.insertCell().append(button("By " + view.drilldown.toLowerCase(),
        () => managementReport(topic, item.group_key, label)));
    } else if (batchBreakdown) {
      row.insertCell().append(button("View batch", () => staffReport("batch-students",
        {program: group, semester: item.group_key})));
    }
  }
  wrapper.append(table);
  panel.append(wrapper, element("p", (offset + 1) + "–" + (offset + view.items.length) + " of " + view.total));
  if (offset > 0) panel.append(button("Previous page",
    () => managementReport(topic, group, selectedLabel, Math.max(0, offset - 25))));
  if (offset + view.items.length < view.total) panel.append(button("Next page",
    () => managementReport(topic, group, selectedLabel, offset + 25)));
}

async function managementWork() {
  const counters = await api("/management/work");
  panel.replaceChildren(element("h3", "Operations queues"),
    button("Export summary CSV", () => downloadStaffFile("/management/work-summary.csv", "operations-summary.csv")));
  for (const counter of counters) {
    const card = element("article");
    card.append(element("h4", managementQueueLabels[counter.category]), element("p", String(counter.total)),
      button("View queue", () => managementWorkList(counter.category)));
    panel.append(card);
  }
}

async function managementWorkList(category, offset = 0) {
  const {items, total} = await api("/management/work/" + category + "?offset=" + offset);
  panel.replaceChildren(element("h3", managementQueueLabels[category]), button("All queues", managementWork));
  if (category === "approvals") panel.append(button("Open approval workspace", approvalPanel));
  if (category === "admissions") panel.append(button("Open Admissions workspace", () => admissionsPanel("management")));
  if (!items.length) panel.append(element("p", "No records on this page."));
  for (const item of items) {
    const row = element("article");
    row.append(element("h4", category === "payments" ? item.label : item.label.replaceAll("_", " ")),
      element("p", labelFor(item.status) + " · " + new Date(item.updated_at).toLocaleString()));
    panel.append(row);
  }
  if (offset > 0) panel.append(button("Previous page", () => managementWorkList(category, Math.max(0, offset - 25))));
  if (offset + items.length < total) panel.append(button("Next page", () => managementWorkList(category, offset + 25)));
}

async function mentorProfile(student) {
  const data = await api("/mentees/" + student.student_id + "/academic-profile");
  panel.replaceChildren(element("h3", data.name),
    element("p", data.roll_number + " · " + data.program + " · Semester " + data.semester),
    button("Back to mentees", menteesPanel), button("Private follow-ups", () => mentorCases(student)),
    button("Course performance", () => staffReport("mentee-course-history", {student: student.student_id})));
  const summary = element("article");
  summary.append(element("h4", "Academic overview"),
    element("p", data.attendance_percent == null ? "No published attendance." : "Attendance: " + data.attendance_percent + "%"),
    element("p", "Overdue assignments without a submission: " + data.overdue_assignments));
  summary.append(element("p", data.overdue_fee ? "Overdue fees" : "No overdue fees"),
    element("p", "Quizzes below 40%: " + data.low_quizzes),
    element("p", "Published course marks below 40%: " + data.low_marks));
  if (data.attendance_risk) summary.append(element("p", "Attendance is below the institutional threshold."));
  if (data.assignment_risk) summary.append(element("p", "Overdue work meets the configured alert threshold."));
  if (data.latest_result) {
    const row = data.latest_result;
    summary.append(element("p", "Latest published result: " + row.term +
      (row.sgpa == null ? "" : " · SGPA " + row.sgpa)));
  }
  panel.append(summary);
  const courses = element("article");
  courses.append(element("h4", "Published course enrollments"));
  if (!data.courses.length) courses.append(element("p", "No published course enrollments."));
  for (const course of data.courses) courses.append(element("p", course.code + " · " + course.title + " · " + course.term));
  panel.append(courses);
  const results = element("article");
  results.append(element("h4", "Published result history"));
  if (!data.published_results.length) results.append(element("p", "No published results."));
  for (const result of data.published_results) {
    results.append(element("p", [result.term, "Version " + result.version,
      result.sgpa == null ? null : "SGPA " + result.sgpa,
      result.cgpa == null ? null : "CGPA " + result.cgpa, result.promotion_status].filter(Boolean).join(" · ")));
  }
  const followups = element("article");
  followups.append(element("h4", "Guardian follow-ups"));
  for (const item of data.guardian_followups) {
    followups.append(element("p", [item.channel, new Date(item.follow_up_at).toLocaleString(),
      item.resolved_at ? "Resolved" : "Scheduled"].join(" · ")));
  }
  followups.append(form("Schedule guardian follow-up", [
    field("Approved contact channel (phone, email, or meeting)", "channel"),
    field("Institutional authorization reference", "authorization_reference"),
    field("Date and time", "follow_up_at", "datetime-local"),
    field("Private follow-up note", "note", "textarea"),
  ], async (entry) => {
    await api("/mentees/" + student.student_id + "/guardian-followups", "POST", {
      ...entry, id: crypto.randomUUID(), follow_up_at: new Date(entry.follow_up_at).toISOString(),
    });
    await mentorProfile(student);
  }));
  panel.append(results, followups);
}

async function mentorRiskPolicy() {
  const policy = await api("/management/mentor-policy");
  const academic = await api("/academic-alert-policy");
  const threshold = fillField("Overdue assignments needed for an alert (blank disables)", "overdue_threshold",
    policy.overdue_threshold, "number", false);
  panel.replaceChildren(element("h3", "Mentor risk policy"), form("Save risk policy", [threshold], async data => {
    await api("/management/mentor-policy", "PUT", {
      overdue_threshold: data.overdue_threshold === "" ? null : Number(data.overdue_threshold),
    });
    await mentorRiskPolicy();
  }));
  panel.append(form("Save academic thresholds", [
    fillField("Quiz score threshold (%)", "quiz_percent", academic.quiz_percent, "number"),
    fillField("Published marks threshold (%)", "marks_percent", academic.marks_percent, "number"),
  ], async data => {
    await api("/academic-alert-policy", "PUT", {
      quiz_percent: Number(data.quiz_percent), marks_percent: Number(data.marks_percent),
    });
    await mentorRiskPolicy();
  }));
}

async function guardianAuthorizations() {
  const path = "/management/guardian-authorizations/";
  panel.replaceChildren(element("h3", "Guardian authorizations"),
    form("Register authorization", [
      field("Student ID", "student"),
      field("Institutional authorization reference", "reference"),
      field("Approved contact channel (phone, email, or meeting)", "channel"),
      fillField("Authorized address for email only", "email", "", "email", false),
      field("Authorization expiration", "expires_at", "datetime-local"),
    ], async ({student, reference, channel, email, expires_at}) => {
      await api(path + encodeURIComponent(student), "POST", {
        reference, channel, email: email || null, expires_at: new Date(expires_at).toISOString(),
      });
      message.textContent = "Guardian authorization registered.";
    }),
    form("Revoke authorization", [
      field("Student ID", "student"),
      field("Institutional authorization reference", "reference"),
    ], async ({student, reference}) => {
      await api(path + encodeURIComponent(student) + "/revoke", "POST", {reference});
      message.textContent = "Guardian authorization revoked.";
    }));
}

async function facultyDashboard(role) {
  const [courses, reviews, marks] = await Promise.all([
    api("/faculty-dashboard"), api("/assignment-reviews"), api("/marks"),
  ]);
  const waiting = reviews.filter(item => ["Submitted", "Under review"].includes(item.status)).length;
  const marksDue = marks.filter(item => item.mark_state === "draft" && !item.published && !item.locked).length;
  panel.replaceChildren(element("h3", "Faculty dashboard"),
    element("p", marksDue + (marks.length === 350 ? " of the first 350 mark records need entry" : " mark records need entry")),
    element("p", waiting + (reviews.length === 100 ? " in the latest 100 submissions need review" : " submissions need review")),
    button("Assignment reviews", facultyReviewsPanel),
    button("Bulk attendance", attendanceDraftsPanel),
    button("Curriculum", () => curriculumPanel(role)),
    button("Marks and results", () => marksPanel(role)),
    button("Course discussions", discussionPanel));
  if (!courses.length) panel.append(element("p", "No published courses are assigned to this role."));
  for (const course of courses) {
    const card = element("article");
    card.append(element("h4", course.code + " · " + course.title),
      element("p", course.term + " · " + course.enrolled + " enrolled"),
      element("p", course.attendance_due + " class rosters awaiting publication"));
    if (course.next_class) {
      const next = course.next_class;
      card.append(element("p", [next.title, new Date(next.starts_at).toLocaleString(), next.classroom]
        .filter(Boolean).join(" · ")));
    }
    panel.append(card);
  }
}

async function facultyReviewsPanel() {
  const path = "/assignment-reviews";
  const reviews = await api(path);
  panel.replaceChildren(element("h3", "Assignment reviews"));
  if (!reviews.length) panel.append(element("p", "No assignment submissions in your assigned courses."));
  for (const review of reviews) {
    const card = element("article");
    const record = path + "/" + review.receipt_id;
    const extension = review.filename.split(".").pop();
    const filename = /^[a-z0-9]{1,8}$/i.test(extension) ? "submission." + extension : "submission";
    card.append(element("h4", review.title + " · " + review.student),
      element("p", review.status + (review.comment ? " · " + review.comment : "")),
      button("Download submission", () => downloadStaffFile(record + "/file", filename)));
    if (review.score != null) {
      const score = review.maximum_marks == null ? String(review.score) : review.score + "/" + review.maximum_marks;
      card.append(element("p", "Score: " + score));
    }
    if (review.feedback) card.append(element("p", "Feedback: " + review.feedback));
    if (["Submitted", "Under review"].includes(review.status)) {
      const decisions = ["Under review", "Resubmit"];
      if (review.maximum_marks != null) decisions.splice(1, 0, "Graded");
      card.append(form("Save review", [
        choices("Decision", "state", decisions.map(value => [value, value]),
          review.status === "Submitted" ? "Under review" : review.status),
        fillField(review.maximum_marks == null ? "Score unavailable" : "Score (maximum " + review.maximum_marks + ")",
          "score", review.score, "number", false),
        fillField("Feedback", "feedback", review.feedback, "textarea", false),
        fillField("Resubmission deadline", "deadline", "", "datetime-local", false),
      ], async data => {
        await api(record, "POST", {
          state: data.state,
          score: data.state === "Graded" && data.score !== "" ? Number(data.score) : null,
          feedback: data.feedback,
          resubmit_until: data.state === "Resubmit" && data.deadline ? new Date(data.deadline).toISOString() : null,
        });
        await facultyReviewsPanel();
      }));
    }
    panel.append(card);
  }
}

async function attendanceDraftsPanel() {
  const sessions = await api("/attendance-drafts");
  panel.replaceChildren(element("h3", "Bulk attendance"));
  if (!sessions.length) panel.append(element("p", "No attendance drafts are due."));
  for (const session of sessions) {
    const card = element("article");
    card.append(element("h4", session.course + " · " + session.title),
      element("p", new Date(session.starts_at).toLocaleString()),
      button("Open roster", () => attendanceRoster(session.id)));
    panel.append(card);
  }
}

const attendanceChoices = [["", "Choose status"], ["present", "Present"], ["absent", "Absent"],
  ["late", "Late"], ["excused", "Excused"]];

function markPayload(status, credit, remarks) {
  return {status, credit: credit === "" ? null : credit, remarks};
}

async function attendanceRoster(id) {
  const path = "/attendance-drafts/" + id;
  const [session] = await api("/attendance-drafts?session_id=" + encodeURIComponent(id));
  panel.replaceChildren(element("h3", session.title), element("p", session.course),
    button("Back to attendance", attendanceDraftsPanel));
  if (!session.roster.length) {
    panel.append(element("p", "No students are enrolled in this class."));
    return;
  }
  const controls = [];
  const preset = choices("Class status", "preset", attendanceChoices);
  panel.append(preset, button("Apply to first 500 unmarked students", () => {
    const status = preset.querySelector("select").value;
    if (!status) throw new Error("Choose a class status first.");
    for (const row of controls.filter(item => !item.status.value).slice(0, 500)) {
      row.status.value = status;
      row.credit.value = status === "present" ? "1" : status === "absent" ? "0" : "";
    }
  }));
  for (const student of session.roster) {
    const row = element("article");
    const status = choices("Status", "status", attendanceChoices, student.status || "");
    const credit = fillField("Attendance credit (0–1)", "credit", student.credit, "number", false);
    const remarks = fillField("Remarks", "remarks", student.remarks, "text", false);
    const creditInput = credit.querySelector("input");
    creditInput.min = "0";
    creditInput.max = "1";
    creditInput.step = "0.0001";
    const statusInput = status.querySelector("select");
    statusInput.addEventListener("change", () => {
      creditInput.value = statusInput.value === "present" ? "1" : statusInput.value === "absent" ? "0" : "";
    });
    controls.push({student, status: statusInput, credit: creditInput, remarks: remarks.querySelector("input")});
    row.append(element("h4", student.name), status, credit, remarks);
    panel.append(row);
  }
  function pendingMarks() {
    return controls.map(({student, status, credit, remarks}) => {
      const value = markPayload(status.value, credit.value, remarks.value);
      const prior = markPayload(student.status || "", student.credit == null ? "" : String(student.credit),
        student.remarks || "");
      if (value.status === prior.status && Number(value.credit ?? -1) === Number(prior.credit ?? -1) &&
          value.remarks === prior.remarks) return null;
      if (!value.status || !credit.checkValidity()) throw new Error("Check the status and attendance credit for " + student.name + ".");
      return {student_id: student.student_id, ...value};
    }).filter(Boolean);
  }
  panel.append(button("Save draft marks", async () => {
    const marks = pendingMarks();
    if (!marks.length) throw new Error("There are no changed marks to save.");
    if (marks.length > 500) throw new Error("Save up to 500 changed marks per batch.");
    await api(path + "/bulk", "PUT", {marks});
    await attendanceRoster(id);
    message.textContent = "Attendance draft saved.";
  }), button("Publish saved roster", async () => {
    if (pendingMarks().length) throw new Error("Save your draft changes before publishing.");
    await api(path + "/publish", "PUT");
    await attendanceDraftsPanel();
    message.textContent = "Attendance published.";
  }));
}

const staffRecovery = document.querySelector("#staff-recovery");
function showStaffRecoveryLink() {
  staffRecovery.replaceChildren(button("Forgot password?", showStaffRecoveryRequest));
}

function showStaffRecoveryRequest() {
  staffRecovery.replaceChildren(form("Send recovery code", [
    fillField("Institution code", "institution", login.elements.institution.value),
    fillField("Email or staff ID", "identifier", login.elements.identifier.value),
  ], async (data) => {
    const {challenge} = await api("/auth/recovery", "POST", data);
    staffRecovery.replaceChildren(
      element("p", "If this account is eligible, a recovery code has been sent."),
      form("Reset password", [
        field("One-use recovery code", "code"), field("New password", "password", "password"),
      ], async (reset) => {
        await api("/auth/recovery/reset", "POST", {challenge, ...reset});
        showStaffRecoveryLink();
        message.textContent = "Password reset. Sign in with your new password.";
      }),
      button("Back to sign in", showStaffRecoveryLink));
  }), button("Back to sign in", showStaffRecoveryLink));
}

showStaffRecoveryLink();

function staffPasswordPanel() {
  const newPassword = field("New password (at least 12 characters)", "password", "password");
  newPassword.querySelector("input").minLength = 12;
  newPassword.querySelector("input").autocomplete = "new-password";
  const confirmation = field("Confirm new password", "confirmation", "password");
  confirmation.querySelector("input").autocomplete = "new-password";
  const current = field("Current password", "current_password", "password");
  current.querySelector("input").autocomplete = "current-password";
  panel.replaceChildren(element("h3", "Change password"),
    form("Save new password", [current, newPassword, confirmation], async data => {
      if (data.password !== data.confirmation) throw new Error("The new passwords do not match.");
      await api("/auth/password", "PUT", {current_password: data.current_password, password: data.password});
      reset();
      message.textContent = "Password changed. Sign in with your new password.";
    }));
}

async function staffMfaPanel() {
  panel.replaceChildren(element("h3", "Authenticator"), button("Generate setup key", async () => {
    const setup = await api("/auth/mfa/setup", "POST");
    panel.replaceChildren(element("h3", "Set up authenticator"),
      element("p", "Add this key to your authenticator app as a time-based code. The setup key expires in five minutes."),
      element("p", setup.secret),
      form("Confirm authenticator", [
        field("Current password", "password", "password"),
        field("Code from the new authenticator", "new_code"),
        fillField("Recovery code (required when replacing an authenticator)", "current_factor", "", "password", false),
      ], async data => {
        const {recovery_codes} = await api("/auth/mfa/confirm", "POST", {
          ...data, setup_token: setup.setup_token, current_factor: data.current_factor || null,
        });
        const list = element("ul");
        for (const code of recovery_codes) list.append(element("li", code));
        panel.replaceChildren(element("h3", "Save your one-use recovery codes"),
          element("p", "Store these codes somewhere secure. Sign in again after confirming setup."),
          list, button("Return to sign in", reset));
      }));
  }));
}

async function targetedNoticePanel(role) {
  const path = "/targeted-notices";
  const notices = await api(path);
  panel.replaceChildren(element("h3", "Targeted notices"),
    button("Export recent delivery CSV", () => downloadStaffFile(path + "/export", "notice-delivery.csv")));
  const audience = role === "management" ? "program" : role === "mentor" ? "mentees" : "course";
  let options;
  if (role === "management") {
    const [programs, batches, structure] = await Promise.all([
      api("/admissions/programs"), api(path + "/batches"), api("/academic/structure"),
    ]);
    options = [
      ...programs.map(row => [row.id, row.name + " · All semesters"]),
      ...batches.map(row => [row.program_id + ":" + row.semester, row.program + " · Semester " + row.semester]),
      ...structure.departments.map(row => ["department:" + row.id, row.name + " · Department"]),
    ];
  } else if (audience === "course") {
    options = (await api("/faculty-dashboard")).map(row => [row.offering_id, row.title]);
  } else {
    options = [["", "My assigned mentees"]];
  }
  if (options.length) {
    const targets = choices("Audience", "scope_id", options);
    const select = targets.querySelector("select");
    select.multiple = audience !== "mentees";
    select.required = audience !== "mentees";
    panel.append(form("Publish or schedule portal notice", [
      targets, field("Title", "subject"), field("Message", "message", "textarea"), noticeAttachmentField(),
      fillField("Schedule date and time (blank sends now)", "schedule", "", "datetime-local", false),
    ], async data => {
      const selected = Array.from(select.selectedOptions, option => option.value);
      const batch = selected.map(scope => {
        const [id, semester] = scope.split(":");
        const department = id === "department";
        return {id: crypto.randomUUID(), audience_code: department ? "department" : semester ? "batch" : audience,
          scope_id: department ? semester : id || null, semester: !department && semester ? Number(semester) : null, subject: data.subject,
          message: data.message, schedule: data.schedule ? new Date(data.schedule).toISOString() : null};
      });
      const attachment = data.pdf?.size ? (await pdfBody(data.pdf)).attachment : null;
      if (batch.length === 1) await api(path, "POST", {...batch[0], attachment});
      else await api(path + "/bulk", "POST", {notices: batch, attachment});
      await targetedNoticePanel(role);
    }));
  }
  if (!notices.length) panel.append(element("p", "No targeted notices."));
  for (const notice of notices) {
    const card = element("article");
    card.append(element("h4", notice.title),
      element("p", labelFor(notice.audience) + " · " + new Date(notice.published_at).toLocaleString()),
      element("p", notice.recipients + " recipients · " + notice.delivered + " delivered · " + notice.read_count + " read"));
    if (notice.has_attachment) card.append(button("Download notice PDF",
      () => downloadStaffFile("/notices/" + notice.id + "/attachment", "notice-attachment.pdf")));
    panel.append(card);
  }
}

function assessmentLocalDate(value) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

async function staffAssessments() {
  let data;
  try {
    data = await api("/assessments");
  } catch (error) {
    if (error.status !== 403) throw error;
    panel.replaceChildren(element("h3", "Assessment authoring"), element("p", error.message));
    return;
  }
  panel.replaceChildren(element("h3", "Assessment authoring"),
    button("Create assignment", () => staffAssessmentEditor(data.courses, "assignment")),
    button("Create quiz", () => staffAssessmentEditor(data.courses, "quiz")));
  for (const [label, kind, items] of [
    ["Assignments", "assignment", data.authored_assignments], ["Quizzes", "quiz", data.quizzes],
  ]) {
    panel.append(element("h4", label));
    for (const item of items) {
      const card = element("article");
      card.append(element("h4", item.title), element("p", item.published ? "Published" : "Draft"),
        button(item.published ? "Preview" : "Edit draft", () => staffAssessmentEditor(data.courses, kind, item)));
      panel.append(card);
    }
  }
  panel.append(element("h4", "Assignment policies"));
  for (const item of data.assignments) {
    const card = element("article");
    card.append(element("h4", item.title), form("Save assignment policy", [
      fillField("Maximum attempts (blank means unlimited)", "attempt_limit", item.attempt_limit, "number", false),
      fillField("Late deadline", "late_until", assessmentLocalDate(item.late_until), "datetime-local", false),
    ], async data => {
      await api("/assignments/" + item.id + "/policy", "PUT", {
        attempt_limit: data.attempt_limit ? Number(data.attempt_limit) : null,
        late_until: data.late_until ? new Date(data.late_until).toISOString() : null,
      });
      await staffAssessments();
    }));
    panel.append(card);
  }
}

function staffAssessmentEditor(courses, kind, item = null) {
  const quiz = kind === "quiz";
  const id = item?.id ?? crypto.randomUUID();
  const path = (quiz ? "/quizzes/" : "/assignments/") + id;
  panel.replaceChildren(element("h3", item?.published ? "Published " + kind : "Edit " + kind),
    button("Back to assessments", staffAssessments));
  if (item?.published) {
    panel.append(element("h4", item.title), element("p", new Date(item.due_at).toLocaleString()));
    if (quiz) {
      for (const question of item.questions) {
        const choicesList = element("ol");
        for (const choice of question.choices) choicesList.append(element("li", choice));
        panel.append(element("p", question.prompt), choicesList, element("p", "Correct choice: " + question.answer));
      }
    } else panel.append(element("p", item.instructions), element("p", item.maximum_marks + " marks"));
    return;
  }
  const courseOptions = courses.map(course => [course.id, course.title]);
  const inputs = [
    choices("Assigned course", "offering_id", courseOptions, item?.offering_id ?? courseOptions[0][0]),
    fillField("Title", "title", item?.title),
    fillField("Deadline", "due_at", assessmentLocalDate(item?.due_at), "datetime-local"),
  ];
  const questions = element("div");
  const types = choices("Accepted file types", "file_types", [["pdf", "PDF"], ["docx", "Word"], ["zip", "ZIP"]]);
  const fileSelect = types.querySelector("select");
  fileSelect.multiple = true;
  fileSelect.required = true;
  for (const option of fileSelect.options) option.selected = (item?.file_types ?? ["pdf"]).includes(option.value);

  function addQuestion(question) {
    const box = element("fieldset");
    box.append(element("legend", "Quiz question"),
      fillField("Prompt", "prompt", question?.prompt, "textarea"),
      fillField("Choices (one per line)", "choices", question?.choices.join("\n"), "textarea"),
      fillField("Correct choice number", "answer", question?.answer ?? 1, "number"),
      button("Remove question", () => box.remove()));
    questions.append(box);
  }
  if (quiz) {
    inputs.push(fillField("Time limit in minutes", "duration_minutes", item?.duration_minutes ?? 10, "number"),
      fillField("Attempts allowed", "attempt_limit", item?.attempt_limit ?? 2, "number"),
      questions, button("Add question", () => addQuestion()));
    for (const question of item?.questions ?? [null]) addQuestion(question);
  } else {
    inputs.push(fillField("Instructions", "instructions", item?.instructions, "textarea"),
      fillField("Maximum marks", "maximum_marks", item?.maximum_marks, "number"), types);
  }
  panel.append(form("Save draft", inputs, async data => {
    const base = {offering_id: data.offering_id, title: data.title, due_at: new Date(data.due_at).toISOString()};
    if (quiz) {
      if (!questions.children.length) throw new Error("Add at least one question.");
      const items = Array.from(questions.children, box => ({
        prompt: box.querySelector('[name="prompt"]').value,
        choices: box.querySelector('[name="choices"]').value.split(/\r?\n/).map(value => value.trim()).filter(Boolean),
        answer: Number(box.querySelector('[name="answer"]').value),
      }));
      await api(path, "PUT", {...base, questions: items, duration_minutes: Number(data.duration_minutes),
        attempt_limit: Number(data.attempt_limit)});
    } else {
      await api(path + "/draft", "PUT", {...base, instructions: data.instructions,
        maximum_marks: Number(data.maximum_marks), file_types: Array.from(fileSelect.selectedOptions, value => value.value)});
    }
    const latest = await api("/assessments");
    const saved = (quiz ? latest.quizzes : latest.authored_assignments).find(entry => entry.id === id);
    if (saved) staffAssessmentEditor(latest.courses, kind, saved);
    else await staffAssessments();
    message.textContent = "Draft saved.";
  }));
  if (item) panel.append(button("Publish saved " + kind, async () => {
    await api(path + "/publish", "PUT");
    await staffAssessments();
  }));
}

async function staffChatPanel() {
  const {contacts} = await api("/student-chat");
  panel.replaceChildren(element("h3", "Student chat"));
  if (!contacts.length) panel.append(element("p", "No assigned students."));
  for (const contact of contacts) panel.append(button(contact.name, () => staffChatThread(contact.id)));
}

async function staffChatThread(id) {
  const {contact, messages} = await api("/student-chat?contact=" + encodeURIComponent(id));
  panel.replaceChildren(element("h3", contact.name), button("All conversations", staffChatPanel));
  for (const message of messages) {
    const entry = element("article");
    entry.append(element("strong", message.from_student ? contact.name : "You"),
      element("p", message.body), element("p", new Date(message.sent_at).toLocaleString()));
    panel.append(entry);
  }
  const operation = crypto.randomUUID();
  panel.append(form("Send message", [field("Chat message", "body", "textarea")], async ({body}) => {
    await api("/student-chat/" + id, "POST", {id: operation, body});
    await staffChatThread(id);
  }));
}

async function staffTasksPanel(role) {
  const path = "/tasks";
  const tasks = await api(path);
  panel.replaceChildren(element("h3", "Staff tasks"));
  if (role === "management") {
    const assignees = await api(path + "/assignees");
    if (assignees.length) {
      const id = crypto.randomUUID();
      panel.append(form("Assign task", [
        choices("Staff member", "recipient", assignees.map(person => [person.id, person.name])),
        field("Title", "subject"), field("Details", "body", "textarea"),
        fillField("Due date", "deadline", "", "date", false),
      ], async data => {
        await api(path, "POST", {...data, id, deadline: data.deadline || null});
        await staffTasksPanel(role);
      }));
    }
  }
  if (!tasks.length) panel.append(element("p", "No staff tasks."));
  for (const task of tasks) {
    const card = element("article");
    card.append(element("h4", task.title), element("p", task.details),
      element("p", task.assignee + (task.due_on ? " · Due " + task.due_on : "")),
      element("p", task.completed_at ? "Completed" : "Open"));
    if (task.can_complete && !task.completed_at) card.append(button("Mark complete", async () => {
      await api(path + "/" + task.id + "/complete", "PUT");
      await staffTasksPanel(role);
    }));
    panel.append(card);
  }
}

async function teachingFeedbackPanel() {
  const templatePath = "/faculty-templates";
  const [courses, faculty, templates] = await Promise.all([
    api("/teaching-feedback"), api("/faculty-surveys"), api(templatePath),
  ]);
  panel.replaceChildren(element("h3", "Teaching feedback"),
    element("p", "Course ratings appear after at least five students respond."));
  if (faculty.length) {
    const id = crypto.randomUUID();
    panel.append(form("Publish custom faculty survey", [
      choices("Faculty and course", "target", faculty.map(row => [
        row.offering_id + ":" + row.faculty_id, row.faculty + " · " + row.course + " · " + row.term,
      ])),
      field("Survey title", "heading"), field("Rating questions, one per line (up to 8)", "questions", "textarea"),
      field("Last day to respond", "closes", "date"),
    ], async ({target, heading, questions, closes}) => {
      const [offering, instructor] = target.split(":");
      const prompts = questions.split(String.fromCharCode(10)).map(line => line.trim()).filter(Boolean);
      await api(templatePath, "POST", {id, offering, instructor, heading, prompts, closes});
      await teachingFeedbackPanel();
    }));
  }
  for (const survey of templates) {
    const card = element("article");
    card.append(element("h4", survey.title), element("p", survey.faculty + " · " + survey.course),
      element("p", "Closes " + survey.closes_on));
    if (survey.responses === null) card.append(element("p", "Fewer than five responses"));
    else card.append(element("p", survey.responses + " responses"));
    const prompts = element("ul");
    for (const [index, question] of survey.questions.entries()) {
      const average = survey.averages === null ? "" : " · " + Number(survey.averages[index]).toFixed(2) + " / 5";
      prompts.append(element("li", question + average));
    }
    card.append(prompts);
    panel.append(card);
  }
  if (!courses.length) panel.append(element("p", "No published course offerings."));
  for (const course of [...courses, ...faculty]) {
    const card = element("article");
    card.append(element("h4", course.faculty || course.course),
      element("p", course.faculty ? course.course + " · " + course.term : course.term),
      element("p", course.responses === null ? "Fewer than five responses"
        : Number(course.mean_rating).toFixed(2) + " / 5 from " + course.responses + " responses"));
    panel.append(card);
  }
}

setupStaffSso().catch(() => {});

async function hodDepartmentStudents() {
  const rows = await api("/hod/department-students");
  panel.replaceChildren(element("h3", "Department students"));
  if (!rows.length) panel.append(element("p", "No students in your department scope."));
  for (const student of rows) panel.append(element("p", student.student + " · " + student.roll_number + " · " + student.department));
}

async function hodLeaveDelegationPanel() {
  const path = "/management/hod-leave";
  const departments = await api(path);
  panel.replaceChildren(element("h3", "HOD leave delegation"));
  if (!departments.length) panel.append(element("p", "No departments."));
  for (const department of departments) {
    const card = element("article");
    card.append(element("h4", department.name), button(department.enabled ? "Remove delegation" : "Delegate leave decisions", async () => {
      await api(path + "/" + department.id, "PUT", {enabled: !department.enabled});
      await hodLeaveDelegationPanel();
    }));
    panel.append(card);
  }
}

async function admissionCoursePlans(program = null) {
  const programs = await api("/admissions/programs");
  panel.replaceChildren(element("h3", "Admission course plans"));
  if (!programs.length) {
    panel.append(element("p", "No admission programs."));
    return;
  }
  const selected = program || programs[0].id;
  const selector = choices("Program", "program", programs.map(row => [row.id, row.name]), selected);
  panel.append(form("Open program", [selector], data => admissionCoursePlans(data.program)));
  const path = "/admission-programs/" + selected + "/offerings";
  const courses = await api(path);
  if (!courses.length) panel.append(element("p", "No offerings in your department scope."));
  for (const course of courses) {
    const card = element("article");
    card.append(element("h4", course.code + " · " + course.title),
      element("p", course.published ? "Published" : "Draft"),
      element("p", course.enabled ? "Included in new Student enrollment" : "Excluded from new Student enrollment"));
    if (course.published || course.enabled) card.append(button(course.enabled ? "Remove from plan" : "Add to plan", async () => {
      await api(path + "/" + course.offering_id, "PUT", {enabled: !course.enabled});
      await admissionCoursePlans(selected);
    }));
    panel.append(card);
  }
}

async function supportRoutingPanel() {
  const path = "/management/support-routes";
  const {responders, routes} = await api(path);
  panel.replaceChildren(element("h3", "Support routing"));
  if (responders.length) panel.append(form("Add category responder", [
    choices("Category", "category", ["academic", "fees", "hostel", "technical", "certificate"].map(kind => [kind, labelFor(kind)])),
    choices("Responder", "responder", responders.map(row => [row.id, row.name])),
  ], async values => {
    await api(path, "PUT", {...values, enabled: true});
    await supportRoutingPanel();
  }));
  else panel.append(element("p", "Activate a Staff Support role before adding a responder."));
  for (const route of routes) {
    const row = element("article");
    row.append(element("h4", labelFor(route.category)), element("p", route.name),
      button("Remove routing", async () => {
        await api(path, "PUT", {category: route.category, responder: route.assignee_id, enabled: false});
        await supportRoutingPanel();
      }));
    panel.append(row);
  }
}

async function academicStructurePanel(role) {
  const path = "/academic";
  const [{programs, departments}, sections] = await Promise.all([api(path + "/structure"), api(path + "/sections")]);
  panel.replaceChildren(element("h3", role === "management" ? "Academic structure" : "Batch sections"));
  if (!programs.length) panel.append(element("p", role === "management"
    ? "No programs." : "Management must map programs to your assigned departments before creating sections."));
  if (role === "management") {
    for (const program of programs) panel.append(form("Save department", [
      element("h4", program.program),
      choices("Department", "department", [["", "Unassigned"], ...departments.map(row => [row.id, row.name])], program.department_id || ""),
    ], async data => {
      await api(path + "/programs/" + program.program_id + "/department", "PUT", {department: data.department || null});
      await academicStructurePanel(role);
    }));
  } else if (programs.length) {
    const id = crypto.randomUUID();
    panel.append(form("Create section", [
      choices("Program", "program", programs.map(row => [row.program_id, row.program])),
      field("Semester", "term", "number"), field("Section name", "label"),
    ], async data => {
      await api(path + "/sections", "PUT", {...data, id, term: Number(data.term), enabled: true});
      await academicStructurePanel(role);
    }));
  }
  for (const section of sections) {
    const card = element("article");
    card.append(element("h4", section.program + " · Semester " + section.semester + " · " + section.name),
      element("p", section.students + " assigned students · " + (section.active ? "Active" : "Inactive")));
    if (role === "academic_coordinator") card.append(
      button("Manage students", () => academicSectionStudents(section)),
      button(section.active ? "Deactivate section" : "Activate section", async () => {
        await api(path + "/sections", "PUT", {id: section.id, program: section.program_id,
          term: section.semester, label: section.name, enabled: !section.active});
        await academicStructurePanel(role);
      }));
    panel.append(card);
  }
}

async function academicSectionStudents(section) {
  const path = "/academic/sections/" + section.id + "/students";
  const students = await api(path);
  panel.replaceChildren(element("h3", section.name), button("Back to sections", () => academicStructurePanel("academic_coordinator")));
  if (!students.length) panel.append(element("p", "No students in this program and semester."));
  for (const student of students) {
    const card = element("article");
    card.append(element("h4", student.roll_number + " · " + student.name),
      element("p", student.current_section || "No section"));
    if (section.active || student.assigned) card.append(button(student.assigned ? "Remove from section" : "Assign to this section", async () => {
      await api(path + "/" + student.student_id, "PUT", {enabled: !student.assigned});
      await academicSectionStudents(section);
    }));
    panel.append(card);
  }
}

async function feeEmailPanel(role) {
  const path = "/finance/email-reminders";
  const {policy, deliveries} = await api(path);
  panel.replaceChildren(element("h3", "Fee reminder emails"),
    element("p", "Emails require Student consent and a scheduled delivery worker."));
  if (role === "management") panel.append(form("Save email reminder policy", [
    choices("Policy", "enabled", [["true", "Enable"], ["false", "Disable"]], String(policy.enabled)),
    fillField("Minimum days between invoice reminders", "interval_days", policy.interval_days, "number"),
  ], async data => {
    await api(path, "PUT", {enabled: data.enabled === "true", interval_days: Number(data.interval_days)});
    await feeEmailPanel(role);
  }));
  if (!deliveries.length) panel.append(element("p", "No fee reminder emails queued."));
  for (const delivery of deliveries) panel.append(element("p",
    delivery.reference + " · " + delivery.queued_on + " · " +
    (delivery.delivered_at ? "Sent" : delivery.attempts >= 5 ? "Delivery attempts exhausted" : "Queued") +
    " · " + delivery.attempts + " attempts"));
}

async function academicCalendarPanel(role, year = null) {
  const requestedYear = year;
  year = year ?? new Date().getFullYear();
  const path = "/academic/calendar";
  const data = await api(path + "?start=" + year + "-01-01&end=" + year + "-12-31");
  if (requestedYear === null && data.current_year && data.current_year !== year) return academicCalendarPanel(role, data.current_year);
  panel.replaceChildren(element("h3", "Academic calendar"), element("p", "Published dates appear for the selected Student audience after independent Management review."));
  const yearField = fillField("Calendar year", "year", year, "number");
  yearField.querySelector("input").min = 1901; yearField.querySelector("input").max = 9997;
  panel.append(form("Show year", [yearField], async values => academicCalendarPanel(role, Number(values.year))));
  if (data.may_author && (role === "management" || data.programs.length)) {
    panel.append(button("Create calendar draft", () => academicCalendarEditor(role, data.programs, null, year)));
  } else if (!data.programs.length && role === "academic_coordinator") panel.append(element("p", "Management must map a program to your assigned department before you can author its dates."));
  if (!data.events.length) panel.append(element("p", "No calendar records in this year."));
  for (const entry of data.events) {
    const card = element("article");
    const scope = entry.program_id ? (data.programs.find(p => p.program_id === entry.program_id)?.program || "Program") + (entry.semester ? " · Semester " + entry.semester : " · All semesters") : "Institution-wide";
    card.append(element("h4", entry.title), element("p", entry.kind + " · " + entry.starts_on + " to " + entry.ends_on), element("p", scope + " · " + labelFor(entry.status)), element("p", entry.details));
    if (entry.last_reason) card.append(element("p", "Last action: " + entry.last_reason));
    if (entry.may_edit) card.append(button("Edit draft", () => academicCalendarEditor(role, data.programs, entry, year)));
    const options = entry.may_review ? [["publish", "Publish"], ["reject", "Return draft"]]
      : entry.may_review_cancellation ? [["cancel", "Approve cancellation"], ["reject_cancellation", "Keep published"]]
      : entry.may_submit ? [["submit", "Submit for review"]]
      : entry.may_request_cancellation ? [["request_cancellation", "Request cancellation"]] : [];
    if (options.length) card.append(form("Save calendar action", [choices("Action", "action", options), field("Reason", "reason", "textarea")], async values => {
      await api(path + "/" + entry.id + "/actions", "POST", values);
      await academicCalendarPanel(role, year);
    }));
    panel.append(card);
  }
}

function academicCalendarEditor(role, programs, entry, year) {
  const id = entry?.id || crypto.randomUUID();
  const scopes = programs.map(p => [p.program_id, p.program]);
  if (role === "management") scopes.unshift(["", "Institution-wide"]);
  const term = fillField("Semester (blank means all)", "term", entry?.semester, "number", false);
  term.querySelector("input").min = 1; term.querySelector("input").max = 32767;
  panel.replaceChildren(element("h3", "Academic calendar draft"), button("Back to calendar", () => academicCalendarPanel(role, year)));
  panel.append(form("Save calendar draft", [
    choices("Type", "kind", [["academic", "Academic date"], ["holiday", "Holiday"]], entry?.kind || "academic"),
    choices("Audience", "program", scopes, entry?.program_id || scopes[0]?.[0]), term,
    fillField("Title", "title", entry?.title), fillField("Details", "details", entry?.details, "textarea", false),
    fillField("Starts on", "starts_on", entry?.starts_on || year + "-01-01", "date"),
    fillField("Ends on", "ends_on", entry?.ends_on || year + "-01-01", "date"),
  ], async values => {
    await api("/academic/calendar/" + id, "PUT", {...values, program: values.program || null, term: values.term ? Number(values.term) : null});
    await academicCalendarPanel(role, Number(values.starts_on.slice(0, 4)));
  }));
}

async function campusActivitiesPanel(){
  const rows=await api("/activities");
  panel.replaceChildren(element("h3","Events and clubs"));
  panel.append(form("Publish activity",[
    choices("Type","kind",[["event","Event"],["club","Club"],["mentorship","Alumni mentorship campaign"]]),field("Title","title"),field("Description","description"),
    field("Capacity","capacity","number"),field("Registration opens","opens_at","datetime-local"),
    field("Registration closes","closes_at","datetime-local"),field("Starts","starts_at","datetime-local"),field("Ends","ends_at","datetime-local")
  ],async data=>{
    await api("/activities","POST",{id:crypto.randomUUID(),kind:data.kind,title:data.title,description:data.description,
      capacity:Number(data.capacity),opens_at:new Date(data.opens_at).toISOString(),closes_at:new Date(data.closes_at).toISOString(),
      starts_at:new Date(data.starts_at).toISOString(),ends_at:new Date(data.ends_at).toISOString(),published:true,cancelled:false});
    await campusActivitiesPanel();
  }));
  for(const row of rows){
    const card=element("article");
    card.append(element("h4",row.title+" · "+row.id),element("p",labelFor(row.status)));
    if(row.status==="pending"||(row.status==="registered"&&["event","mentorship"].includes(row.kind)))card.append(form("Record decision",[
      choices("Decision","status",row.status==="pending"?[["registered","Approve membership"],["rejected","Reject membership"]]:[["attended","Confirm participation after event ends"]]),field("Reason","reason")
    ],async data=>{await api("/activities/"+row.id+"/decision","PUT",data);await campusActivitiesPanel();}));
    if(row.note)card.append(element("p",row.note));panel.append(card);
  }
}

async function mentorAppointmentsPanel(){
  const rows=await api("/mentor-appointments");
  panel.replaceChildren(element("h3","Mentor appointments"));
  panel.append(form("Publish available time",[field("Starts","starts_at","datetime-local"),field("Ends","ends_at","datetime-local"),field("Location or meeting link","location")],async data=>{
    await api("/mentor-appointments","POST",{id:crypto.randomUUID(),starts_at:new Date(data.starts_at).toISOString(),ends_at:new Date(data.ends_at).toISOString(),location:data.location});
    await mentorAppointmentsPanel();
  }));
  for(const row of rows){const card=element("article");card.append(element("h4",row.reason),element("p",row.status+" · "+row.slot_id));panel.append(card);}
}

async function scholarshipApplicationsPanel(){
  const rows=await api("/scholarships");panel.replaceChildren(element("h3","Student scholarships"));
  panel.append(form("Publish scholarship",[field("Title","title"),field("Eligibility and evidence requirements","requirements"),field("Award amount in paise","amount_paise","number"),field("Application deadline","closes_at","datetime-local")],async data=>{
    await api("/scholarships","POST",{id:crypto.randomUUID(),title:data.title,requirements:data.requirements,amount_paise:Number(data.amount_paise),closes_at:new Date(data.closes_at).toISOString()});await scholarshipApplicationsPanel();
  }));
  for(const row of rows){const card=element("article");card.append(element("h4","Application "+row.id),element("p",row.statement+" · "+row.status));
    if(row.status==="pending")card.append(form("Record Finance review",[choices("Decision","decision",[["propose","Propose award for Management approval"],["reject","Reject application"]]),field("Decision reason","reason")],async data=>{
      await api("/scholarships/"+row.id+"/decision","PUT",{propose:data.decision==="propose",reason:data.reason});await scholarshipApplicationsPanel();
    }));panel.append(card);
  }
}

async function alumniCommunityPanel(){
  const data=await api("/alumni-community");panel.replaceChildren(element("h3","Alumni community review"));
  for(const [kind,rows] of [["profile",data.profiles],["post",data.posts]])for(const row of rows){
    const card=element("article");card.append(element("h4",row.headline||row.kind),element("p",(row.body||row.bio||"")+" · "+row.status));
    if(row.status==="pending")card.append(form("Record review",[choices("Decision","decision",[["approve","Approve"],["reject","Reject"]]),field("Reason","reason")],async value=>{
      await api("/alumni-community/"+(kind==="profile"?row.user_id:row.id)+"/decision","PUT",{profile:kind==="profile",approve:value.decision==="approve",reason:value.reason});await alumniCommunityPanel();
    }));panel.append(card);
  }
}

async function studentRegistrationPanel(){
  const rows=await api("/registration"),catalog=await api("/registration/configuration");panel.replaceChildren(element("h3","Student registration"));
  panel.append(form("Publish registration window",[
    choices("Program","program_id",catalog.programs.map(p=>[p.id,p.name])),choices("Semester","semester_id",catalog.semesters.map(s=>[s.id,s.label])),field("Semester number","semester_number","number"),
    field("Opens","opens_at","datetime-local"),field("Closes","closes_at","datetime-local"),choices("Course","offering_id",catalog.offerings.map(c=>[c.id,c.code+" · "+c.title])),field("Course capacity","capacity","number")
  ],async value=>{
    await api("/registration/windows","POST",{id:crypto.randomUUID(),program_id:value.program_id,semester_id:value.semester_id,semester_number:Number(value.semester_number),
      opens_at:new Date(value.opens_at).toISOString(),closes_at:new Date(value.closes_at).toISOString(),options:[{offering_id:value.offering_id,capacity:Number(value.capacity)}]});
    await studentRegistrationPanel();
  }));
  for(const row of rows){const card=element("article");card.append(element("h4",row.kind+" · "+row.id),element("p",row.reason+" · "+row.status));
    if(row.status==="pending")card.append(form("Record decision",[choices("Decision","decision",[["approve","Approve"],["reject","Reject"]]),field("Reason","reason")],async value=>{
      await api("/registration/"+row.id+"/decision","PUT",{approve:value.decision==="approve",reason:value.reason});await studentRegistrationPanel();
    }));panel.append(card);
  }
}
