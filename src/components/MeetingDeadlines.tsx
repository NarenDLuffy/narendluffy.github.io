import { useState } from "react";
import { AlarmClock, ChevronDown } from "lucide-react";
import type { MeetingDeadline } from "@/types/schedule";
import { cn } from "@/lib/utils";

function when(d: MeetingDeadline) {
  if (!d.date) return null;
  const day = new Date(`${d.date}T12:00:00Z`).toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  });
  return `${day}${d.time ? ` · ${d.time}` : ""}${d.zone ? ` ${d.zone}` : ""}`;
}

export function MeetingDeadlineList({ deadlines }: { deadlines: MeetingDeadline[] }) {
  const today = new Date().toISOString().slice(0, 10);
  return (
    <ul className="space-y-1.5">
      {deadlines.map((d, i) => {
        const past = d.date !== null && d.date < today;
        return (
          <li key={`${d.number ?? i}-${d.label}`} className={cn("text-sm", past && "text-muted-foreground")}>
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium">
                {d.number ? `(${d.number}) ` : ""}
                {d.label}
              </span>
              {when(d) ? <span className="mono-code text-xs">{when(d)}</span> : null}
              {past ? <span className="text-xs">passed</span> : null}
            </div>
            {d.warning ? (
              <p className="text-xs text-destructive">⚠ {d.warning} — check the chair notes.</p>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

/** Deadlines from the chair notes, collapsed to the next upcoming one. */
export function MeetingDeadlines({ deadlines }: { deadlines: MeetingDeadline[] }) {
  const [open, setOpen] = useState(false);
  const today = new Date().toISOString().slice(0, 10);
  const next = deadlines.find((d) => d.date && d.date >= today);
  return (
    <section className="rounded-md border border-border bg-card px-3 py-2.5">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center gap-2 text-left"
        aria-expanded={open}
      >
        <AlarmClock className="size-4 text-primary" />
        <span className="text-xs font-semibold text-muted-foreground">Deadlines from the chair notes</span>
        {next && !open ? (
          <span className="truncate text-xs">
            Next: {next.label} · {when(next)}
          </span>
        ) : null}
        <ChevronDown className={cn("ml-auto size-4 transition-transform", open && "rotate-180")} />
      </button>
      {open ? (
        <div className="mt-2">
          <MeetingDeadlineList deadlines={deadlines} />
        </div>
      ) : null}
    </section>
  );
}
