const form = document.querySelector("#applicant");
const action = document.querySelector("#action");
const status = document.querySelector("#result");
const password = form.elements.password;

function update() {
  const claim = ["claim", "staff"].includes(action.value);
  document.querySelector("#password-row").hidden = !claim;
  password.required = claim;
  if (!claim) password.value = "";
}

action.addEventListener("change", update);
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  const button = form.querySelector("button");
  button.disabled = true;
  status.textContent = "";
  try {
    const payload = { token: data.token };
    if (["claim", "staff"].includes(data.action)) payload.password = data.password;
    const id = encodeURIComponent(data.id.trim());
    const path = data.action === "staff" ? "/api/v1/staff-invitations/" + id + "/claim"
      : "/api/v1/admissions/" + id + "/" + data.action;
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error("Check the application ID, code and password, or contact Admissions.");
    if (data.action === "status") {
      const current = await response.json();
      const stage = current.stage.replaceAll("_", " ");
      status.textContent = "Application status: " + stage + ". Updated " + new Date(current.updated_at).toLocaleString() + ".";
      if (current.interview_starts_at) status.textContent += " Interview: " +
        new Date(current.interview_starts_at).toLocaleString() + " · " + current.interview_location;
      return;
    }
    status.textContent = data.action === "claim"
      ? "Account activated. Sign in to the Student Portal."
      : data.action === "staff" ? "Password set. An administrator must activate your Staff account."
      : "Offer accepted. Admissions will provide the next steps.";
    form.reset();
    update();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
update();

const inquiryPrograms = document.querySelector("#inquiry-programs");
const inquiry = document.querySelector("#inquiry");
const inquiryResult = document.querySelector("#inquiry-result");
let intakePath;

inquiryPrograms.addEventListener("submit", async event => {
  event.preventDefault();
  inquiry.hidden = true;
  const button = inquiryPrograms.querySelector("button");
  button.disabled = true;
  inquiryResult.textContent = "";
  try {
    intakePath = "/api/v1/public/admissions/" + encodeURIComponent(inquiryPrograms.elements.institution.value.trim());
    const response = await fetch(intakePath + "/programs");
    if (!response.ok) throw new Error("Programs are unavailable.");
    const programs = await response.json();
    inquiry.elements.program_id.replaceChildren(...programs.map(program => new Option(program.name, program.id)));
    inquiry.hidden = programs.length === 0;
    if (inquiry.hidden) inquiryResult.textContent = "No programs currently accept online inquiries for this institution.";
  } catch (error) {
    inquiryResult.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

inquiry.addEventListener("submit", async event => {
  event.preventDefault();
  const payload = {...Object.fromEntries(new FormData(inquiry)), id: crypto.randomUUID()};
  const button = inquiry.querySelector("button");
  button.disabled = true;
  inquiryResult.textContent = "";
  try {
    const response = await fetch(intakePath + "/inquiries", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
    });
    if (response.status === 429) throw new Error("Please try again later.");
    if (!response.ok) throw new Error("This program could not receive your inquiry.");
    inquiry.reset();
    inquiryResult.textContent = "Inquiry received. Admissions can follow up using the email you entered.";
  } catch (error) {
    inquiryResult.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
