// The journeys and screens checked by scripts/smoke.ts. Flows run in order and share one session.
import assert from "node:assert/strict";
import type { Browser } from "./browser.ts";
import { simplePdf } from "../src/lib/domain/pdf.ts";

type Flow = (b: Browser, log: () => string) => Promise<void>;
const PASSWORD = "Demo@12345";
const pdf = () => simplePdf(["Smoke test upload"]);

async function signIn(b: Browser, password = PASSWORD) {
  await b.goto("/login");
  await b.fill("College ID", "SC23CS041");
  await b.fill("Password", password);
  await b.click("Sign in");
}
const status = (b: Browser, url: string) => b.evaluate<number>(`fetch(${JSON.stringify(url)}).then(r => r.status)`);

export const phase1: [string, Flow][] = [
  ["signed-out visitors are sent to sign in", async (b) => {
    await b.goto("/assignments");
    await b.at("/login");
    assert.equal(await status(b, "/api/files/document/doc-marks"), 200, "fetch follows the redirect to the login page");
    assert.match(await b.evaluate<string>("fetch('/api/files/document/doc-marks').then(r => r.url)"), /\/login$/);
  }],
  ["wrong password is rejected, right password signs in", async (b) => {
    await signIn(b, "wrong-pass1");
    await b.has("College ID or password is incorrect.");
    const type = "document.querySelector('input[autocomplete=current-password]').type";
    assert.equal(await b.evaluate<string>(type), "password");
    await b.evaluate("document.querySelector('button[aria-label=\"Show password\"]').click()");
    await b.waitFor(`${type} === "text"`, "the password to be shown");
    await signIn(b);
    await b.at("/");
    await b.has("DBMS Unit 3: Normalisation");
    await b.has("Database Systems is at 72%");
  }],
  ["pixel buddy: next tip types out a new line from real records", async (b) => {
    await b.goto("/");
    await b.has("tip 1 of");
    const first = await b.evaluate<string>("document.querySelector('[aria-label=\"Pip, study buddy\"] p.sr-only').textContent");
    await b.click("Next tip");
    await b.has("tip 2 of");
    await b.waitFor("document.querySelector('[aria-label=\"Pip, study buddy\"] p[aria-hidden]').textContent.length > 20", "the new tip to type out");
    const second = await b.evaluate<string>("document.querySelector('[aria-label=\"Pip, study buddy\"] p.sr-only').textContent");
    assert.notEqual(first, second);
    assert.match(first, /DBMS Unit 3: Normalisation/);
    assert.match(second, /Database Systems is at 72%/);
  }],
  ["navigation: account menu opens and closes; the More pages fold into groups", async (b) => {
    await b.viewport(1440, 900);
    await b.goto("/");
    assert.equal(await b.evaluate<boolean>("!document.getElementById('account-menu')"), true);
    await b.evaluate("document.querySelector('button[aria-controls=\"account-menu\"]').click()");
    await b.has("View profile");
    await b.has("Log out");
    await b.evaluate("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))");
    await b.waitFor("!document.getElementById('account-menu')", "the menu to close");
    await b.goto("/more");
    assert.equal(await b.evaluate<boolean>("![...document.querySelectorAll('aside a')].some((a) => a.textContent.includes('Scholarships'))"), true, "groups start folded");
    await b.evaluate("[...document.querySelectorAll('aside button[aria-expanded]')].find((x) => x.textContent.includes('Services')).click()");
    await b.waitFor("[...document.querySelectorAll('aside a')].some((a) => a.textContent.includes('Scholarships'))", "the group to open");
  }],
  ["assignment: empty, fake and real PDF, receipt, resubmit", async (b) => {
    await b.goto("/assignments/a-dbms3");
    await b.click("Submit assignment");
    await b.has("Choose a file.");
    await b.chooseFile("fake.pdf", "this is not a pdf");
    await b.click("Submit assignment");
    await b.has("That file is not a real PDF file.");
    await b.chooseFile("work.pdf", pdf());
    await b.click("Submit assignment");
    await b.has("Submission receipt");
    await b.has("SC-SUB-");
    await b.chooseFile("work-v2.pdf", pdf());
    await b.click("Submit new version");
    await b.has("Earlier versions");
    const href = await b.evaluate<string>("document.querySelector('a[href^=\"/api/files/submission/\"]').getAttribute('href')");
    assert.equal(await status(b, href), 200);
  }],
  ["a 3 MB upload gets through the size limits", async (b) => {
    await b.goto("/assignments/a-cn3");
    await b.chooseFile("big.pdf", Buffer.concat([pdf(), Buffer.alloc(3 * 1024 * 1024, 32)]));
    await b.click("Submit assignment");
    await b.has("Submission receipt");
  }],
  ["another student's files are not reachable", async (b) => {
    assert.equal(await status(b, "/api/files/document/doc-marks"), 200);
    assert.equal(await status(b, "/api/files/document/doc-arjun"), 404);
    // A course this student is not enrolled in. Pages stream, so check what is shown rather than the status code.
    await b.goto("/academics/courses/ai");
    await b.has("Page not found");
    assert.ok(!(await b.evaluate<string>("document.documentElement.outerHTML")).includes("Artificial Intelligence"), "other course leaked into the page");
  }],
  ["course progress, attendance correction, profile, notifications, search", async (b) => {
    await b.goto("/academics/courses/dbms");
    await b.click("Mark as done");
    await b.has("3 of 6 items done");
    await b.goto("/academics/attendance");
    await b.click("Request a correction");
    await b.fill("Class marked absent", "#first");
    await b.fill("Reason", "I attended; my name was missed.");
    await b.click("Request correction");
    await b.has("Waiting for faculty");
    await b.goto("/more/profile");
    await b.fill("Phone", "12");
    await b.click("Save contact details");
    await b.has("Enter a phone number with at least 10 digits.");
    await b.fill("Phone", "9876543210");
    await b.click("Save contact details");
    await b.has("Contact details saved.");
    await b.goto("/notifications");
    await b.click("Mark all as read");
    await b.waitFor("!document.body.innerText.includes('Unread')", "unread labels to clear");
    await b.goto("/search?q=normal");
    await b.has("Normalisation test".slice(0, 6));
  }],
  ["password reset by link, then sign in with the new password", async (b, log) => {
    await b.goto("/more");
    await b.click("Sign out");
    await b.at("/login");
    await b.goto("/forgot-password");
    await b.fill("College ID", "SC23CS041");
    await b.click("Send reset link");
    await b.has("a reset link has been sent");
    const link = /(http:\/\/localhost:\d+)(\/reset-password\?token=[\w-]+)/.exec(log());
    assert.ok(link, "reset link was printed");
    await b.goto(link[2]);
    await b.fill("New password", "Changed@123");
    await b.fill("Repeat new password", "Changed@123");
    await b.click("Set new password");
    await b.at("/login");
    await signIn(b, PASSWORD);
    await b.has("College ID or password is incorrect.");
    await signIn(b, "Changed@123");
    await b.at("/");
  }],
];

