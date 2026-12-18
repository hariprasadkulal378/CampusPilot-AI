export interface ApiFailurePayload {
  detail?: string | { message?: string; execution_id?: string } | Array<{ loc?: unknown[]; msg?: string }>;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly payload?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const configuredApiBase = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/+$/, "");
export const apiBaseUrl = configuredApiBase
  ? configuredApiBase.toLowerCase().endsWith("/api")
    ? configuredApiBase
    : `${configuredApiBase}/api`
  : "/api";

function extractErrorMessage(payload: unknown, status: number): string {
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    const detail = (payload as ApiFailurePayload).detail;
    if (typeof detail === "string") {
      return detail;
    }
    if (
      typeof detail === "object" &&
      detail !== null &&
      !Array.isArray(detail) &&
      "message" in detail &&
      typeof detail.message === "string"
    ) {
      return detail.message;
    }
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) => {
        if (typeof item !== "object" || item === null || typeof item.msg !== "string") {
          return [];
        }
        const field = Array.isArray(item.loc) ? item.loc.at(-1) : undefined;
        return [typeof field === "string" ? `${field}: ${item.msg}` : item.msg];
      });
      if (messages.length > 0) {
        return messages.join("; ");
      }
    }
  }

  if (status === 503) {
    return "The requested service is unavailable. AI features require a configured backend provider.";
  }
  if (status === 401) {
    return "Your session has expired. Please sign in again.";
  }
  if (status === 403) {
    return "Your account role does not have permission for this action.";
  }
  return `Request failed with status ${status}. Please try again.`;
}

async function request<T>(
  path: string,
  token?: string,
  options: {
    method?: string;
    body?: unknown;
  } = {},
): Promise<T> {
  const headers = new Headers();
  let body: BodyInit | undefined;

  if (options.body instanceof FormData) {
    body = options.body;
  } else if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.body);
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, {
      method: options.method ?? "GET",
      headers,
      body,
    });
  } catch {
    throw new ApiError(
      "Cannot connect to CampusPilot AI. Start the FastAPI backend and check the API URL.",
      0,
    );
  }

  const contentType = response.headers.get("content-type") ?? "";
  let payload: unknown;
  if (contentType.includes("application/json")) {
    payload = await response.json().catch(() => undefined);
  } else {
    payload = await response.text().catch(() => undefined);
  }

  if (response.status === 401 && token) {
    window.dispatchEvent(new Event("campuspilot:auth-expired"));
  }
  if (!response.ok) {
    throw new ApiError(
      extractErrorMessage(payload, response.status),
      response.status,
      payload,
    );
  }
  return payload as T;
}

export const api = {
  get: <T>(path: string, token?: string) => request<T>(path, token),
  post: <T>(path: string, body: unknown, token?: string) =>
    request<T>(path, token, { method: "POST", body }),
  put: <T>(path: string, body: unknown, token?: string) =>
    request<T>(path, token, { method: "PUT", body }),
  upload: <T>(path: string, formData: FormData, token?: string) =>
    request<T>(path, token, { method: "POST", body: formData }),
  health: async (): Promise<{ status: string }> => {
    const base = apiBaseUrl.replace(/\/api$/i, "");
    let response: Response;
    try {
      response = await fetch(`${base}/health`);
    } catch {
      throw new ApiError("The FastAPI health endpoint is unreachable.", 0);
    }
    if (!response.ok) {
      throw new ApiError(`Backend health check failed (${response.status}).`, response.status);
    }
    return (await response.json()) as { status: string };
  },
};
