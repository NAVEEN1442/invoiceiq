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
} from "@/types";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";

function ReportsInner() {
  const params = useSearchParams();
  const toast = useToast();
  const initialBatch = params.get("batchId") || "";

  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(true);
  const [batchId, setBatchId] = useState(initialBatch);
  const [loadingReport, setLoadingReport] = useState(false);
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [summary, setSummary] = useState<ExceptionSummary | null>(null);
  const [exportsList, setExportsList] = useState<ExportJobRecord[]>([]);
  const [busyKind, setBusyKind] = useState<"DRAFT" | "FINAL" | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (initialBatch && initialBatch !== batchId) {
      setBatchId(initialBatch);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialBatch]);

  useEffect(() => {
    let active = true;
    setLoadingBatches(true);
    listBatches()
      .then((list) => {
        if (!active) return;
        setBatches(list);
        setBatchId((prev) => prev || list[0]?.batch_id || "");
      })
      .catch((e) => {
        if (!active) return;
        const msg = e instanceof Error ? e.message : "Failed to load batches";
        setError(msg);
        toast.error(msg, "Could not load batches");
      })
      .finally(() => {
        if (active) setLoadingBatches(false);
      });
    return () => {
      active = false;
    };
  }, [toast]);

  const loadBatchReport = useCallback(
    async (id: string) => {
      if (!id) {
        setSummary(null);
        setInvoices([]);
        setExportsList([]);
        return;
      }
      setLoadingReport(true);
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
        const msg =
          e instanceof Error ? e.message : "Failed to load report data";
        setError(msg);
        toast.error(msg, "Report load failed");
      } finally {
        setLoadingReport(false);
      }
    },
    [toast]
  );

  useEffect(() => {
    if (batchId) void loadBatchReport(batchId);
  }, [batchId, loadBatchReport]);

  async function handleExport(kind: "DRAFT" | "FINAL") {
    if (!batchId) return;
    setBusyKind(kind);
    setError(null);
    try {
      const job = await generateExport(batchId, kind);
      await loadBatchReport(batchId);
      toast.success(
        `${kind === "FINAL" ? "Final" : "Draft"} workbook ${job.filename} is ready to download.`,
        "Excel workbook generated"
      );
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Export failed";
      setError(msg);
      toast.error(msg, "Export failed");
    } finally {
      setBusyKind(null);
    }
  }

  async function handleDownload(exp: ExportJobRecord) {
    if (!batchId) return;
    setDownloadingId(exp.export_id);
    try {
      await downloadExportFile(exp.export_id, batchId);
      toast.info(`Opened download for ${exp.filename}.`);
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Download failed";
      toast.error(msg, "Download failed");
    } finally {
      setDownloadingId(null);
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

  const isLoading = loadingBatches || loadingReport;

  return (
    <div className="space-y-6 max-w-7xl mx-auto">
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900">
            GST Summary, Exceptions &amp; Excel Exports
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-0.5">
            Download Draft workbooks right after extraction or Final Reviewed
            workbooks after human sign-off.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5 w-full lg:w-auto">
          <select
            value={batchId}
            disabled={loadingBatches || busyKind !== null}
            onChange={(e) => setBatchId(e.target.value)}
            className="w-full sm:w-auto max-w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium truncate disabled:bg-slate-50"
          >
            {loadingBatches && <option value="">Loading batches...</option>}
            {!loadingBatches && batches.length === 0 && (
              <option value="">No batches</option>
            )}
            {batches.map((b) => (
              <option key={b.batch_id} value={b.batch_id}>
                {b.batch_id} — {b.batch_name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => handleExport("DRAFT")}
            disabled={!batchId || busyKind !== null || isLoading}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs sm:text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed flex-1 sm:flex-initial whitespace-nowrap"
          >
            {busyKind === "DRAFT" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-4 w-4 text-sky-600" />
            )}
            {busyKind === "DRAFT"
              ? "Generating Draft..."
              : "Generate Draft Excel"}
          </button>

          <button
            type="button"
            onClick={() => handleExport("FINAL")}
            disabled={!batchId || busyKind !== null || isLoading}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs sm:text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed flex-1 sm:flex-initial whitespace-nowrap"
          >
            {busyKind === "FINAL" ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FileSpreadsheet className="h-4 w-4" />
            )}
            {busyKind === "FINAL"
              ? "Generating Final..."
              : "Generate Final Excel"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs sm:text-sm text-rose-700">
          {error}
        </div>
      )}

      {isLoading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 shadow-sm flex flex-col items-center justify-center gap-3 text-center">
          <Loader2 className="h-7 w-7 animate-spin text-indigo-600" />
          <div>
            <div className="text-sm font-semibold text-slate-800">
              Loading GST summary, exceptions, and Excel exports...
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              Aggregating tax components and generated workbooks for{" "}
              {batchId || "your workspace"}.
            </div>
          </div>
        </div>
      ) : !batchId ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          Select or create an invoice batch first to view GST totals and Excel
          exports.
        </div>
      ) : (
        <>
          {/* GST Totals */}
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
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
                className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm min-w-0"
              >
                <div className="text-[11px] font-semibold uppercase text-slate-500 truncate">
                  {label}
                </div>
                <div className="mt-1.5 text-base sm:text-lg font-bold text-slate-900 truncate">
                  {formatINR(Number(val))}
                </div>
              </div>
            ))}
          </div>

          {/* Exports History */}
          <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="px-4 sm:px-5 py-3.5 border-b border-slate-200 font-semibold text-slate-900">
              Generated Excel Workbooks (6 Sheets Each)
            </div>
            <div className="divide-y divide-slate-100">
              {exportsList.map((exp) => (
                <div
                  key={exp.export_id}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 sm:px-5 py-3 text-sm"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="shrink-0">
                      <StatusBadge
                        value={
                          exp.export_type === "FINAL"
                            ? "COMPLETED"
                            : "READY_FOR_REVIEW"
                        }
                      />
                    </span>
                    <div className="min-w-0">
                      <div className="font-semibold text-slate-800 truncate">
                        {exp.filename}
                      </div>
                      <div className="text-xs text-slate-500 truncate">
                        {exp.export_type} · {exp.export_id}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    disabled={downloadingId === exp.export_id}
                    onClick={() => void handleDownload(exp)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 shrink-0"
                  >
                    {downloadingId === exp.export_id ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                    {downloadingId === exp.export_id
                      ? "Preparing..."
                      : "Download .xlsx"}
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
            <div className="px-4 sm:px-5 py-3.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-slate-900 flex items-center gap-2">
                <AlertCircle className="h-4 w-4 text-amber-500 shrink-0" />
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
                    <th className="px-4 py-2.5 whitespace-nowrap">Invoice</th>
                    <th className="px-4 py-2.5 whitespace-nowrap">Severity</th>
                    <th className="px-4 py-2.5 whitespace-nowrap">Code</th>
                    <th className="px-4 py-2.5 whitespace-nowrap">Field</th>
                    <th className="px-4 py-2.5 min-w-[240px]">Message</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {invoices.flatMap((inv) =>
                    inv.validation_errors.map((f, idx) => (
                      <tr key={`${inv.invoice_id}-${idx}`}>
                        <td className="px-4 py-2.5 font-mono text-xs whitespace-nowrap">
                          {inv.invoice_number || inv.source_filename}
                        </td>
                        <td className="px-4 py-2.5 whitespace-nowrap">
                          <StatusBadge value={f.severity} />
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-slate-700 whitespace-nowrap">
                          {f.code}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-slate-500 whitespace-nowrap">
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
        </>
      )}
    </div>
  );
}

export default function ReportsPage() {
  return (
    <Suspense
      fallback={
        <div className="p-12 flex flex-col items-center justify-center gap-2 text-sm text-slate-500">
          <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
          Loading reports...
        </div>
      }
    >
      <ReportsInner />
    </Suspense>
  );
}