export const phase2: [string, Flow][] = [
  ["fees: failed payment, then successful payment and receipt", async (b) => {
    await b.goto("/fees");
    await b.click("Pay all dues");
    await b.has("Simulated test gateway");
    await b.click("Simulate failed payment");
    await b.has("Nothing was charged");
    await b.click("Simulate successful payment");
    await b.has("Test receipt");
    await b.has("SC-RCT-");
    await b.goto("/fees");
    await b.has("Nothing to pay");
    await b.click("Request a refund");
    await b.fill("Payment", "#first");
    await b.fill("Reason", "Paid by mistake, please refund.");
    await b.click("Request refund");
    await b.has("Under review");
  }],
  ["quiz: take a test and get a server-side score; answers stay hidden", async (b) => {
    await b.goto("/academics/quizzes");
    // The list is in opening order: the practice quiz first, then the open test.
    await b.click("Start", 1);
    await b.has("Time left");
    assert.ok(!(await b.evaluate<string>("document.documentElement.outerHTML")).includes("removes partial dependency on a composite key"), "explanation leaked during test");
    for (const [question, option] of ["2NF", "3NF", "Atomic values"].entries())
      await b.evaluate(`[...document.querySelectorAll('fieldset')[${question}].querySelectorAll('label')].find(l => l.textContent.trim() === ${JSON.stringify(option)}).click()`);
    await b.click("Submit answers");
    await b.has("Score: 3 of 3");
    await b.has("Correct answers appear after the test closes.");
  }],
  ["exams: register for supplementary, hall ticket lists paid exams only", async (b) => {
    await b.goto("/academics/exams");
    await b.click("Register", 2);
    await b.has("Registered · Fee due");
    await b.goto("/academics/exams/hall-ticket");
    await b.has("Database Systems");
    await b.has("left off");
  }],
  ["registration, request, document upload and scholarship", async (b) => {
    await b.goto("/academics/registration");
    await b.click("Choose an elective");
    await b.fill("Elective", "#first");
    await b.click("Choose elective");
    await b.has("Waiting for approval");
    await b.goto("/more/requests");
    await b.fill("Request type", "Leave");
    await b.fill("Details", "Family function at home.");
    await b.click("Send request");
    await b.has("give a start date and an end date");
    await b.fill("From (leave only)", "2027-01-05");
    await b.fill("To (leave only)", "2027-01-06");
    await b.click("Send request");
    await b.has("In progress");
    await b.goto("/more/documents");
    await b.fill("Document type", "Résumé");
    await b.chooseFile("resume.pdf", pdf());
    await b.click("Upload document");
    await b.has("resume.pdf");
    await b.goto("/more/scholarships");
    await b.click("Apply");
    await b.fill("Supporting document", "#first");
    await b.fill("Statement", "I would like to be considered for this.");
    await b.click("Apply", 1);
    await b.has("Applied · under review");
  }],
  ["message, discussion, meeting and help ticket", async (b) => {
    await b.goto("/more/messages/c-mentor");
    await b.fill("Message", "I can meet on Monday.");
    await b.click("Send message");
    await b.has("You ·");
    await b.goto("/more/discussions");
    await b.click("Ask a question");
    await b.fill("Course", "#first");
    await b.fill("Title", "Smoke test question");
    await b.fill("Question", "Is this posted correctly?");
    await b.click("Post question");
    await b.has("No replies yet");
    await b.fill("Reply", "Yes it is.");
    await b.click("Post reply");
    await b.has("Yes it is.");
    await b.goto("/more/meetings");
    await b.fill("Time", "#first");
    await b.fill("What do you want to discuss?", "Attendance");
    await b.click("Book meeting");
    await b.has("Booked");
    await b.goto("/more/help");
    await b.click("Raise a ticket");
    await b.fill("Category", "Technical");
    await b.fill("Subject", "Smoke ticket");
    await b.fill("What happened?", "Testing the ticket form.");
    await b.click("Send ticket");
    await b.has("Smoke ticket");
    await b.has("Reporting is not available in this portal yet");
  }],
];

