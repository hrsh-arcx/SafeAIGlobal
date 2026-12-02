/** HTTP requests and retry identity, independent of the dashboard DOM. */
export class ApiError extends Error {
  constructor(
    message,
    { ambiguous = false, code = "network_error", requestId = null } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.ambiguous = ambiguous;
    this.code = code;
    this.requestId = requestId;
  }
}

export class ApiClient {
  constructor(fetcher = globalThis.fetch, timeoutMs = 10000) {
    this.fetcher = fetcher;
    this.timeoutMs = timeoutMs;
  }

  async request(path, { body, key } = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), this.timeoutMs);
    try {
      const response = await this.fetcher(path, {
        method: body === undefined ? "GET" : "POST",
        headers: {
          "Content-Type": "application/json",
          ...(key ? { "Idempotency-Key": key } : {}),
        },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok) {
        throw new ApiError(
          data.error?.message || "The request could not be completed.",
          {
            ambiguous: response.status >= 500,
            code: data.error?.code,
            requestId: response.headers.get("X-Request-ID"),
          },
        );
      }
      return data;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(
        "We couldn't confirm the response. Check your connection.",
        { ambiguous: true },
      );
    } finally {
      clearTimeout(timeout);
    }
  }
}

export class SubmissionTracker {
  constructor(createKey = () => crypto.randomUUID()) {
    this.createKey = createKey;
    this.pending = new Map();
  }

  prepare(operation, path, payload) {
    const fingerprint = JSON.stringify({ path, payload });
    const previous = this.pending.get(operation);
    if (previous?.fingerprint === fingerprint)
      return { ...previous, isRetry: true };
    const submission = { fingerprint, key: this.createKey() };
    this.pending.set(operation, submission);
    return { ...submission, isRetry: false };
  }

  isRetry(operation, path, payload) {
    return (
      this.pending.get(operation)?.fingerprint ===
      JSON.stringify({ path, payload })
    );
  }

  complete(operation) {
    this.pending.delete(operation);
  }
}
