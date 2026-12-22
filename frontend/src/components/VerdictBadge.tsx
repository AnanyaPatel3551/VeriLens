import { CheckCircle2, CircleDashed, Contrast } from "lucide-react";
import type { Verdict } from "@/lib/api";

export function VerdictBadge({
  verdict,
  label,
}: {
  verdict: Verdict;
  label?: string;
}) {
  if (verdict === "supported") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[var(--supported-bg)] px-2 py-0.5 text-xs font-medium text-[var(--supported)]">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        {label ?? "Supported"}
      </span>
    );
  }
  if (verdict === "disputed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[var(--disputed-bg)] px-2 py-0.5 text-xs font-medium text-[var(--disputed)]">
        <Contrast className="h-3.5 w-3.5" aria-hidden="true" />
        {label ?? "Disputed"}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-[var(--unverified-bg)] px-2 py-0.5 text-xs font-medium text-[var(--unverified)]">
      <CircleDashed className="h-3.5 w-3.5" aria-hidden="true" />
      {label ?? "Unverified"}
    </span>
  );
}
