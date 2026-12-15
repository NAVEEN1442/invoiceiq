"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Download,
  FileSpreadsheet,
  Loader2,
} from "lucide-react";
import {
  downloadExportFile,
  formatINR,
  generateExport,
  getBatchDetails,
  listBatches,
  listBatchExports,
  listBatchInvoices,
} from "@/lib/api";
import type {
  BatchRecord,
  ExceptionSummary,
  ExportJobRecord,
  InvoiceRecord,
} from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";

function ReportsInner() {
  const params = useSearchParams();
  const initialBatch = params.get("batchId") || "";

  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [batchId, setBatchId] = useState(initialBatch);
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [summary, setSummary] = useState<ExceptionSummary | null>(null);
  const [exportsList, setExportsList] = useState<ExportJobRecord[]>([]);
  const [busyKind, setBusyKind] = useState<"DRAFT" | "FINAL" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listBatches()
      .then((list) => {
        setBatches(list);
        if (!batchId && list.length > 0) {
          setBatchId(list[0].batch_id);
        }
      })
      .catch((e) =>
        setError(e instanceof Error ? e.message : "Failed to load batches")
      );
  }, [batchId]);

  const loadBatchReport = useCallback(async (id: string) => {
    if (!id) return;
    setError(null);
    try {
      const [details, invs, exps] = await Promise.all([
        getBatchDetails(id),
        listBatchInvoices(id),
        listBatchExports(id),
      ]);
      setSummary(details.exception_summary);
      setInvoices(invs);
      setExportsList(exps);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load report data");
    }
  }, []);

  useEffect(() => {
    if (batchId) loadBatchReport(batchId);
  }, [batchId, loadBatchReport]);

  async function handleExport(kind: "DRAFT" | "FINAL") {
    if (!batchId) return;
    setBusyKind(kind);
    setError(null);
    try {
      await generateExport(batchId, kind);
      await loadBatchReport(batchId);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Export failed");
    } finally {
      setBusyKind(null);
    }
  }

  const totals = invoices.reduce(
    (acc, inv) => {
      acc.taxable += Number(inv.tax.taxable_value || 0);
      acc.cgst += Number(inv.tax.cgst || 0);
      acc.sgst += Number(inv.tax.sgst || 0);
      acc.igst += Number(inv.tax.igst || 0);
      acc.cess += Number(inv.tax.cess || 0);
      acc.grand += Number(inv.tax.grand_total || 0);
      return acc;
    },
    { taxable: 0, cgst: 0, sgst: 0, igst: 0, cess: 0, grand: 0 }
  );

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            GST Summary, Exceptions &amp; Excel Exports
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Download Draft workbooks right after extraction or Final Reviewed
            workbooks after human sign-off.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            value={batchId}
            onChange={(e) => setBatchId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium"
          >
            {batches.length === 0 && <option value="">No batches</option>}
            {batches.map((b) => (
              <option key={b.batch_id} value={b.batch_id}>
                {b.batch_id} — {b.batch_name}
              </option>
            ))}
          </select>

          <button
            onClick={() => handleExport("DRAFT")}
            disabled={!batchId || busyKind !== null}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {busyKind === "DRAFT" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-4 w-4 text-sky-600" />
            )}
            Generate Draft Excel
          </button>

          <button
            onClick={() => handleExport("FINAL")}
            disabled={!batchId || busyKind !== null}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {busyKind === "FINAL" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-4 w-4" />
            )}
            Generate Final Excel
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          {error}
        </div>
      )}

      {/* GST Totals */}
      <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
        {[
          ["Taxable Value", totals.taxable],
          ["CGST", totals.cgst],
          ["SGST / UTGST", totals.sgst],
          ["IGST", totals.igst],
          ["Cess", totals.cess],
          ["Grand Total", totals.grand],
        ].map(([label, val]) => (
          <div
            key={String(label)}
            className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
          >
            <div className="text-[11px] font-semibold uppercase text-slate-500">
              {label}
            </div>
            <div className="mt-1.5 text-lg font-bold text-slate-900">
              {formatINR(Number(val))}
            </div>
          </div>
        ))}
      </div>

      {/* Exports History */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 font-semibold text-slate-900">
          Generated Excel Workbooks (6 Sheets Each)
        </div>
        <div className="divide-y divide-slate-100">
          {exportsList.map((exp) => (
            <div
              key={exp.export_id}
              className="flex items-center justify-between px-5 py-3 text-sm"
            >
              <div className="flex items-center gap-3">
                <StatusBadge
                  value={exp.export_type === "FINAL" ? "COMPLETED" : "READY_FOR_REVIEW"}
                />
                <div>
                  <div className="font-semibold text-slate-800">
                    {exp.filename}
                  </div>
                  <div className="text-xs text-slate-500">
                    {exp.export_type} · {exp.export_id}
                  </div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void downloadExportFile(exp.export_id, batchId)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
              >
                <Download className="h-3.5 w-3.5" />
                Download .xlsx
              </button>
            </div>
          ))}
          {exportsList.length === 0 && (
            <div className="px-5 py-6 text-center text-sm text-slate-500">
              No Excel exports generated for this batch yet.
            </div>
          )}
        </div>
      </div>

      {/* Exceptions List */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
          <span className="font-semibold text-slate-900 flex items-center gap-2">
            <AlertCircle className="h-4 w-4 text-amber-500" />
            Validation Exceptions ({summary?.total_findings ?? 0})
          </span>
          <span className="text-xs text-slate-500">
            Errors: {summary?.error_count ?? 0} · Warnings:{" "}
            {summary?.warning_count ?? 0}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
              <tr>
                <th className="px-4 py-2.5">Invoice</th>
                <th className="px-4 py-2.5">Severity</th>
                <th className="px-4 py-2.5">Code</th>
                <th className="px-4 py-2.5">Field</th>
                <th className="px-4 py-2.5">Message</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {invoices.flatMap((inv) =>
                inv.validation_errors.map((f, idx) => (
                  <tr key={`${inv.invoice_id}-${idx}`}>
                    <td className="px-4 py-2.5 font-mono text-xs">
                      {inv.invoice_number || inv.source_filename}
                    </td>
                    <td className="px-4 py-2.5">
                      <StatusBadge value={f.severity} />
                    </td>
                    <td className="px-4 py-2.5 font-mono text-xs text-slate-700">
                      {f.code}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-slate-500">
                      {f.field || "—"}
                    </td>
                    <td className="px-4 py-2.5 text-xs text-slate-700">
                      {f.message}
                    </td>
                  </tr>
                ))
              )}
              {invoices.every((i) => i.validation_errors.length === 0) && (
                <tr>
                  <td
                    colSpan={5}
                    className="px-4 py-6 text-center text-sm text-slate-500"
                  >
                    No validation exceptions found in this batch.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

export default function ReportsPage() {
  return (
    <Suspense
      fallback={
        <div className="p-8 text-center text-sm text-slate-500">
          Loading reports...
        </div>
      }
    >
      <ReportsInner />
    </Suspense>
  );
}
