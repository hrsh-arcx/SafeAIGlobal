import { parseRupees, formatPaise } from "/money.mjs";

const $ = (id) => document.getElementById(id);
const state = { accounts: [], loaded: false, refreshVersion: 0 };
// Keep an ambiguous submission's key while this page stays open. A new payload
// gets a fresh key; a confirmed success or refusal ends the submission.
const submissions = new Map();

class APIError extends Error {
  constructor(message, ambiguous = false) {
    super(message);
    this.ambiguous = ambiguous;
  }
}

async function api(path, body, key) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json", ...(key ? { "Idempotency-Key": key } : {}) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: controller.signal,
    });
    const data = await response.json();
    if (!response.ok) throw new APIError(data.error?.message || "The request could not be completed.", response.status >= 500);
    return data;
  } catch (error) {
    if (error instanceof APIError) throw error;
    throw new APIError("We couldn't confirm the response. Check your connection.", true);
  } finally {
    clearTimeout(timeout);
  }
}

function status(id, message, kind = "success") {
  $(id).textContent = message;
  $(id).dataset.kind = kind;
}

function populateSelect(id, accounts, placeholder) {
  const select = $(id);
  const previous = select.value;
  select.replaceChildren(new Option(placeholder, ""));
  for (const account of accounts) {
    select.add(new Option(`${account.name} · ${formatPaise(account.balance_paise)}`, account.id));
  }
  select.value = accounts.some((account) => account.id === previous) ? previous : (accounts[0]?.id || "");
}

function renderRecipients() {
  const source = state.accounts.find((account) => account.id === $("transfer-from").value);
  populateSelect("transfer-to", state.accounts.filter((account) => account.id !== source?.id), "Choose a recipient");
  $("available-balance").textContent = state.accounts.length < 2
    ? "Create two accounts to make a transfer."
    : `Available to transfer: ${formatPaise(source?.balance_paise || 0)}`;
}

function renderAccounts() {
  const accounts = state.accounts;
  $("total-balance").textContent = formatPaise(accounts.reduce((sum, account) => sum + BigInt(account.balance_paise), 0n));
  $("account-count").textContent = `Across ${accounts.length} ${accounts.length === 1 ? "account" : "accounts"}`;
  $("empty-state").hidden = accounts.length > 0;
  $("empty-title").textContent = "Your first wallet starts here";
  $("empty-copy").textContent = "Create an account below, then add a little to get things moving.";
  $("account-list").replaceChildren();
  accounts.forEach((account, index) => {
    const row = document.createElement("li");
    row.className = "account-row";
    const avatar = document.createElement("span");
    avatar.className = "avatar";
    avatar.dataset.tone = String(index % 3);
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = Array.from(account.name)[0].toLocaleUpperCase();
    const detail = document.createElement("div");
    detail.className = "account-detail";
    const name = document.createElement("p");
    name.className = "account-name";
    name.textContent = account.name;
    const id = document.createElement("p");
    id.className = "account-id";
    id.textContent = `ID ${account.id.slice(0, 8)}`;
    id.title = account.id;
    detail.append(name, id);
    const balance = document.createElement("span");
    balance.className = "account-balance";
    balance.textContent = formatPaise(account.balance_paise);
    row.append(avatar, detail, balance);
    $("account-list").append(row);
  });
  populateSelect("deposit-account", accounts, "Choose an account");
  populateSelect("transfer-from", accounts, "Choose a source");
  renderRecipients();
  $("deposit-form").querySelector("button").disabled = !accounts.length;
  $("transfer-form").querySelector("button").disabled = accounts.length < 2;
}

async function refreshAccounts() {
  const version = ++state.refreshVersion;
  $("refresh").disabled = true;
  $("accounts-region").setAttribute("aria-busy", "true");
  try {
    const data = await api("/api/accounts");
    if (version !== state.refreshVersion) return;
    state.accounts = data.accounts;
    state.loaded = true;
    renderAccounts();
    $("connection-status").textContent = "";
  } catch {
    if (version !== state.refreshVersion) return;
    $("connection-status").textContent = "Couldn't refresh balances. Check the server is running, then select Refresh.";
    if (!state.loaded) {
      $("empty-title").textContent = "Your wallets are unavailable";
      $("empty-copy").textContent = "Select Refresh to try loading your accounts again.";
      $("account-count").textContent = "Balances unavailable";
    }
  } finally {
    if (version === state.refreshVersion) {
      $("refresh").disabled = false;
      $("accounts-region").setAttribute("aria-busy", "false");
    }
  }
}

