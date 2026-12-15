import React from "react";

const STYLES: Record<string, string> = {
  PASSED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  APPROVED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  FINALIZED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  COMPLETED: "bg-emerald-50 text-emerald-700 border-emerald-200",
  READY_FOR_REVIEW: "bg-sky-50 text-sky-700 border-sky-200",
  REVIEW_COMPLETED: "bg-indigo-50 text-indigo-700 border-indigo-200",
  WARNINGS: "bg-amber-50 text-amber-700 border-amber-200",
  REVIEW_PENDING: "bg-amber-50 text-amber-700 border-amber-200",
  REVIEW_IN_PROGRESS: "bg-amber-50 text-amber-700 border-amber-200",
  REVIEW_REQUIRED: "bg-amber-50 text-amber-700 border-amber-200",
  PENDING: "bg-slate-100 text-slate-700 border-slate-200",
  UPLOADING: "bg-slate-100 text-slate-700 border-slate-200",
  PROCESSING: "bg-indigo-50 text-indigo-700 border-indigo-200",
  FAILED: "bg-rose-50 text-rose-700 border-rose-200",
  REJECTED: "bg-rose-50 text-rose-700 border-rose-200",
  PARTIALLY_FAILED: "bg-rose-50 text-rose-700 border-rose-200",
  ERROR: "bg-rose-50 text-rose-700 border-rose-200",
  WARNING: "bg-amber-50 text-amber-700 border-amber-200",
  INFO: "bg-sky-50 text-sky-700 border-sky-200",
};

export function StatusBadge({ value }: { value: string }) {
  const cls = STYLES[value] || "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide ${cls}`}
    >
      {value.replace(/_/g, " ")}
    </span>
  );
}
