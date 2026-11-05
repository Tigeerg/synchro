import type {
  ApiKey,
  ApiKeyCreated,
  Conversation,
  ConversationDetail,
  ModelInfo,
  User,
} from "./types";

const ACCESS_KEY = "synchro_access";
const REFRESH_KEY = "synchro_refresh";

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_KEY);
}

function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

function setTokens(access: string, refresh: string): void {
  localStorage.setItem(ACCESS_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
}

export function clearTokens(): void {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
}

async function extractError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) {
      return data.detail.map((d: { msg?: string }) => d.msg ?? "").join(", ");
    }
  } catch {
    /* ignore */
  }
  return `Ошибка ${res.status}`;
}

async function refreshTokens(): Promise<boolean> {
  const rt = getRefreshToken();
  if (!rt) return false;
  const res = await fetch("/api/v1/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: rt }),
  });
  if (!res.ok) return false;
  const data = await res.json();
  setTokens(data.access_token, data.refresh_token);
  return true;
}

async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const doFetch = (): Promise<Response> => {
    const headers = new Headers(init.headers);
    if (init.body) headers.set("Content-Type", "application/json");
    const token = getAccessToken();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    return fetch(path, { ...init, headers });
  };

  let res = await doFetch();
  if (res.status === 401 && getRefreshToken()) {
    if (await refreshTokens()) {
      res = await doFetch();
    }
  }
  return res;
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(await extractError(res));
  return (await res.json()) as T;
}

export async function register(email: string, password: string): Promise<User> {
  const res = await fetch("/api/v1/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const tokens = await json<{ access_token: string; refresh_token: string }>(res);
  setTokens(tokens.access_token, tokens.refresh_token);
  return fetchMe();
}

export async function login(email: string, password: string): Promise<User> {
  const res = await fetch("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  const tokens = await json<{ access_token: string; refresh_token: string }>(res);
  setTokens(tokens.access_token, tokens.refresh_token);
  return fetchMe();
}

export async function fetchMe(): Promise<User> {
  return json<User>(await apiFetch("/api/v1/users/me"));
}

export async function fetchModels(): Promise<ModelInfo[]> {
  return json<ModelInfo[]>(await apiFetch("/api/v1/models"));
}

export async function fetchConversations(): Promise<Conversation[]> {
  return json<Conversation[]>(await apiFetch("/api/v1/conversations"));
}

export async function createConversation(): Promise<Conversation> {
  return json<Conversation>(
    await apiFetch("/api/v1/conversations", { method: "POST", body: "{}" })
  );
}

export async function fetchConversation(id: number): Promise<ConversationDetail> {
  return json<ConversationDetail>(await apiFetch(`/api/v1/conversations/${id}`));
}

export async function deleteConversation(id: number): Promise<void> {
  await apiFetch(`/api/v1/conversations/${id}`, { method: "DELETE" });
}

export async function fetchApiKeys(): Promise<ApiKey[]> {
  return json<ApiKey[]>(await apiFetch("/api/v1/api-keys"));
}

export async function createApiKey(name: string): Promise<ApiKeyCreated> {
  return json<ApiKeyCreated>(
    await apiFetch("/api/v1/api-keys", {
      method: "POST",
      body: JSON.stringify({ name }),
    })
  );
}

export async function revokeApiKey(id: number): Promise<void> {
  await apiFetch(`/api/v1/api-keys/${id}`, { method: "DELETE" });
}

export async function* streamMessage(
  conversationId: number,
  content: string,
  model: string
): AsyncGenerator<string> {
  const token = getAccessToken();
  const res = await fetch(`/api/v1/conversations/${conversationId}/messages`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ content, model }),
  });
  if (!res.ok || !res.body) throw new Error(await extractError(res));

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (data === "[DONE]") return;
      try {
        const parsed = JSON.parse(data);
        if (parsed?.error) throw new Error(parsed.error);
        const delta = parsed?.choices?.[0]?.delta?.content;
        if (delta) yield delta;
      } catch (e) {
        if (e instanceof SyntaxError) continue;
        throw e;
      }
    }
  }
}
