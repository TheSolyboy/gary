/** The Grok subscription (API 43): signed in through xAI's own grok command on the machine Gary
 * runs on. The app only sees a link and a code, never the sign-in. */

import type { GaryClient } from "./api";

export const GROK_API = 43;

export interface GrokState {
  /** Whether xAI's grok command is on Gary's machine, and the command that installs it. */
  installed: boolean;
  install: string;
  signed_in: boolean;
  /** Whether config.toml has the provider, so its models can be picked. */
  enabled: boolean;
  login: {
    state: "idle" | "starting" | "waiting" | "failed";
    url: string | null;
    code: string | null;
    error: string | null;
  };
}

export const getGrok = (client: GaryClient) => client.request<GrokState>("GET", "/v1/grok");
export const signInGrok = (client: GaryClient) => client.request<GrokState>("POST", "/v1/grok/login");
export const stopGrok = (client: GaryClient) => client.request<GrokState>("DELETE", "/v1/grok/login");
export const signOutGrok = (client: GaryClient) => client.request<GrokState>("POST", "/v1/grok/logout");

export const signingIn = (state: GrokState) => state.login.state === "starting" || state.login.state === "waiting";

/** Whether a model, written provider/model, runs on the Grok subscription. */
export const onGrok = (model: string | null | undefined) => Boolean(model?.startsWith("grok/"));

/** A link from the server is only opened when it is xAI's own page. */
export function xaiLink(url: string | null): string | null {
  try {
    const { protocol, hostname } = new URL(url ?? "");
    const xai = ["x.ai", "grok.com"].some((d) => hostname === d || hostname.endsWith(`.${d}`));
    return protocol === "https:" && xai ? url : null;
  } catch {
    return null;
  }
}
