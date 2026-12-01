/**
 * Cron schedules in words, for the Jobs screen. gary serve checks a schedule for real (the same
 * parser as `gary jobs add`); this only says the common ones in plain English and falls back to
 * the expression itself.
 */

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function two(value: number): string {
  return String(value).padStart(2, "0");
}

function whole(field: string, max: number): number | null {
  if (!/^\d+$/.test(field)) return null;
  const value = Number(field);
  return value <= max ? value : null;
}

/** Five fields, each made of the characters cron allows. Not a full check. */
export function looksLikeCron(expression: string): boolean {
  const fields = expression.trim().split(/\s+/);
  return fields.length === 5 && fields.every((field) => /^[\d*,/\-a-zA-Z]+$/.test(field));
}

function days(field: string): string | null {
  if (field === "*") return null;
  if (field === "1-5") return "weekdays";
  if (field === "0,6" || field === "6,0") return "weekends";
  const parts = field.split(",");
  const names: string[] = [];
  for (const part of parts) {
    const day = whole(part, 7);
    if (day === null) return "";
    names.push(`${DAYS[day % 7]}s`);
  }
  return names.join(", ");
}

/** "every day at 07:00", "weekdays at 07:30", "every 15 minutes", or the expression. */
export function describeCron(expression: string): string {
  const raw = expression.trim();
  if (!looksLikeCron(raw)) return raw;
  const [minute, hour, dom, month, dow] = raw.split(/\s+/);
  if (month !== "*") return raw;

  if (minute === "*" && hour === "*" && dom === "*" && dow === "*") return "every minute";
  const step = /^\*\/(\d+)$/.exec(minute);
  if (step && hour === "*" && dom === "*" && dow === "*") return `every ${step[1]} minutes`;
  const m = whole(minute, 59);
  if (m === null) return raw;
  if (hour === "*" && dom === "*" && dow === "*")
    return m === 0 ? "every hour" : `every hour at :${two(m)}`;
  const hourStep = /^\*\/(\d+)$/.exec(hour);
  if (hourStep && dom === "*" && dow === "*") return `every ${hourStep[1]} hours at :${two(m)}`;

  const hours = hour.split(",").map((h) => whole(h, 23));
  if (hours.some((h) => h === null)) return raw;
  const times = hours.map((h) => `${two(h as number)}:${two(m)}`).join(" and ");

  const dayText = days(dow);
  if (dayText === "") return raw;
  if (dom === "*") return dayText ? `${dayText} at ${times}` : `every day at ${times}`;
  const date = whole(dom, 31);
  if (date === null || dayText) return raw;
  return `day ${date} of every month at ${times}`;
}
