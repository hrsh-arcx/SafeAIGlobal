import test from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { Window } from "happy-dom";
import { formatPaise, parseRupees } from "../wallet/static/money.mjs";

const html = await readFile(
  new URL("../wallet/static/index.html", import.meta.url),
  "utf8",
);
const clientScript = (
  await readFile(
    new URL("../wallet/static/client.mjs", import.meta.url),
    "utf8",
  )
).replace(/^export /gm, "");
const script = (
  await readFile(new URL("../wallet/static/app.js", import.meta.url), "utf8")
).replace(/^import .+ from ["'][^"']+["'];\r?$/gm, "");

async function eventually(assertion) {
  for (let attempt = 0; attempt < 50; attempt++) {
    try {
      assertion();
      return;
    } catch (error) {
      if (attempt === 49) throw error;
      await new Promise((resolve) => setTimeout(resolve, 5));
    }
  }
}

async function dashboard(t, fetcher) {
  const window = new Window({
    url: "http://wallet.test",
    settings: {
      enableJavaScriptEvaluation: true,
      disableJavaScriptFileLoading: true,
      // Only checked-in application code is evaluated by this test harness.
      suppressInsecureJavaScriptEnvironmentWarning: true,
    },
  });
  t.after(async () => {
    await window.happyDOM.abort();
    window.close();
  });
  window.document.write(html);
  // Exercise the actual default client in the window context, including the
  // native fetch receiver requirement. No real browser connection is needed.
  window.testFetch = fetcher;
  window.eval(`globalThis.fetch = function (...args) {
    if (this !== globalThis) throw new TypeError("Illegal invocation");
    return globalThis.testFetch(...args);
  };`);
  window.eval(
    `${clientScript}\nObject.assign(globalThis, { ApiClient, ApiError, SubmissionTracker });`,
  );
  window.formatPaise = formatPaise;
  window.parseRupees = parseRupees;
  window.eval(script);
  await eventually(() =>
    assert.equal(
      window.document
        .getElementById("accounts-region")
        .getAttribute("aria-busy"),
      "false",
    ),
  );
  const element = (id) => window.document.getElementById(id);
  const submit = (id) =>
    element(id).dispatchEvent(
      new window.Event("submit", { bubbles: true, cancelable: true }),
    );
  return { window, element, submit };
}

const accounts = [
  { id: "asha", name: "Asha", balance_paise: 50000 },
  { id: "ravi", name: "Ravi", balance_paise: 0 },
];
const response = (body, status = 200) =>
  new Response(JSON.stringify(body), { status });

test("dashboard renders balances, filters accounts, and inserts names as text", async (t) => {
  const hostileName = '<img src=x onerror="alert(1)">';
  const { window, element } = await dashboard(t, async () =>
    response({
      accounts: [
        ...accounts,
        { id: "third", name: hostileName, balance_paise: 1 },
      ],
    }),
  );
  assert.equal(element("total-balance").textContent, "₹500.01");
  assert.equal(element("account-count").textContent, "3");
  assert.equal(element("funded-count").textContent, "2");
  assert.equal(element("account-list").querySelectorAll("img").length, 0);
  element("account-search").value = "ravi";
  element("account-search").dispatchEvent(new window.Event("input"));
  assert.equal(element("account-list").children.length, 1);
  assert.match(element("account-list").textContent, /Ravi/);
});

test("insufficient funds produces visible inline feedback and a notification without posting", async (t) => {
  let writes = 0;
  const { element, submit } = await dashboard(t, async (_path, options) => {
    if (options.method === "POST") writes++;
    return response({ accounts });
  });
  element("transfer-amount").value = "500.01";
  submit("transfer-form");
  assert.equal(writes, 0);
  assert.equal(element("transfer-status").hidden, false);
  assert.match(element("transfer-status").textContent, /Insufficient funds/);
  assert.equal(element("notifications").children.length, 1);
  assert.equal(element("transfer-amount").getAttribute("aria-invalid"), "true");
});

test("transfer confirmation can cancel and prevents duplicate submits while waiting", async (t) => {
  let writes = 0;
  const { window, element, submit } = await dashboard(
    t,
    async (_path, options) => {
      if (options.method === "POST") writes++;
      return response({ accounts });
    },
  );
  element("transfer-amount").value = "125.00";
  submit("transfer-form");
  submit("transfer-form");
  assert.equal(element("confirm-dialog").open, true);
  assert.equal(element("confirm-amount").textContent, "₹125.00");
  assert.equal(element("confirm-from").textContent, "Asha");
  assert.equal(element("confirm-to").textContent, "Ravi");
  assert.equal(writes, 0);
  element("confirm-dialog").close("cancel");
  await eventually(() =>
    assert.equal(element("transfer-form").getAttribute("aria-busy"), "false"),
  );
  assert.equal(writes, 0);
});

test("a confirmed transfer posts once and displays success", async (t) => {
  let writes = 0;
  const { window, element, submit } = await dashboard(
    t,
    async (path, options) => {
      if (options.method === "POST") {
        writes++;
        assert.equal(path, "/api/transfers");
        assert.deepEqual(JSON.parse(options.body), {
          from_account_id: "asha",
          to_account_id: "ravi",
          amount_paise: 12500,
        });
        assert.ok(options.headers["Idempotency-Key"]);
        return response({ transfer_id: "one-transfer" }, 201);
      }
      return response({ accounts });
    },
  );
  element("transfer-amount").value = "125.00";
  submit("transfer-form");
  element("confirm-dialog").close("confirm");
  await eventually(() =>
    assert.match(
      element("transfer-status").textContent,
      /transferred successfully/,
    ),
  );
  assert.equal(writes, 1);
  assert.equal(element("transfer-amount").value, "");
});

