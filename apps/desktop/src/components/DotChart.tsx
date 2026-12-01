/** The orange dot-matrix chart: columns of 6px cells, filled from the bottom. */

export function DotChart({
  values,
  rows,
  highlightLast = true,
  mark,
  label,
}: {
  /** One value per column, from 0 to 1. */
  values: number[];
  rows: number;
  highlightLast?: boolean;
  /** A row (0-based from the bottom) to mark faintly in empty columns, such as a threshold. */
  mark?: number;
  label?: string;
}) {
  return (
    <div className="dchart" role="img" aria-label={label}>
      {values.map((value, column) => {
        const filled = value > 0 ? Math.max(1, Math.round(value * rows)) : 0;
        const last = highlightLast && column === values.length - 1;
        return (
          <div className="dc" key={column}>
            {Array.from({ length: rows }, (_, row) => {
              const on = row < filled;
              const cls = on ? (last ? "hi" : "on") : row === mark ? "mark" : "";
              return <i key={row} className={cls} />;
            })}
          </div>
        );
      })}
    </div>
  );
}

/** A meter drawn in the same cells: columns fill left to right as the share grows. */
export function DotMeter({
  share,
  columns = 24,
  rows = 6,
  markAt,
  label,
}: {
  share: number;
  columns?: number;
  rows?: number;
  /** Share (0 to 1) where a faint column marks a threshold. */
  markAt?: number;
  label?: string;
}) {
  const cells = columns * rows;
  const filled = share > 0 ? Math.max(1, Math.round(Math.min(share, 1) * cells)) : 0;
  const markColumn = markAt === undefined ? -1 : Math.min(columns - 1, Math.round(markAt * columns));
  return (
    <div className="dchart" role="img" aria-label={label}>
      {Array.from({ length: columns }, (_, column) => (
        <div className="dc" key={column}>
          {Array.from({ length: rows }, (_, row) => {
            const index = column * rows + row;
            const on = index < filled;
            const edge = on && index >= filled - rows;
            const cls = on ? (edge ? "hi" : "on") : column === markColumn ? "mark" : "";
            return <i key={row} className={cls} />;
          })}
        </div>
      ))}
    </div>
  );
}
