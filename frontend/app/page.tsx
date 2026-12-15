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
} from "lucide-react";
import { formatINR, listBatches, listBatchInvoices } from "@/lib/api";
import type { BatchRecord } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";

export default function DashboardPage() {
  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [totalTaxable, setTotalTaxable] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const bList = await listBatches();
        if (!active) return;
        setBatches(bList);

        let taxableSum = 0;
        for (const b of bList.slice(0, 10)) {
          try {
            const invs = await listBatchInvoices(b.batch_id);
            for (const inv of invs) {
              taxableSum += Number(inv.tax?.taxable_value ?? 0);
            }
          } catch {
            // batch may still be uploading
          }
        }
        if (active) setTotalTaxable(taxableSum);
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Could not connect to InvoiceIQ backend API"
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, []);

  const totalInvoices = batches.reduce((acc, b) => acc + b.completed_files, 0);
  const pendingReviews = batches.reduce((acc, b) => acc + b.review_required, 0);

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Accounts Payable Overview
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Upload Indian GST invoices, verify tax &amp; GSTIN rules, resolve
            exceptions, and export Excel registers.
          </p>
        </div>
        <Link
          href="/batches/"
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 transition-colors"
        >
          <FolderUp className="h-4 w-4" />
          New Invoice Batch
        </Link>
      </div>

      {error && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          Backend API unreachable ({error}). Start the local server with{" "}
          <code className="font-mono font-semibold">
            python -m backend.cli serve
          </code>
          .
        </div>
      )}

      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>TOTAL BATCHES</span>
            <Layers className="h-4 w-4 text-indigo-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {batches.length}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>EXTRACTED INVOICES</span>
            <FileText className="h-4 w-4 text-sky-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {totalInvoices}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>AGGREGATE TAXABLE VALUE</span>
            <IndianRupee className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-2xl font-bold text-slate-900">
            {formatINR(totalTaxable)}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>PENDING REVIEWS</span>
            <AlertTriangle className="h-4 w-4 text-amber-500" />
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
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
          {[
            ["1. Create Batch", "Up to 50 PDF/JPG/PNG"],
            ["2. Extract", "Textract / PDF Tables"],
            ["3. Validate", "GSTIN, Tax & Duplicates"],
            ["4. Human Review", "Split-Screen Corrections"],
            ["5. Export Excel", "Draft & Final Workbooks"],
          ].map(([title, sub]) => (
            <div
              key={title}
              className="rounded-lg bg-slate-50 border border-slate-100 p-3"
            >
              <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-indigo-500" />
                {title}
              </div>
              <div className="text-slate-500 mt-0.5">{sub}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Recent Batches */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h2 className="font-semibold text-slate-900">Recent Invoice Batches</h2>
          <Link
            href="/batches/"
            className="text-xs font-semibold text-indigo-600 hover:text-indigo-700"
          >
            Manage all batches →
          </Link>
        </div>

        {loading ? (
          <div className="p-8 text-center text-sm text-slate-500">
            Loading batches...
          </div>
        ) : batches.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No batches yet. Upload up to 50 GST invoices on the{" "}
            <Link href="/batches/" className="text-indigo-600 font-semibold underline">
              Batches &amp; Upload
            </Link>{" "}
            page to begin.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
                <tr>
                  <th className="px-5 py-3">Batch ID</th>
                  <th className="px-5 py-3">Name</th>
                  <th className="px-5 py-3">Files</th>
                  <th className="px-5 py-3">Review Needed</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {batches.map((b) => (
                  <tr key={b.batch_id} className="hover:bg-slate-50">
                    <td className="px-5 py-3 font-mono text-xs font-semibold text-slate-800">
                      {b.batch_id}
                    </td>
                    <td className="px-5 py-3 text-slate-700">{b.batch_name}</td>
                    <td className="px-5 py-3 text-slate-600">
                      {b.completed_files}/{b.total_files}
                    </td>
                    <td className="px-5 py-3 text-slate-600">
                      {b.review_required}
                    </td>
                    <td className="px-5 py-3">
                      <StatusBadge value={b.status} />
                    </td>
                    <td className="px-5 py-3 text-right space-x-3">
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
    </div>
  );
}
