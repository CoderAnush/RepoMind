import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios';

const PROD_API = 'https://repomind-api-z6x5.onrender.com/api/v1';
const ENV_API = import.meta.env.VITE_API_URL as string | undefined;

function buildApiCandidates(): string[] {
  const candidates: string[] = [];
  if (ENV_API) candidates.push(ENV_API.replace(/\/$/, ''));
  if (typeof window !== 'undefined') {
    candidates.push(`${window.location.origin}/api/v1`);
  }
  candidates.push('http://localhost/api/v1');
  candidates.push('http://127.0.0.1/api/v1');
  candidates.push('http://localhost:8000/api/v1');
  if (ENV_API !== PROD_API) {
    candidates.push(PROD_API);
  }
  return candidates.filter((url, idx, arr) => arr.indexOf(url) === idx);
}

const API_CANDIDATES = buildApiCandidates();

let activeBaseUrl = API_CANDIDATES[0] || `${typeof window !== 'undefined' ? window.location.origin : 'http://localhost'}/api/v1`;
let resolved = false;
let resolvePromise: Promise<string> | null = null;

async function probeApi(baseUrl: string, timeoutMs = 5000): Promise<boolean> {
  try {
    const normalized = baseUrl.replace(/\/$/, '');
    const resp = await fetch(`${normalized}/health/ping`, {
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!resp.ok) return false;
    const data = await resp.json();
    return data?.status === 'ok' || Boolean(data?.service);
  } catch {
    return false;
  }
}

export async function resolveApiBase(): Promise<string> {
  if (resolved) return activeBaseUrl;
  if (resolvePromise) return resolvePromise;

  resolvePromise = (async () => {
    for (const candidate of API_CANDIDATES) {
      if (await probeApi(candidate)) {
        activeBaseUrl = candidate;
        resolved = true;
        apiClient.defaults.baseURL = activeBaseUrl;
        return activeBaseUrl;
      }
    }
    resolved = true;
    apiClient.defaults.baseURL = activeBaseUrl;
    return activeBaseUrl;
  })();

  return resolvePromise;
}

export async function checkBackendHealth(): Promise<boolean> {
  await resolveApiBase();
  return probeApi(activeBaseUrl);
}

export const apiClient = axios.create({
  baseURL: activeBaseUrl,
  headers: { 'Content-Type': 'application/json' },
  timeout: 90000,
});

type RetryConfig = InternalAxiosRequestConfig & { __apiRetried?: boolean };

apiClient.interceptors.request.use(async (config) => {
  if (!resolved) {
    await resolveApiBase();
    config.baseURL = activeBaseUrl;
  }
  const token = localStorage.getItem('repomind_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (res) => res,
  async (error: AxiosError) => {
    const config = error.config as RetryConfig | undefined;
    const isNetworkError = !error.response && error.code !== 'ECONNABORTED';

    if (config && !config.__apiRetried && isNetworkError) {
      resolved = false;
      resolvePromise = null;
      await resolveApiBase();
      if (config.baseURL !== activeBaseUrl) {
        config.__apiRetried = true;
        config.baseURL = activeBaseUrl;
        return apiClient.request(config);
      }
    }

    if (error.response?.status === 401) {
      localStorage.removeItem('repomind_token');
      localStorage.removeItem('repomind_user');
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  }
);

export function getActiveApiBase(): string {
  return activeBaseUrl;
}

export function isApiResolved(): boolean {
  return resolved;
}

export default apiClient;