test("failed initial loading keeps balances unavailable and shows a reconnect message", async (t) => {
  const { element } = await dashboard(t, async () => {
    throw new TypeError("offline");
  });
  assert.equal(element("connection-status").hidden, false);
  assert.match(element("connection-status").textContent, /couldn't load/);
  assert.equal(element("total-balance").textContent, "—");
  assert.equal(element("connection-state").dataset.state, "error");
});

test("a database configuration failure displays the actual API message", async (t) => {
  const { element } = await dashboard(t, async () =>
    response(
      {
        error: {
          code: "storage_not_configured",
          message: "Persistent wallet storage is not configured.",
        },
      },
      503,
    ),
  );
  assert.match(
    element("connection-status").textContent,
    /Persistent wallet storage is not configured/,
  );
  assert.doesNotMatch(
    element("connection-status").textContent,
    /Make sure the server is running/,
  );
});

test("the default dashboard client creates and funds an account through the real Python API", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "wallet-dashboard-"));
  const server = spawn(
    "python",
    ["-m", "wallet", "--port", "0", "--db", join(directory, "wallet.sqlite3")],
    {
      cwd: new URL("..", import.meta.url),
      stdio: ["ignore", "pipe", "ignore"],
    },
  );
  t.after(async () => {
    if (server.exitCode === null) {
      const stopped = once(server, "close");
      server.kill();
      await stopped;
    }
    assert.equal(dirname(resolve(directory)), resolve(tmpdir()));
    assert.match(basename(directory), /^wallet-dashboard-/);
    await rm(directory, { recursive: true, force: true });
  });
  const output = createInterface({ input: server.stdout });
  const startup = new Promise((resolve, reject) => {
    server.once("error", reject);
    server.once("exit", (code) =>
      reject(new Error(`Wallet startup exited with ${code}`)),
    );
    output.on("line", (line) => {
      if (line.startsWith("Wallet Playground: "))
        resolve(line.slice("Wallet Playground: ".length));
    });
  });
  const address = await startup;
  const { element, submit } = await dashboard(t, (path, options) =>
    fetch(new URL(path, address), {
      ...options,
      signal: undefined, // Bridge the DOM and Node AbortSignal realms.
    }),
  );
  assert.equal(element("connection-state").dataset.state, "connected");
  element("new-account").click();
  element("account-name").value = "Regression wallet";
  submit("create-form");
  await eventually(() =>
    assert.equal(element("account-count").textContent, "1"),
  );
  assert.match(element("account-list").textContent, /Regression wallet/);
  element("deposit-amount").value = "0.29";
  submit("deposit-form");
  await eventually(() =>
    assert.equal(element("total-balance").textContent, "₹0.29"),
  );
  const stored = await (await fetch(new URL("/api/accounts", address))).json();
  assert.equal(stored.accounts[0].balance_paise, 29);
});

test("an ambiguous transfer retries its receipt even after the source balance is spent", async (t) => {
  let committed = false;
  const keys = [];
  const { element, submit } = await dashboard(t, async (_path, options) => {
    if (options.method === "POST") {
      keys.push(options.headers["Idempotency-Key"]);
      if (!committed) {
        committed = true;
        throw new TypeError("Lost response after commit");
      }
      return response({ transfer_id: "original-transfer" }, 201);
    }
    return response({
      accounts: committed
        ? [
            { ...accounts[0], balance_paise: 0 },
            { ...accounts[1], balance_paise: 50000 },
          ]
        : accounts,
    });
  });
  element("transfer-amount").value = "500.00";
  submit("transfer-form");
  element("confirm-dialog").close("confirm");
  await eventually(() => {
    assert.match(element("transfer-status").textContent, /unchanged form/);
    assert.equal(element("transfer-form").getAttribute("aria-busy"), "false");
  });
  assert.match(element("available-balance").textContent, /₹0.00/);
  submit("transfer-form");
  await eventually(() =>
    assert.match(
      element("transfer-status").textContent,
      /transferred successfully/,
    ),
  );
  assert.equal(element("confirm-dialog").open, false);
  assert.equal(keys.length, 2);
  assert.equal(keys[0], keys[1]);
});

test("the new-account dialog prevents duplicate writes and announces creation", async (t) => {
  let resolveCreate;
  let writes = 0;
  let created = false;
  const newAccount = { id: "nia", name: "Nia", balance_paise: 0 };
  const { element, submit } = await dashboard(t, async (_path, options) => {
    if (options.method === "POST") {
      writes++;
      return new Promise((resolve) => {
        resolveCreate = () => {
          created = true;
          resolve(response(newAccount, 201));
        };
      });
    }
    return response({
      accounts: created ? [...accounts, newAccount] : accounts,
    });
  });
  element("new-account").click();
  assert.equal(element("create-dialog").open, true);
  element("account-name").value = "Nia";
  submit("create-form");
  submit("create-form");
  assert.equal(writes, 1);
  resolveCreate();
  await eventually(() =>
    assert.equal(element("account-count").textContent, "3"),
  );
  assert.equal(element("create-dialog").open, false);
  assert.match(element("notifications").textContent, /Account created/);
});
