import { initializeApp } from "@firebase/app";
import {
  getToken,
  initializeAppCheck,
  ReCaptchaEnterpriseProvider,
  type AppCheck,
} from "@firebase/app-check";

interface ApiError {
  detail?: string;
}

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  appId: import.meta.env.VITE_FIREBASE_APP_ID,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
};
const recaptchaSiteKey = import.meta.env.VITE_RECAPTCHA_ENTERPRISE_SITE_KEY;
let appCheck: AppCheck | undefined;
let sessionTokenUpdater: ((token: string) => void) | undefined;

if (
  firebaseConfig.apiKey &&
  firebaseConfig.appId &&
  firebaseConfig.projectId &&
  recaptchaSiteKey
) {
  const firebaseApp = initializeApp(firebaseConfig);
  appCheck = initializeAppCheck(firebaseApp, {
    provider: new ReCaptchaEnterpriseProvider(recaptchaSiteKey),
    isTokenAutoRefreshEnabled: true,
  });
}

export async function appCheckHeaders(): Promise<Record<string, string>> {
  if (!appCheck) return {};
  const result = await getToken(appCheck, false);
  return { "X-Firebase-AppCheck": result.token };
}

export async function request<T>(
  path: string,
  options: RequestInit = {},
  sessionToken?: string,
): Promise<T> {
  const headers = new Headers(options.headers);
  for (const [name, value] of Object.entries(await appCheckHeaders())) {
    headers.set(name, value);
  }
  if (sessionToken) headers.set("X-Session-Token", sessionToken);
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  const updatedToken = response.headers.get("X-Session-Token");
  if (updatedToken) sessionTokenUpdater?.(updatedToken);
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const body = (await response.json()) as ApiError;
      if (body.detail) message = body.detail;
    } catch {
      // Keep the status-only error when the response is not JSON.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function watchSessionToken(updater: (token: string) => void): () => void {
  sessionTokenUpdater = updater;
  return () => {
    if (sessionTokenUpdater === updater) sessionTokenUpdater = undefined;
  };
}

export function appCheckConfigured(): boolean {
  return Boolean(appCheck);
}
