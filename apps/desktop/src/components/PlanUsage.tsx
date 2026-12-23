/**
 * The Claude subscription's 5-hour and weekly windows in one small row, at the foot of the
 * session list while a chat is open. It shares Home's cached usage, refreshes once a minute, and
 * after a turn ends (the app's `version`), but never more than once a minute.
 */

import { useEffect, useRef, useState } from "react";
import type { Usage } from "../lib/api";
import { cacheKey } from "../lib/cache";
import { useGary } from "../lib/context";
import { useCached } from "../lib/hooks";
import { onGrok } from "../lib/grok";
import { PLAN_REFRESH_MS, PLAN_USAGE_DAYS, PLAN_USAGE_KEY, compactPlan, type CompactWindow } from "../lib/plan";

/** The windows of the plan a chat's model runs on, loaded while `on`; null until known or when there
 * is no plan. */
export function usePlanUsage(on: boolean, grok: boolean): Usage["plan"] | Usage["grok_plan"] {
  const { client, version } = useGary();
  const loaded = useRef(0);
  const [stamp, setStamp] = useState(0);
  const first = useRef(true);
  // a turn ended (or anything else touched the app): ask again, unless it was just asked
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (Date.now() - loaded.current >= PLAN_REFRESH_MS) setStamp((s) => s + 1);
  }, [version]);
  const usage = useCached(
    on ? cacheKey(client, PLAN_USAGE_KEY) : null,
    async () => {
      loaded.current = Date.now();
      return client.usage(PLAN_USAGE_DAYS);
    },
    [client, stamp],
    PLAN_REFRESH_MS,
    { persist: true },
  );
  return (grok ? usage.data?.grok_plan : usage.data?.plan) ?? null;
}

/** The row itself: "5h 42%" and "Week 18%", each with a thin bar; the reset time in its title. */
export function PlanCompact({ windows }: { windows: CompactWindow[] }) {
  if (windows.length === 0) return null;
  return (
    <div className="splan" data-testid="session-plan">
      {windows.map((w) => (
        <div
          key={w.key}
          className={`spw${w.hot ? " hot" : ""}`}
          title={w.title}
          role="meter"
          aria-label={w.title}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={w.percent}
          data-testid={`session-plan-${w.key}`}
        >
          <span>{w.short}</span>
          <i style={{ "--p": `${w.percent}%` } as React.CSSProperties} />
          <b>{w.percent}%</b>
        </div>
      ))}
    </div>
  );
}

/** The plan row for the session list; nothing when no chat is open or there is no plan. */
export function SessionPlan({ open, model }: { open: boolean; model?: string }) {
  const plan = usePlanUsage(open, onGrok(model));
  if (!open) return null;
  return <PlanCompact windows={compactPlan(plan)} />;
}