function setPending(form, pending) {
  form.querySelector("fieldset").disabled = pending;
  const button = form.querySelector('button[type="submit"]');
  button.classList.toggle("is-pending", pending);
  button.replaceChildren(document.createTextNode(pending ? "Working…" : button.dataset.label));
  form.setAttribute("aria-busy", String(pending));
}

$("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (form.getAttribute("aria-busy") === "true") return;
  const name = $("account-name").value.trim();
  if (!name) { status("create-status", "Enter a name for your account.", "error"); return; }
  setPending(form, true);
  status("create-status", "Creating your account…");
  try {
    const account = await api("/api/accounts", { name });
    $("account-name").value = "";
    status("create-status", `${account.name} is ready. Add funds to get started.`);
    await refreshAccounts();
    $("deposit-account").value = account.id;
  } catch (error) {
    status("create-status", error.ambiguous ? `${error.message} Refresh the account list before creating another; the account may already exist.` : error.message, "error");
  } finally {
    setPending(form, false);
  }
});

for (const type of ["deposit", "transfer"]) {
  $(`${type}-form`).addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (form.getAttribute("aria-busy") === "true") return;
    let payload, path, amount;
    try {
      amount = parseRupees($(`${type}-amount`).value);
      if (type === "deposit") {
        if (!$("deposit-account").value) throw new Error("Choose an account first.");
        path = `/api/accounts/${$("deposit-account").value}/deposits`;
        payload = { amount_paise: amount };
      } else {
        payload = { from_account_id: $("transfer-from").value, to_account_id: $("transfer-to").value, amount_paise: amount };
        path = "/api/transfers";
        if (!payload.from_account_id || !payload.to_account_id) throw new Error("Choose a source and a recipient.");
        if (payload.from_account_id === payload.to_account_id) throw new Error("Choose two different accounts.");
      }
      const fingerprint = JSON.stringify({ path, payload });
      const previous = submissions.get(type);
      const isRetry = previous?.fingerprint === fingerprint;
      // An ambiguous transfer might have spent the displayed funds already.
      // Its unchanged retry must reach the server to replay the original receipt.
      if (type === "transfer" && !isRetry) {
        const source = state.accounts.find((account) => account.id === payload.from_account_id);
        if (source && amount > source.balance_paise) throw new Error(`Insufficient funds. ${source.name} has ${formatPaise(source.balance_paise)} available. Refresh if the balance has changed.`);
      }
      const key = isRetry ? previous.key : crypto.randomUUID();
      submissions.set(type, { fingerprint, key });
      setPending(form, true);
      status(`${type}-status`, isRetry ? "Checking your original request…" : "Processing…");
      try {
        await api(path, payload, key);
        submissions.delete(type);
        $(`${type}-amount`).value = "";
        status(`${type}-status`, type === "deposit" ? `${formatPaise(amount)} added. All set.` : `${formatPaise(amount)} transferred successfully.`);
        await refreshAccounts();
      } catch (error) {
        if (!error.ambiguous) submissions.delete(type);
        status(`${type}-status`, error.ambiguous ? `${error.message} Submit this unchanged form again to safely retry. Editing starts a new request.` : error.message, "error");
        await refreshAccounts();
      } finally {
        setPending(form, false);
      }
    } catch (error) {
      status(`${type}-status`, error.message, "error");
    }
  });
}

function selectTab(type, focus = false) {
  for (const candidate of ["deposit", "transfer"]) {
    const selected = candidate === type;
    $(`${candidate}-tab`).setAttribute("aria-selected", String(selected));
    $(`${candidate}-tab`).tabIndex = selected ? 0 : -1;
    $(`${candidate}-panel`).hidden = !selected;
  }
  if (focus) $(`${type}-tab`).focus();
}

for (const type of ["deposit", "transfer"]) {
  $(`${type}-tab`).addEventListener("click", () => selectTab(type));
  $(`${type}-tab`).addEventListener("keydown", (event) => {
    if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      selectTab(event.key === "Home" ? "deposit" : event.key === "End" ? "transfer" : type === "deposit" ? "transfer" : "deposit", true);
    }
  });
}
$("refresh").addEventListener("click", refreshAccounts);
$("transfer-from").addEventListener("change", renderRecipients);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshAccounts(); });
setInterval(() => { if (!document.hidden) refreshAccounts(); }, 15000);
refreshAccounts();
