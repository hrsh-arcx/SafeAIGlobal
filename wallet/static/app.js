import { ApiClient, ApiError, SubmissionTracker } from "/client.mjs";
import { formatPaise, parseRupees } from "/money.mjs";

const byId = (id) => document.getElementById(id);
const api = new ApiClient();
const submissions = new SubmissionTracker();
const state = { accounts: [], loaded: false, refreshVersion: 0 };

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.classList.add("icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#icon-${name}`);
  svg.append(use);
  return svg;
}

function notify(title, message, kind = "success") {
  const toast = document.createElement("div");
  toast.className = "notification";
  toast.dataset.kind = kind;
  const symbol = document.createElement("span");
  symbol.className = "notification-symbol";
  symbol.setAttribute("aria-hidden", "true");
  symbol.textContent = kind === "error" ? "!" : "✓";
  const content = document.createElement("div");
  content.className = "notification-content";
  const heading = document.createElement("strong");
  heading.textContent = title;
  const description = document.createElement("p");
  description.textContent = message;
  content.append(heading, description);
  const close = document.createElement("button");
  close.className = "icon-button";
  close.type = "button";
  close.setAttribute(
    "aria-label",
    `Dismiss ${title.toLowerCase()} notification`,
  );
  close.append(icon("close"));
  close.addEventListener("click", () => toast.remove());
  toast.append(symbol, content, close);
  const notifications = byId("notifications");
  while (notifications.children.length >= 3)
    notifications.firstElementChild.remove();
  notifications.append(toast);
  byId("notification-announcer").textContent = `${title}. ${message}`;
  // Errors stay visible until dismissed. Successes remain while being read.
  if (kind === "success") {
    let timer;
    const schedule = () => {
      clearTimeout(timer);
      timer = setTimeout(() => toast.remove(), 8000);
    };
    toast.addEventListener("mouseenter", () => clearTimeout(timer));
    toast.addEventListener("mouseleave", schedule);
    toast.addEventListener("focusin", () => clearTimeout(timer));
    toast.addEventListener("focusout", schedule);
    schedule();
  }
}

function showStatus(type, message, kind = "success") {
  const element = byId(`${type}-status`);
  element.textContent = message;
  element.dataset.kind = kind;
  element.hidden = !message;
}

function showError(type, message, field) {
  showStatus(type, message, "error");
  notify("Please check your request", message, "error");
  if (field) {
    field.setAttribute("aria-invalid", "true");
    field.focus();
  }
}

function setPending(form, pending) {
  form.querySelector("fieldset").disabled = pending;
  form.setAttribute("aria-busy", String(pending));
  const button = form.querySelector('button[type="submit"]');
  button.classList.toggle("is-pending", pending);
  button.textContent = pending ? "Please wait…" : button.dataset.label;
  if (form.id === "create-form") byId("close-create").disabled = pending;
}

function isPending(form) {
  return form.getAttribute("aria-busy") === "true";
}

function populateSelect(id, accounts, placeholder) {
  const select = byId(id);
  const previous = select.value;
  const choices = [
    { id: "", label: placeholder },
    ...accounts.map((account) => ({
      id: account.id,
      label: `${account.name} · ${formatPaise(account.balance_paise)}`,
    })),
  ];
  select.replaceChildren();
  for (const choice of choices) {
    const option = document.createElement("option");
    option.value = choice.id;
    option.textContent = choice.label;
    select.append(option);
  }
  select.value = accounts.some((account) => account.id === previous)
    ? previous
    : accounts[0]?.id || "";
}

function renderRecipients() {
  const source = state.accounts.find(
    (account) => account.id === byId("transfer-from").value,
  );
  populateSelect(
    "transfer-to",
    state.accounts.filter((account) => account.id !== source?.id),
    "Choose a recipient",
  );
  byId("available-balance").textContent =
    state.accounts.length < 2
      ? "Create two accounts to make a transfer."
      : `Available: ${formatPaise(source?.balance_paise || 0)}`;
}

function createAccountRow(account, index) {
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
  id.textContent = account.id.slice(0, 8);
  id.title = account.id;
  detail.append(name, id);
  const balance = document.createElement("span");
  balance.className = "account-balance";
  balance.textContent = formatPaise(account.balance_paise);
  const addFunds = document.createElement("button");
  addFunds.type = "button";
  addFunds.className = "account-add";
  addFunds.setAttribute("aria-label", `Add funds to ${account.name}`);
  addFunds.title = `Add funds to ${account.name}`;
  addFunds.append(icon("plus"));
  addFunds.addEventListener("click", () => {
    selectTab("deposit");
    byId("deposit-account").value = account.id;
    byId("deposit-amount").focus();
  });
  row.append(avatar, detail, balance, addFunds);
  return row;
}

