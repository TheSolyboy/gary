/**
 * What Auto did, split by the model that did it (GET /v1/usage `auto`, API 34): how many messages
 * the fast model answered itself (the smart model never saw them: what Auto saved), how many it
 * handed over, how many started on the smart model, each role's tokens, what deciding cost and a
 * turn's median time per route. Messages and tokens, not money: the plans are quota.
 */

import { useState } from "react";
import type { AutoUsage as AutoUsageData } from "../lib/api";
import { autoSplit, reasonsText } from "../lib/auto";
import { compactNumber } from "../lib/strings";
import { part } from "../lib/parts";

const DOTS = 32;

/** Dots for fast, handed and smart in proportion; at least one for each that has any. */
export function routeDots(fast: number, handed: number, smart: number, dots = DOTS): ("fast" | "handed" | "smart")[] {
  const total = fast + handed + smart;
  if (!total) return [];
  const parts: ["fast" | "handed" | "smart", number][] = [
    ["fast", fast],
    ["handed", handed],
    ["smart", smart],
  ];
  const counts = parts.map(([, n]) => (n ? Math.max(1, Math.round((n / total) * dots)) : 0));
  // rounding may leave too many or too few: the biggest part takes the difference
  const biggest = counts.indexOf(Math.max(...counts));
  counts[biggest] += dots - counts.reduce((a, b) => a + b, 0);
  return parts.flatMap(([kind], i) => Array.from({ length: counts[i] }, () => kind));
}

function seconds(ms: number | null): string {
  if (ms === null) return "–";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function AutoUsage({
  week,
  month,
  bare = false,
}: {
  week: AutoUsageData;
  month: AutoUsageData;
  /** Without the glass card around it (Settings > Auto draws it in its own section). */
  bare?: boolean;
}) {
  const [range, setRange] = useState<"week" | "month">("week");
  const usage = range === "week" ? week : month;
  const split = autoSplit(usage);
  const dots = routeDots(split.fast, split.handed, split.smart);
  const why = reasonsText(usage.reasons);
  return (
    <div
      {...(bare ? {} : part("card"))}
      className={bare ? "auto-usage" : "card glass auto-usage"}
      data-testid="auto-usage"
    >
      <div className="ch">
        <b>Auto</b>
        <div className="seg sm" role="tablist" aria-label="Auto usage range">
          {(["week", "month"] as const).map((r) => (
            <button
              key={r}
              role="tab"
              aria-selected={range === r}
              className={range === r ? "on" : ""}
              onClick={() => setRange(r)}
              data-testid={`auto-range-${r}`}
            >
              {r === "week" ? "Week" : "Month"}
            </button>
          ))}
        </div>
      </div>
      {split.turns === 0 ? (
        <p className="fine" data-testid="auto-usage-none">
          No messages in an Auto chat this {range}.
        </p>
      ) : (
        <>
          <div className="pl auto-lead">
            <span>
              <b className="dotnum auto-big" data-testid="auto-share" aria-label={`${Math.round(split.share * 100)} percent`}>
                {Math.round(split.share * 100)}
              </b>
              <span className="auto-pct">%</span>{" "}
              answered by the fast model alone
            </span>
            <span className="mono">
              {split.fast} of {split.turns} {split.turns === 1 ? "message" : "messages"}
            </span>
          </div>
          <div
            className="pdots autodots"
            role="img"
            aria-label={`${split.fast} answered by the fast model, ${split.handed} handed over, ${split.smart} started on the smart model`}
          >
            {dots.map((kind, i) => (
              <i key={i} className={kind} />
            ))}
          </div>
          <dl className="auto-rows" data-testid="auto-usage-rows">
            <div>
              <dt>
                <i className="key fast" />
                Fast model answered
              </dt>
              <dd className="mono" data-testid="auto-fast">{split.fast}</dd>
            </div>
            <div>
              <dt>
                <i className="key handed" />
                Handed to the smart model
              </dt>
              <dd className="mono" data-testid="auto-handed">{split.handed}</dd>
            </div>
            <div>
              <dt>
                <i className="key smart" />
                Started on the smart model
              </dt>
              <dd className="mono" data-testid="auto-smart">
                {split.smart}
              </dd>
            </div>
          </dl>
          {why ? (
            <p className="fine auto-why" data-testid="auto-why">
              Not Auto's own decision: {why}.
            </p>
          ) : null}
          <dl className="auto-rows" data-testid="auto-usage-tokens">
            <div>
              <dt>Fast model, tokens</dt>
              <dd className="mono" data-testid="auto-fast-tokens">{compactNumber(split.fastTokens)}</dd>
            </div>
            <div>
              <dt>Smart model, tokens</dt>
              <dd className="mono" data-testid="auto-smart-tokens">{compactNumber(split.smartTokens)}</dd>
            </div>
            <div>
              <dt>Deciding cost the fast model</dt>
              <dd className="mono" data-testid="auto-deciding">{compactNumber(split.decidingTokens)}</dd>
            </div>
            <div>
              <dt>Median time: fast, handed, smart</dt>
              <dd className="mono">
                {seconds(split.medianMs.fast)} · {seconds(split.medianMs.handed)} · {seconds(split.medianMs.smart)}
              </dd>
            </div>
          </dl>
        </>
      )}
    </div>
  );
}
