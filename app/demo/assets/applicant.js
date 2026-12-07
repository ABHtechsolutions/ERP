const form = document.querySelector("#applicant");
const action = document.querySelector("#action");
const status = document.querySelector("#result");
const password = form.elements.password;

function update() {
  const claim = action.value !== "accept";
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
    if (data.action !== "accept") payload.password = data.password;
    const id = encodeURIComponent(data.id.trim());
    const path = data.action === "staff" ? "/api/v1/staff-invitations/" + id + "/claim"
      : "/api/v1/admissions/" + id + "/" + data.action;
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error("Check the application ID, code and password, or contact Admissions.");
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
