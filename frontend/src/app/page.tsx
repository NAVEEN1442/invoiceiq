"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileText,
  FolderUp,
  IndianRupee,
  Layers,
  Loader2,
} from "lucide-react";
import { formatINR, listBatches, listBatchInvoices } from "@/lib/api";
import { isCognitoEnabled } from "@/lib/auth";
import type { BatchRecord } from "@/types";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";

export default function DashboardPage() {
  const toast = useToast();
  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [totalTaxable, setTotalTaxable] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const bList = await listBatches();
        if (!active) return;

        let taxableSum = 0;
        const recent = bList.slice(0, 10);
        const invoiceGroups = await Promise.all(
          recent.map((b) => listBatchInvoices(b.batch_id).catch(() => []))
        );
        for (const invs of invoiceGroups) {
          for (const inv of invs) {
            taxableSum += Number(inv.tax?.taxable_value ?? 0);
          }
        }
        if (active) {
          setBatches(bList);
          setTotalTaxable(taxableSum);
        }
      } catch (err) {
        if (active) {
          const msg =
            err instanceof Error
              ? err.message
              : "Could not connect to InvoiceIQ backend API";
          setError(msg);
          toast.error(msg, "Dashboard load failed");
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [toast]);

  const totalInvoices = batches.reduce((acc, b) => acc + b.completed_files, 0);
  const pendingReviews = batches.reduce((acc, b) => acc + b.review_required, 0);

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900">
            Accounts Payable Overview
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-0.5">
            Upload Indian GST invoices, verify tax &amp; GSTIN rules, resolve
            exceptions, and export Excel registers.
          </p>
        </div>
        <Link
          href="/batches/"
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 transition-colors shrink-0"
        >
          <FolderUp className="h-4 w-4" />
          New Invoice Batch
        </Link>
      </div>

      {error && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs sm:text-sm text-amber-800">
          Backend API unreachable ({error}).{" "}
          {isCognitoEnabled() ? (
            "Check your sign-in session or API Gateway connectivity."
          ) : (
            <>
              Start the local server with{" "}
              <code className="font-mono font-semibold">
                python -m backend.cli serve
              </code>
              .
            </>
          )}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 shadow-sm flex flex-col items-center justify-center gap-3 text-center">
          <Loader2 className="h-7 w-7 animate-spin text-indigo-600" />
          <div>
            <div className="text-sm font-semibold text-slate-800">
              Loading workspace batches and GST summary...
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              Fetching batch counts, aggregate taxable totals, and pending
              reviews.
            </div>
          </div>
        </div>
      ) : (
        <>
          {/* KPI Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>TOTAL BATCHES</span>
                <Layers className="h-4 w-4 text-indigo-500 shrink-0" />
              </div>
              <div className="mt-2 text-2xl font-bold text-slate-900">
                {batches.length}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>EXTRACTED INVOICES</span>
                <FileText className="h-4 w-4 text-sky-500 shrink-0" />
              </div>
              <div className="mt-2 text-2xl font-bold text-slate-900">
                {totalInvoices}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>AGGREGATE TAXABLE VALUE</span>
                <IndianRupee className="h-4 w-4 text-emerald-500 shrink-0" />
              </div>
              <div className="mt-2 text-2xl font-bold text-slate-900 truncate">
                {formatINR(totalTaxable)}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex items-center justify-between text-xs font-medium text-slate-500">
                <span>PENDING REVIEWS</span>
                <AlertTriangle className="h-4 w-4 text-amber-500 shrink-0" />
              </div>
              <div className="mt-2 text-2xl font-bold text-slate-900">
                {pendingReviews}
              </div>
            </div>
          </div>

          {/* 5-Stage Pipeline Strip */}
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
              InvoiceIQ Processing Workflow
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3 text-xs">
              {[
                ["1. Create Batch", "Up to 50 PDF/JPG/PNG"],
                ["2. Extract", "Textract / Bedrock / Groq"],
                ["3. Validate", "GSTIN, Tax & Duplicates"],
                ["4. Human Review", "Split-Screen Corrections"],
                ["5. Export Excel", "Draft & Final Workbooks"],
              ].map(([title, sub]) => (
                <div
                  key={title}
                  className="rounded-lg bg-slate-50 border border-slate-100 p-3"
                >
                  <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                    <CheckCircle2 className="h-3.5 w-3.5 text-indigo-500 shrink-0" />
                    {title}
                  </div>
                  <div className="text-slate-500 mt-0.5">{sub}</div>
                </div>
              ))}
            </div>
          </div>

          {/* Recent Batches */}
          <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="px-4 sm:px-5 py-4 border-b border-slate-200 flex items-center justify-between gap-2">
              <h2 className="font-semibold text-slate-900">
                Recent Invoice Batches
              </h2>
              <Link
                href="/batches/"
                className="text-xs font-semibold text-indigo-600 hover:text-indigo-700 shrink-0"
              >
                Manage all batches →
              </Link>
            </div>

            {batches.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-500">
                No batches yet. Upload up to 50 GST invoices on the{" "}
                <Link
                  href="/batches/"
                  className="text-indigo-600 font-semibold underline"
                >
                  Batches &amp; Upload
                </Link>{" "}
                page to begin.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Batch ID</th>
                      <th className="px-4 sm:px-5 py-3">Name</th>
                      <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Files</th>
                      <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Review Needed</th>
                      <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Status</th>
                      <th className="px-4 sm:px-5 py-3 text-right whitespace-nowrap">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {batches.map((b) => (
                      <tr key={b.batch_id} className="hover:bg-slate-50">
                        <td className="px-4 sm:px-5 py-3 font-mono text-xs font-semibold text-slate-800 whitespace-nowrap">
                          {b.batch_id}
                        </td>
                        <td className="px-4 sm:px-5 py-3 text-slate-700 min-w-[180px]">
                          {b.batch_name}
                        </td>
                        <td className="px-4 sm:px-5 py-3 text-slate-600 whitespace-nowrap">
                          {b.completed_files}/{b.total_files}
                        </td>
                        <td className="px-4 sm:px-5 py-3 text-slate-600 whitespace-nowrap">
                          {b.review_required}
                        </td>
                        <td className="px-4 sm:px-5 py-3 whitespace-nowrap">
                          <StatusBadge value={b.status} />
                        </td>
                        <td className="px-4 sm:px-5 py-3 text-right whitespace-nowrap space-x-3">
                          <Link
                            href={`/review/?batchId=${encodeURIComponent(b.batch_id)}`}
                            className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 hover:text-indigo-800"
                          >
                            Review <ArrowRight className="h-3 w-3" />
                          </Link>
                          <Link
                            href={`/reports/?batchId=${encodeURIComponent(b.batch_id)}`}
                            className="text-xs font-semibold text-slate-600 hover:text-slate-900"
                          >
                            Reports
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