export const phase3: [string, Flow][] = [
  ["library: renew, reserve and search", async (b) => {
    await b.goto("/more/library");
    await b.has("Overdue since");
    await b.click("Renew");
    await b.has("Renewed 1 of 2 times");
    await b.click("Reserve");
    await b.has("Cancel reservation");
    await b.goto("/more/library?q=sommerville");
    await b.has("Software Engineering");
  }],
  ["hostel outpass and maintenance, transport position", async (b) => {
    await b.goto("/more/hostel");
    await b.click("Request an outpass");
    await b.fill("Leaving", "2027-01-05T16:00");
    await b.fill("Returning", "2027-01-04T18:00");
    await b.fill("Destination", "Home");
    await b.fill("Reason", "Weekend visit home.");
    await b.click("Request outpass");
    await b.has("return must be after it");
    await b.fill("Returning", "2027-01-07T18:00");
    await b.click("Request outpass");
    await b.has("Waiting for warden");
    await b.click("Report a problem");
    await b.fill("Category", "Plumbing");
    await b.fill("Describe the problem", "Tap is leaking.");
    await b.click("Report problem");
    await b.has("Tap is leaking.");
    await b.goto("/more/transport");
    await b.has("Worked out from the timetable, not from GPS.");
  }],
  ["placements: apply and accept an offer", async (b) => {
    await b.goto("/more/placements");
    await b.click("Apply");
    await b.has("Applied");
    await b.evaluate("window.confirm = () => true");
    await b.click("Accept");
    await b.has("Offer accepted.");
  }],
  ["events, clubs, feedback and mentor request", async (b) => {
    await b.goto("/more/campus");
    await b.click("Register");
    await b.has("Cancel registration");
    await b.click("Ask to join");
    await b.has("Request sent");
    const award = await b.evaluate<string>("document.querySelector('a[href^=\"/api/files/award/\"]').getAttribute('href')");
    assert.equal(await status(b, award), 200);
    await b.goto("/more/feedback");
    await b.click("Answer");
    await b.fill("Pace of teaching", "4");
    await b.fill("Clarity of explanations", "5");
    await b.click("Send feedback");
    await b.has("Answered");
    await b.goto("/more/alumni");
    await b.click("Contact a mentor");
    await b.fill("Alumni mentor", "#first");
    await b.fill("Message", "I would like career advice.");
    await b.click("Send request");
    await b.has("Request sent");
  }],
  ["sign out ends the session", async (b) => {
    await b.goto("/more");
    await b.click("Sign out");
    await b.at("/login");
    await b.goto("/fees");
    await b.at("/login");
    await signIn(b, "Changed@123");
    await b.at("/");
  }],
];

export const flows: [string, Flow][] = [...phase1, ...phase2, ...phase3];

export const routes = [
  "/login", "/forgot-password", "/reset-password",
  "/", "/search", "/notifications", "/assignments", "/assignments?tab=submitted", "/assignments?tab=graded", "/assignments/a-dbms3", "/assignments/a-dbms2",
  "/academics", "/academics/timetable", "/academics/timetable?view=week", "/academics/courses", "/academics/courses/dbms", "/academics/attendance",
  "/academics/results", "/academics/notices", "/academics/calendar",
  "/more", "/more/profile", "/more/id-card", "/more/settings",
  "/academics/quizzes", "/academics/exams", "/academics/exams/hall-ticket", "/academics/registration", "/fees", "/fees/receipts/pay-seed",
  "/more/scholarships", "/more/requests", "/more/documents", "/more/messages", "/more/messages/c-mentor", "/more/discussions", "/more/discussions/post-1",
  "/more/meetings", "/more/help",
  "/more/library", "/more/hostel", "/more/transport", "/more/placements", "/more/placements/resume", "/more/campus", "/more/feedback",
  "/more/alumni", "/more/alumni/transcript",
];
