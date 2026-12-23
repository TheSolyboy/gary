/**
 * The Claude and Grok subscriptions' usage windows (`plan` in /v1/usage): labels, and the short form the
 * session list shows under a chat. Home's Claude plan card shows every window in full.
 */

import type { PlanWindow, Usage } from "./api";
import { resetsIn } from "./strings";

/** What Home's Claude plan card and the session list load (and share in the cache). */
export const PLAN_USAGE_DAYS = 184;
export const PLAN_USAGE_KEY = `usage:${PLAN_USAGE_DAYS}`;
/** The daemon asks Anthropic at most once a minute; asking it more often gains nothing. */
export const PLAN_REFRESH_MS = 60_000;

export const PLAN_LABEL: Record<string, string> = {
  five_hour: "5-hour window",
  seven_day: "Week, all models",
  seven_day_opus: "Week, Opus",
  seven_day_sonnet: "Week, Sonnet",
  grok_week: "Week, all of Grok",
  grok_month: "Month, all of Grok",
};

const SHORT: Record<string, string> = {
  five_hour: "5h",
  seven_day: "Week",
  grok_week: "Grok week",
  grok_month: "Grok month",
};

export interface CompactWindow {
  key: string;
  short: string;
  /** 0 to 100, rounded. */
  percent: number;
  hot: boolean;
  /** The full words, for a tooltip and screen readers. */
  title: string;
}

/** The 5-hour and weekly windows, in that order, short; empty when there is no plan. */
export function compactPlan(plan: Usage["plan"] | Usage["grok_plan"], now = Date.now()): CompactWindow[] {
  if (!plan) return [];
  return ["five_hour", "seven_day", "grok_week", "grok_month"].flatMap((key) => {
    const w: PlanWindow | undefined = plan.windows.find((window) => window.key === key);
    if (!w || !Number.isFinite(w.percent)) return [];
    const percent = Math.round(Math.min(100, Math.max(0, w.percent)));
    const reset = resetsIn(w.resets_at, now);
    return [
      {
        key,
        short: SHORT[key],
        percent,
        hot: percent >= 80,
        title: `${PLAN_LABEL[key]}: ${percent}% used${reset ? `, ${reset}` : ""}`,
      },
    ];
  });
}
