export class ApiError extends Error {
  code: string;
  status: number;

  constructor(message: string, code: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = data.error || {};
    throw new ApiError(error.message || '请求失败', error.code || String(response.status), response.status);
  }
  return data as T;
}

export function postJson<T>(path: string, payload: unknown): Promise<T> {
  return api<T>(path, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}