function renderAccountList() {
  const query = byId("account-search").value.trim().toLocaleLowerCase();
  const accounts = state.accounts.filter((account) =>
    `${account.name} ${account.id}`.toLocaleLowerCase().includes(query),
  );
  byId("account-list").replaceChildren(...accounts.map(createAccountRow));
  byId("empty-state").hidden = accounts.length > 0;
  byId("empty-create").hidden = state.accounts.length > 0;
  byId("empty-title").textContent = state.accounts.length
    ? "No matching accounts"
    : "Your first wallet starts here";
  byId("empty-copy").textContent = state.accounts.length
    ? "Try a different name or account ID."
    : "Create an account, add some funds, and make your first transfer.";
  byId("account-list-note").textContent = query
    ? `${accounts.length} of ${state.accounts.length} accounts shown`
    : "Balances update automatically";
}

function renderAccounts() {
  const accounts = state.accounts;
  byId("total-balance").textContent = formatPaise(
    accounts.reduce((sum, account) => sum + BigInt(account.balance_paise), 0n),
  );
  byId("balance-caption").textContent =
    `Across ${accounts.length} ${accounts.length === 1 ? "account" : "accounts"} · INR`;
  for (const id of ["account-count", "list-count", "nav-count"])
    byId(id).textContent = accounts.length;
  byId("funded-count").textContent = accounts.filter(
    (account) => account.balance_paise > 0,
  ).length;
  renderAccountList();
  populateSelect("deposit-account", accounts, "Choose an account");
  populateSelect("transfer-from", accounts, "Choose a source");
  renderRecipients();
  byId("deposit-form").querySelector('button[type="submit"]').disabled =
    !accounts.length;
  byId("transfer-form").querySelector('button[type="submit"]').disabled =
    accounts.length < 2;
}

async function refreshAccounts() {
  const version = ++state.refreshVersion;
  byId("refresh").disabled = true;
  byId("accounts-region").setAttribute("aria-busy", "true");
  try {
    const data = await api.request("/api/accounts");
    if (version !== state.refreshVersion) return false;
    state.accounts = data.accounts;
    state.loaded = true;
    renderAccounts();
    byId("connection-state").dataset.state = "connected";
    byId("connection-label").textContent = "Connected";
    byId("connection-status").hidden = true;
    byId("last-updated").textContent =
      `Updated ${new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" }).format(new Date())}`;
    return true;
  } catch (error) {
    if (version !== state.refreshVersion) return false;
    byId("connection-state").dataset.state = "error";
    byId("connection-label").textContent = "Refresh needed";
    const detail =
      error instanceof ApiError
        ? error.message
        : "The dashboard couldn't display the response. Reload the page and try again.";
    byId("connection-status").textContent =
      `${state.loaded ? "We couldn't refresh your wallets. Displayed balances may be out of date." : "We couldn't load your wallets."} ${detail} Select Refresh to retry.`;
    byId("connection-status").hidden = false;
    byId("last-updated").textContent = "Refresh needed";
    if (!state.loaded) {
      byId("balance-caption").textContent = "Balances unavailable";
      byId("empty-title").textContent = "Your wallets are unavailable";
      byId("empty-copy").textContent =
        "Your data hasn't changed. Select Refresh to reconnect.";
    }
    return false;
  } finally {
    if (version === state.refreshVersion) {
      byId("refresh").disabled = false;
      byId("accounts-region").setAttribute("aria-busy", "false");
    }
  }
}

function openCreateDialog() {
  showStatus("create", "");
  byId("account-name").removeAttribute("aria-invalid");
  byId("create-dialog").showModal();
  byId("account-name").focus();
}

function confirmTransfer(payload) {
  const source = state.accounts.find(
    (account) => account.id === payload.from_account_id,
  );
  const recipient = state.accounts.find(
    (account) => account.id === payload.to_account_id,
  );
  byId("confirm-amount").textContent = formatPaise(payload.amount_paise);
  byId("confirm-from").textContent = source?.name || payload.from_account_id;
  byId("confirm-to").textContent = recipient?.name || payload.to_account_id;
  const dialog = byId("confirm-dialog");
  dialog.returnValue = "cancel";
  return new Promise((resolve) => {
    dialog.addEventListener(
      "close",
      () => resolve(dialog.returnValue === "confirm"),
      { once: true },
    );
    dialog.showModal();
  });
}

