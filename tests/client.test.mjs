import test from "node:test";
import assert from "node:assert/strict";
import {
  ApiClient,
  ApiError,
  SubmissionTracker,
} from "../wallet/static/client.mjs";

test("the default fetch runs with its browser global receiver", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", function (path, options) {
    if (this !== globalThis) throw new TypeError("Illegal invocation");
    calls.push({ path, options });
    return Promise.resolve(new Response('{"accounts":[]}', { status: 200 }));
  });
  const client = new ApiClient();
  assert.deepEqual(await client.request("/api/accounts"), { accounts: [] });
  assert.equal(calls.length, 1);
});

test("a non-JSON response is described separately from a connection failure", async () => {
  const client = new ApiClient(
    async () => new Response("<html>Error</html>", { status: 502 }),
  );
  await assert.rejects(
    client.request("/api/accounts", { body: { name: "Asha" } }),
    (error) => {
      assert.equal(error.code, "invalid_response");
      assert.equal(error.ambiguous, true);
      assert.match(error.message, /unexpected response/);
      return true;
    },
  );
});

test("an unchanged ambiguous submission keeps its key; a new submission gets a new one", () => {
  let next = 0;
  const tracker = new SubmissionTracker(() => `key-${++next}`);
  const first = tracker.prepare("deposit", "/accounts/asha/deposits", {
    amount_paise: 100,
  });
  const retry = tracker.prepare("deposit", "/accounts/asha/deposits", {
    amount_paise: 100,
  });
  assert.equal(retry.key, first.key);
  assert.equal(retry.isRetry, true);
  const changed = tracker.prepare("deposit", "/accounts/asha/deposits", {
    amount_paise: 200,
  });
  assert.notEqual(changed.key, first.key);
  const otherAccount = tracker.prepare("deposit", "/accounts/ravi/deposits", {
    amount_paise: 200,
  });
  assert.notEqual(otherAccount.key, changed.key);
  tracker.complete("deposit");
  assert.notEqual(
    tracker.prepare("deposit", "/accounts/ravi/deposits", { amount_paise: 200 })
      .key,
    otherAccount.key,
  );
});

test("a confirmed refusal is distinguishable from an ambiguous server failure", async () => {
  for (const [status, ambiguous] of [
    [409, false],
    [500, true],
    [503, true],
  ]) {
    const client = new ApiClient(
      async () =>
        new Response(
          JSON.stringify({
            error: { code: "test_failure", message: "Try again" },
          }),
          {
            status,
            headers: { "X-Request-ID": "request-123" },
          },
        ),
    );
    await assert.rejects(
      client.request("/api/transfers", { body: {} }),
      (error) => {
        assert.ok(error instanceof ApiError);
        assert.equal(error.ambiguous, ambiguous);
        assert.equal(error.requestId, "request-123");
        return true;
      },
    );
  }
});

test("a lost response remains safe to retry with the same idempotency header", async () => {
  const keys = [];
  let requests = 0;
  const client = new ApiClient(async (_path, options) => {
    keys.push(options.headers["Idempotency-Key"]);
    if (++requests === 1) throw new TypeError("Connection closed after commit");
    return new Response('{"balance_paise":100}', { status: 200 });
  });
  const tracker = new SubmissionTracker(() => "one-operation");
  const path = "/api/accounts/asha/deposits";
  const body = { amount_paise: 100 };
  await assert.rejects(
    client.request(path, {
      body,
      key: tracker.prepare("deposit", path, body).key,
    }),
    { ambiguous: true },
  );
  assert.deepEqual(
    await client.request(path, {
      body,
      key: tracker.prepare("deposit", path, body).key,
    }),
    { balance_paise: 100 },
  );
  assert.deepEqual(keys, ["one-operation", "one-operation"]);
});
