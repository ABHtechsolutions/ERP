const login = document.querySelector("#login");
const workspace = document.querySelector("#workspace");
const roles = document.querySelector("#roles");
const dashboard = document.querySelector("#dashboard");
const message = document.querySelector("#message");
const metrics = document.querySelector("#metrics");
let access;
let refresh;

async function api(path, method = "GET", body) {
  const headers = { Accept: "application/json" };
  if (access) headers.Authorization = "Bearer " + access;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch("/api/v1/staff" + path, {
    method, headers, body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 204) return;
  const data = await response.json();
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