byId("create-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (isPending(form)) return;
  const name = byId("account-name").value.trim();
  if (!name) {
    showError(
      "create",
      "Enter a name for your new account.",
      byId("account-name"),
    );
    return;
  }
  setPending(form, true);
  showStatus("create", "Creating your account…", "loading");
  try {
    const account = await api.request("/api/accounts", { body: { name } });
    byId("account-name").value = "";
    byId("create-dialog").close();
    notify(
      "Account created",
      `${account.name} is ready with a balance of ₹0.00.`,
    );
    await refreshAccounts();
    byId("deposit-account").value = account.id;
    selectTab("deposit");
  } catch (error) {
    const message = error.ambiguous
      ? `${error.message} Refresh the accounts before creating another; your account may already exist.`
      : error.message;
    showError("create", message);
  } finally {
    setPending(form, false);
  }
});

for (const type of ["deposit", "transfer"]) {
  byId(`${type}-form`).addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (isPending(form)) return;
    const amountField = byId(`${type}-amount`);
    let payload, path, amount;
    try {
      amount = parseRupees(amountField.value);
      if (type === "deposit") {
        if (!byId("deposit-account").value)
          throw new Error("Create or choose an account first.");
        path = `/api/accounts/${byId("deposit-account").value}/deposits`;
        payload = { amount_paise: amount };
      } else {
        path = "/api/transfers";
        payload = {
          from_account_id: byId("transfer-from").value,
          to_account_id: byId("transfer-to").value,
          amount_paise: amount,
        };
        if (!payload.from_account_id || !payload.to_account_id)
          throw new Error("Choose a source account and a recipient.");
        if (payload.from_account_id === payload.to_account_id)
          throw new Error("Choose two different accounts.");
        const source = state.accounts.find(
          (account) => account.id === payload.from_account_id,
        );
        // An unchanged ambiguous retry must reach the stored server receipt,
        // even if the first request already spent the displayed balance.
        if (
          !submissions.isRetry(type, path, payload) &&
          source &&
          amount > source.balance_paise
        ) {
          throw new Error(
            `Insufficient funds. ${source.name} has ${formatPaise(source.balance_paise)} available. Enter a smaller amount, or refresh if the balance has changed.`,
          );
        }
      }
    } catch (error) {
      showError(type, error.message, amountField);
      return;
    }

    setPending(form, true);
    try {
      if (type === "transfer" && !submissions.isRetry(type, path, payload)) {
        if (!(await confirmTransfer(payload))) return;
      }
      const submission = submissions.prepare(type, path, payload);
      showStatus(
        type,
        submission.isRetry
          ? "Checking your original request…"
          : "Processing your request…",
        "loading",
      );
      await api.request(path, { body: payload, key: submission.key });
      submissions.complete(type);
      amountField.value = "";
      const message =
        type === "deposit"
          ? `${formatPaise(amount)} added to your wallet.`
          : `${formatPaise(amount)} transferred successfully. Both balances have been updated.`;
      showStatus(type, message);
      notify(type === "deposit" ? "Funds added" : "Transfer complete", message);
      await refreshAccounts();
    } catch (error) {
      if (!error.ambiguous) submissions.complete(type);
      const message = error.ambiguous
        ? `${error.message} Submit the unchanged form again to safely check this operation. Changing the account or amount starts a new request.`
        : error.message;
      showError(type, message);
      await refreshAccounts();
    } finally {
      setPending(form, false);
    }
  });
}

function selectTab(type, focus = false) {
  for (const candidate of ["deposit", "transfer"]) {
    const selected = candidate === type;
    byId(`${candidate}-tab`).setAttribute("aria-selected", String(selected));
    byId(`${candidate}-tab`).tabIndex = selected ? 0 : -1;
    byId(`${candidate}-panel`).hidden = !selected;
  }
  if (focus) byId(`${type}-tab`).focus();
}

for (const type of ["deposit", "transfer"]) {
  byId(`${type}-tab`).addEventListener("click", () => selectTab(type));
  byId(`${type}-tab`).addEventListener("keydown", (event) => {
    if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      selectTab(
        event.key === "Home"
          ? "deposit"
          : event.key === "End"
            ? "transfer"
            : type === "deposit"
              ? "transfer"
              : "deposit",
        true,
      );
    }
  });
}

byId("new-account").addEventListener("click", openCreateDialog);
byId("empty-create").addEventListener("click", openCreateDialog);
byId("close-create").addEventListener("click", () =>
  byId("create-dialog").close(),
);
byId("create-dialog").addEventListener("cancel", (event) => {
  if (isPending(byId("create-form"))) event.preventDefault();
});
byId("refresh").addEventListener("click", refreshAccounts);
byId("account-search").addEventListener("input", () => {
  if (state.loaded) renderAccountList();
});
byId("transfer-from").addEventListener("change", renderRecipients);
for (const input of document.querySelectorAll("input"))
  input.addEventListener("input", () => input.removeAttribute("aria-invalid"));
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refreshAccounts();
});
setInterval(() => {
  if (!document.hidden) refreshAccounts();
}, 15000);
refreshAccounts();
