"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Flag,
  Loader2,
  RotateCcw,
  Save,
  Sparkles,
} from "lucide-react";
import {
  approveInvoice,
  completeBatchReview,
  formatINR,
  listBatches,
  listBatchInvoices,
  patchInvoiceCorrections,
  rejectInvoice,
  resolveInvoiceSourceUrl,
} from "@/lib/api";
import type { BatchRecord, InvoiceRecord } from "@/types";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";

type FormState = Record<string, string>;
type BusyAction = "save" | "flag" | "approve" | "complete" | null;

function toFormState(inv: InvoiceRecord): FormState {
  return {
    "vendor.name": inv.vendor.name || "",
    "vendor.gstin": inv.vendor.gstin || inv.vendor.gstin_raw || "",
    "buyer.name": inv.buyer.name || "",
    "buyer.gstin": inv.buyer.gstin || inv.buyer.gstin_raw || "",
    invoice_number: inv.invoice_number || "",
    invoice_date: inv.invoice_date || "",
    due_date: inv.due_date || "",
    place_of_supply: inv.place_of_supply || "",
    "tax.taxable_value": inv.tax.taxable_value || "0.00",
    "tax.cgst": inv.tax.cgst || "0.00",
    "tax.sgst": inv.tax.sgst || "0.00",
    "tax.igst": inv.tax.igst || "0.00",
    "tax.cess": inv.tax.cess || "0.00",
    "tax.other_charges": inv.tax.other_charges || "0.00",
    "tax.round_off": inv.tax.round_off || "0.00",
    "tax.grand_total": inv.tax.grand_total || "0.00",
  };
}

const FIELD_GROUPS: { label: string; fields: [string, string][] }[] = [
  {
    label: "Vendor & Buyer Details",
    fields: [
      ["vendor.name", "Vendor Name"],
      ["vendor.gstin", "Vendor GSTIN"],
      ["buyer.name", "Buyer Name"],
      ["buyer.gstin", "Buyer GSTIN"],
    ],
  },
  {
    label: "Invoice Header",
    fields: [
      ["invoice_number", "Invoice Number"],
      ["invoice_date", "Invoice Date (YYYY-MM-DD)"],
      ["due_date", "Due Date (YYYY-MM-DD)"],
      ["place_of_supply", "Place of Supply"],
    ],
  },
  {
    label: "GST & Financial Breakdown (INR)",
    fields: [
      ["tax.taxable_value", "Taxable Value"],
      ["tax.cgst", "CGST"],
      ["tax.sgst", "SGST"],
      ["tax.igst", "IGST"],
      ["tax.cess", "Cess"],
      ["tax.other_charges", "Other Charges"],
      ["tax.round_off", "Round Off"],
      ["tax.grand_total", "Grand Total"],
    ],
  },
];

function ReviewInner() {
  const params = useSearchParams();
  const toast = useToast();
  const initialBatchId = params.get("batchId") || "";
  const initialInvoiceId = params.get("invoiceId") || "";

  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(true);
  const [batchId, setBatchId] = useState(initialBatchId);
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [loadingInvoices, setLoadingInvoices] = useState(false);
  const [selectedId, setSelectedId] = useState(initialInvoiceId);
  const [sourceUrl, setSourceUrl] = useState<string>("");
  const [loadingSource, setLoadingSource] = useState(false);
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [form, setForm] = useState<FormState>({});
  const [busyAction, setBusyAction] = useState<BusyAction>(null);
  const [error, setError] = useState<string | null>(null);

  const wasExtractingRef = useRef(false);
  const isDirtyRef = useRef(false);
  const selectedIdRef = useRef(selectedId);
  selectedIdRef.current = selectedId;

  // Sync URL query param when navigating between batches
  useEffect(() => {
    if (initialBatchId && initialBatchId !== batchId) {
      setBatchId(initialBatchId);
      setSelectedId(initialInvoiceId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialBatchId, initialInvoiceId]);

  const refreshBatches = useCallback(async () => {
    try {
      const list = await listBatches();
      setBatches(list);
      setBatchId((prev) => prev || list[0]?.batch_id || "");
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to load batches";
      setError(msg);
      toast.error(msg, "Batch load failed");
    } finally {
      setLoadingBatches(false);
    }
  }, [toast]);

  useEffect(() => {
    void refreshBatches();
  }, [refreshBatches]);

  const loadInvoices = useCallback(
    async (bId: string, opts?: { preferredInvId?: string; silent?: boolean }) => {
      if (!bId) {
        setInvoices([]);
        setSelectedId("");
        setForm({});
        return;
      }
      if (!opts?.silent) {
        setLoadingInvoices(true);
      }
      try {
        const list = await listBatchInvoices(bId);
        setInvoices(list);
        const preferred = opts?.preferredInvId || selectedIdRef.current;
        const target =
          list.find((i) => i.invoice_id === preferred) || list[0];
        if (target) {
          setSelectedId(target.invoice_id);
          if (!opts?.silent || !isDirtyRef.current) {
            setForm(toFormState(target));
          }
        } else {
          setSelectedId("");
          setForm({});
        }
        setError(null);
      } catch (e) {
        if (!opts?.silent) {
          const msg = e instanceof Error ? e.message : "Failed to load invoices";
          setError(msg);
          toast.error(msg, "Invoice load failed");
        }
      } finally {
        if (!opts?.silent) {
          setLoadingInvoices(false);
        }
      }
    },
    [toast]
  );

  useEffect(() => {
    if (batchId) {
      wasExtractingRef.current = false;
      void loadInvoices(batchId, { preferredInvId: initialInvoiceId });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batchId]);

  const selectedBatch = useMemo(
    () => batches.find((b) => b.batch_id === batchId) || null,
    [batches, batchId]
  );

  const isExtracting = useMemo(() => {
    if (!batchId) return false;
    const activeInvoices = invoices.some(
      (i) => i.status === "UPLOADED" || i.status === "PROCESSING"
    );
    return (
      activeInvoices ||
      selectedBatch?.status === "PROCESSING" ||
      selectedBatch?.status === "UPLOADING"
    );
  }, [batchId, invoices, selectedBatch]);

  // Poll automatically while AWS Textract / Bedrock / Groq extraction is running
  useEffect(() => {
    if (!batchId) return;
    if (isExtracting) {
      wasExtractingRef.current = true;
      const timer = window.setInterval(() => {
        void loadInvoices(batchId, { silent: true });
        void listBatches().then(setBatches).catch(() => {});
      }, 2500);
      return () => window.clearInterval(timer);
    }
    if (wasExtractingRef.current) {
      wasExtractingRef.current = false;
      toast.success(
        `Batch ${batchId} extraction complete — fields are ready for review.`,
        "Extraction finished"
      );
    }
  }, [batchId, isExtracting, loadInvoices, toast]);

  const currentInvoice = useMemo(
    () => invoices.find((i) => i.invoice_id === selectedId) || null,
    [invoices, selectedId]
  );

  const baseForm = useMemo(
    () => (currentInvoice ? toFormState(currentInvoice) : {}),
    [currentInvoice]
  );

  const dirtyFields = useMemo(() => {
    if (!currentInvoice) return {} as Record<string, string>;
    const diff: Record<string, string> = {};
    for (const [k, v] of Object.entries(form)) {
      if (v !== (baseForm[k] ?? "")) {
        diff[k] = v;
      }
    }
    return diff;
  }, [currentInvoice, form, baseForm]);

  const isDirty = Object.keys(dirtyFields).length > 0;
  isDirtyRef.current = isDirty;

  useEffect(() => {
    let active = true;
    setCurrentPage(1);
    if (!currentInvoice) {
      setSourceUrl("");
      setLoadingSource(false);
      return;
    }
    setLoadingSource(true);
    resolveInvoiceSourceUrl(currentInvoice.invoice_id)
      .then((url) => {
        if (active) setSourceUrl(url);
      })
      .catch(() => {
        if (active) setSourceUrl("");
      })
      .finally(() => {
        if (active) setLoadingSource(false);
      });
    return () => {
      active = false;
    };
  }, [currentInvoice]);

  function selectInvoice(inv: InvoiceRecord) {
    setSelectedId(inv.invoice_id);
    setForm(toFormState(inv));
    setError(null);
  }

  const calculatedTotal = useMemo(() => {
    const num = (k: string) => Number(form[k] || 0);
    return (
      num("tax.taxable_value") +
      num("tax.cgst") +
      num("tax.sgst") +
      num("tax.igst") +
      num("tax.cess") +
      num("tax.other_charges") +
      num("tax.round_off")
    );
  }, [form]);

  const extractedTotal = Number(form["tax.grand_total"] || 0);
  const variance = extractedTotal - calculatedTotal;

  async function handleSaveCorrections() {
    if (!currentInvoice || !isDirty) return;
    setBusyAction("save");
    setError(null);
    try {
      const updated = await patchInvoiceCorrections(
        currentInvoice.invoice_id,
        currentInvoice.version,
        dirtyFields
      );
      setInvoices((prev) =>
        prev.map((i) => (i.invoice_id === updated.invoice_id ? updated : i))
      );
      setForm(toFormState(updated));
      toast.success(
        `Saved ${Object.keys(dirtyFields).length} correction(s) and re-ran GST validation.`,
        "Corrections saved"
      );
      void listBatches().then(setBatches).catch(() => {});
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Failed to save corrections";
      setError(msg);
      toast.error(msg, "Save failed");
    } finally {
      setBusyAction(null);
    }
  }

  function handleDiscardChanges() {
    if (!currentInvoice) return;
    setForm(toFormState(currentInvoice));
    toast.info("Reverted unsaved field edits.");
  }

  async function handleApprove() {
    if (!currentInvoice) return;
    setBusyAction("approve");
    setError(null);
    try {
      const updated = await approveInvoice(
        currentInvoice.invoice_id,
        currentInvoice.version
      );
      setInvoices((prev) =>
        prev.map((i) => (i.invoice_id === updated.invoice_id ? updated : i))
      );
      toast.success(
        `Invoice ${updated.invoice_number || updated.invoice_id} approved.`,
        "Invoice approved"
      );
      void listBatches().then(setBatches).catch(() => {});
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Approval failed";
      setError(msg);
      toast.error(msg, "Approval failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleFlag() {
    if (!currentInvoice) return;
    setBusyAction("flag");
    setError(null);
    try {
      const updated = await rejectInvoice(
        currentInvoice.invoice_id,
        currentInvoice.version,
        "Flagged for vendor clarification during review"
      );
      setInvoices((prev) =>
        prev.map((i) => (i.invoice_id === updated.invoice_id ? updated : i))
      );
      toast.warning(
        `Invoice ${updated.invoice_number || updated.invoice_id} flagged for vendor follow-up.`,
        "Invoice flagged"
      );
      void listBatches().then(setBatches).catch(() => {});
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Flagging failed";
      setError(msg);
      toast.error(msg, "Flagging failed");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleCompleteBatchReview() {
    if (!batchId) return;
    setBusyAction("complete");
    setError(null);
    try {
      await completeBatchReview(batchId);
      await loadInvoices(batchId, { silent: true });
      await listBatches().then(setBatches).catch(() => {});
      toast.success(
        "Batch review finalized. Ready for Final Excel export.",
        "Review completed"
      );
    } catch (e) {
      const msg = e instanceof Error ? e.message : "Could not complete review";
      setError(msg);
      toast.error(msg, "Complete review failed");
    } finally {
      setBusyAction(null);
    }
  }

  const isBusy = busyAction !== null;
  const isApproved =
    currentInvoice?.review_status === "APPROVED" &&
    (currentInvoice.status === "APPROVED" ||
      currentInvoice.status === "FINALIZED");
  const isFlagged = currentInvoice?.review_status === "REJECTED";
  const isExtractionFailed = currentInvoice?.status === "FAILED";

  const canSave = Boolean(currentInvoice && isDirty && !isExtracting && !isBusy);
  const canApprove = Boolean(
    currentInvoice &&
      !isExtracting &&
      !isBusy &&
      !isDirty &&
      !isExtractionFailed &&
      !isApproved
  );
  const canFlag = Boolean(
    currentInvoice && !isExtracting && !isBusy && !isFlagged
  );
  const batchAlreadyCompleted =
    (selectedBatch?.status === "REVIEW_COMPLETED" ||
      selectedBatch?.status === "COMPLETED") &&
    !invoices.some((i) => i.status === "APPROVED");
  const canCompleteBatch = Boolean(
    batchId &&
      !isExtracting &&
      !isBusy &&
      !isDirty &&
      invoices.length > 0 &&
      !batchAlreadyCompleted
  );

  const readyCount = invoices.filter(
    (i) => i.status !== "UPLOADED" && i.status !== "PROCESSING"
  ).length;

  const isImage = currentInvoice
    ? /\.(png|jpe?g)$/i.test(currentInvoice.source_filename)
    : false;

  const approveTitle = isDirty
    ? "Save your edits first before approving"
    : isExtractionFailed
    ? "Cannot approve a failed extraction"
    : isApproved
    ? "Invoice already approved"
    : "Approve invoice for Final Excel export";

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      {/* Top Toolbar */}
      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm flex flex-col xl:flex-row xl:items-center xl:justify-between gap-3">
        <div className="flex flex-col sm:flex-row sm:items-center gap-2.5 min-w-0 flex-1">
          <select
            value={batchId}
            disabled={loadingBatches || isBusy}
            onChange={(e) => {
              setSelectedId("");
              setBatchId(e.target.value);
            }}
            className="w-full sm:w-auto max-w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium truncate disabled:bg-slate-50"
          >
            {loadingBatches && <option value="">Loading batches...</option>}
            {!loadingBatches && batches.length === 0 && (
              <option value="">No batches available</option>
            )}
            {batches.map((b) => (
              <option key={b.batch_id} value={b.batch_id}>
                {b.batch_id} — {b.batch_name}
              </option>
            ))}
          </select>

          <div className="flex items-center gap-1.5 overflow-x-auto min-w-0 pb-1 sm:pb-0">
            {invoices.map((inv) => {
              const selected = inv.invoice_id === selectedId;
              const stillRunning =
                inv.status === "UPLOADED" || inv.status === "PROCESSING";
              return (
                <button
                  key={inv.invoice_id}
                  type="button"
                  onClick={() => selectInvoice(inv)}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap shrink-0 inline-flex items-center gap-1.5 ${
                    selected
                      ? "border-indigo-500 bg-indigo-50 text-indigo-800"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {stillRunning && (
                    <Loader2 className="h-3 w-3 animate-spin text-indigo-500" />
                  )}
                  <span>{inv.invoice_number || inv.source_filename}</span>
                  <span>·</span>
                  <span
                    className={
                      stillRunning
                        ? "text-indigo-600 font-bold"
                        : inv.validation_status === "FAILED"
                        ? "text-rose-600 font-bold"
                        : inv.validation_status === "WARNINGS"
                        ? "text-amber-600 font-bold"
                        : "text-emerald-600 font-bold"
                    }
                  >
                    {stillRunning ? inv.status : inv.validation_status}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={handleCompleteBatchReview}
            disabled={!canCompleteBatch}
            title={
              isDirty
                ? "Save or discard unsaved edits first"
                : batchAlreadyCompleted
                ? "Batch review already completed"
                : "Mark approved invoices as finalized"
            }
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-45 disabled:cursor-not-allowed"
          >
            {busyAction === "complete" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-400" />
            ) : (
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
            )}
            {busyAction === "complete"
              ? "Finalizing Review..."
              : batchAlreadyCompleted
              ? "Batch Review Completed"
              : "Complete Batch Review"}
          </button>
          {batchId && (
            <Link
              href={`/reports/?batchId=${encodeURIComponent(batchId)}`}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 whitespace-nowrap"
            >
              Go to Excel Export →
            </Link>
          )}
        </div>
      </div>

      {isExtracting && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 flex items-center gap-3 text-xs text-indigo-800">
          <Loader2 className="h-4 w-4 animate-spin text-indigo-600 shrink-0" />
          <div>
            <span className="font-semibold">
              Extracting &amp; validating invoices in AWS ({readyCount}/
              {invoices.length || selectedBatch?.total_files || 0} ready)...
            </span>{" "}
            Fields will populate automatically as Textract &amp; Groq finish.
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}

      {loadingBatches || loadingInvoices ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 shadow-sm flex flex-col items-center justify-center gap-3 text-center">
          <Loader2 className="h-7 w-7 animate-spin text-indigo-600" />
          <div>
            <div className="text-sm font-semibold text-slate-800">
              Loading extracted invoices and validation results...
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              Fetching line items, GST checks, and source previews.
            </div>
          </div>
        </div>
      ) : !currentInvoice ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-500">
          Select or upload a batch to begin split-screen invoice review.
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          {/* LEFT PANE: Original Document Viewer */}
          <div className="lg:col-span-5 rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden min-w-0">
            <div className="px-4 py-2.5 border-b border-slate-200 bg-slate-50 flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-slate-800 truncate min-w-0">
                {currentInvoice.source_filename}
              </span>
              <div className="flex items-center gap-2 shrink-0">
                {!isImage && currentInvoice.page_count > 1 && (
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      disabled={currentPage <= 1}
                      onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                      className="rounded border border-slate-300 bg-white p-0.5 disabled:opacity-40"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" />
                    </button>
                    <span className="text-slate-600 font-medium">
                      Page {currentPage}/{currentInvoice.page_count}
                    </span>
                    <button
                      type="button"
                      disabled={currentPage >= currentInvoice.page_count}
                      onClick={() =>
                        setCurrentPage((p) =>
                          Math.min(currentInvoice.page_count, p + 1)
                        )
                      }
                      className="rounded border border-slate-300 bg-white p-0.5 disabled:opacity-40"
                    >
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                )}
                {isImage || currentInvoice.page_count <= 1 ? (
                  <span className="text-slate-500">
                    Pages: {currentInvoice.page_count}
                  </span>
                ) : null}
              </div>
            </div>
            <div className="h-[420px] sm:h-[540px] lg:h-[700px] bg-slate-100 flex items-center justify-center overflow-auto">
              {loadingSource ? (
                <div className="flex flex-col items-center gap-2 text-xs text-slate-500">
                  <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
                  Loading document preview...
                </div>
              ) : !sourceUrl ? (
                <div className="text-xs text-slate-400 px-4 text-center">
                  Document preview unavailable.
                </div>
              ) : isImage ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={sourceUrl}
                  alt={currentInvoice.source_filename}
                  className="max-w-full max-h-full object-contain p-2"
                />
              ) : (
                <iframe
                  key={`${currentInvoice.invoice_id}-p${currentPage}`}
                  src={`${sourceUrl}#page=${currentPage}`}
                  title={currentInvoice.source_filename}
                  className="w-full h-full border-0"
                />
              )}
            </div>
          </div>

          {/* RIGHT PANE: Extracted Data, Validation, Totals & Corrections */}
          <div className="lg:col-span-7 space-y-4 min-w-0">
            <div className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base sm:text-lg font-bold text-slate-900 break-all">
                      {currentInvoice.invoice_id}
                    </h2>
                    <StatusBadge value={currentInvoice.validation_status} />
                    <StatusBadge value={currentInvoice.review_status} />
                    {isDirty && (
                      <span className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                        Unsaved edits ({Object.keys(dirtyFields).length})
                      </span>
                    )}
                  </div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    Version {currentInvoice.version} · Provider:{" "}
                    {currentInvoice.extraction_provider} · Regime:{" "}
                    {currentInvoice.tax_regime}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {isDirty && (
                    <button
                      type="button"
                      onClick={handleDiscardChanges}
                      disabled={isBusy}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Discard
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={handleSaveCorrections}
                    disabled={!canSave}
                    title={
                      isDirty
                        ? "Save edited fields and re-run GST validation"
                        : "Edit a field to enable saving"
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    {busyAction === "save" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Save className="h-3.5 w-3.5" />
                    )}
                    {busyAction === "save" ? "Saving..." : "Save Corrections"}
                  </button>
                  <button
                    type="button"
                    onClick={handleFlag}
                    disabled={!canFlag}
                    title={
                      isFlagged
                        ? "Invoice is already flagged"
                        : "Flag invoice for vendor clarification"
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    {busyAction === "flag" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Flag className="h-3.5 w-3.5" />
                    )}
                    {busyAction === "flag"
                      ? "Flagging..."
                      : isFlagged
                      ? "Flagged"
                      : "Flag"}
                  </button>
                  <button
                    type="button"
                    onClick={handleApprove}
                    disabled={!canApprove}
                    title={approveTitle}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-45 disabled:cursor-not-allowed"
                  >
                    {busyAction === "approve" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Check className="h-3.5 w-3.5" />
                    )}
                    {busyAction === "approve"
                      ? "Approving..."
                      : isApproved
                      ? "Approved"
                      : "Approve"}
                  </button>
                </div>
              </div>

              {isExtractionFailed && currentInvoice.failure_reason && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
                  <span className="font-semibold">Extraction Failed:</span>{" "}
                  {currentInvoice.failure_reason}
                </div>
              )}

              {/* Calculated vs Extracted Total Strip */}
              <div
                className={`rounded-lg border p-3 flex flex-wrap items-center justify-between gap-2 text-xs ${
                  Math.abs(variance) > 0.5
                    ? "border-rose-200 bg-rose-50 text-rose-800"
                    : "border-emerald-200 bg-emerald-50 text-emerald-800"
                }`}
              >
                <div>
                  <span className="font-semibold">Calculated Total:</span>{" "}
                  {formatINR(calculatedTotal)}
                </div>
                <div>
                  <span className="font-semibold">Extracted Grand Total:</span>{" "}
                  {formatINR(extractedTotal)}
                </div>
                <div className="font-bold">
                  Variance: {formatINR(variance)}
                </div>
              </div>

              {/* Editable Field Groups */}
              {FIELD_GROUPS.map((group) => (
                <div key={group.label} className="space-y-2">
                  <div className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                    {group.label}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    {group.fields.map(([key, label]) => {
                      const isUncertain =
                        currentInvoice.uncertain_fields.includes(key);
                      const correction = currentInvoice.corrections[key];
                      const conf = currentInvoice.confidence[key];
                      const fieldDirty = form[key] !== (baseForm[key] ?? "");
                      return (
                        <div key={key} className="min-w-0">
                          <div className="flex items-center justify-between gap-2 text-[11px] mb-1">
                            <span className="font-medium text-slate-600 truncate">
                              {label}
                            </span>
                            <span className="text-slate-400 shrink-0 truncate max-w-[55%]">
                              {fieldDirty ? (
                                <span className="text-indigo-600 font-semibold">
                                  Modified
                                </span>
                              ) : correction ? (
                                <span className="text-emerald-700 font-semibold">
                                  Corrected (was {correction.extracted_value || "empty"})
                                </span>
                              ) : conf !== undefined ? (
                                `${Math.round(conf * 100)}% conf`
                              ) : null}
                            </span>
                          </div>
                          <input
                            type="text"
                            disabled={isBusy || isExtracting}
                            value={form[key] ?? ""}
                            onChange={(e) =>
                              setForm((prev) => ({
                                ...prev,
                                [key]: e.target.value,
                              }))
                            }
                            className={`w-full rounded-lg border px-3 py-1.5 text-sm font-medium focus:outline-none focus:ring-2 disabled:bg-slate-50 ${
                              fieldDirty
                                ? "border-indigo-400 bg-indigo-50/30 focus:ring-indigo-100"
                                : correction
                                ? "border-emerald-300 bg-emerald-50/40 focus:ring-emerald-100"
                                : isUncertain
                                ? "border-amber-400 bg-amber-50/60 focus:ring-amber-100"
                                : "border-slate-300 bg-white focus:ring-indigo-100"
                            }`}
                          />
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>

            {/* Validation Findings */}
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2">
              <div className="text-xs font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                Validation Findings ({currentInvoice.validation_errors.length})
              </div>
              {currentInvoice.validation_errors.length === 0 ? (
                <div className="text-xs text-emerald-700 font-medium">
                  All deterministic GSTIN and arithmetic checks passed.
                </div>
              ) : (
                <div className="space-y-1.5">
                  {currentInvoice.validation_errors.map((f, idx) => (
                    <div
                      key={`${f.code}-${idx}`}
                      className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs flex items-start justify-between gap-3"
                    >
                      <div className="min-w-0 flex-1 break-words">
                        <span className="font-mono font-semibold text-slate-800 mr-2">
                          {f.code}
                        </span>
                        <span className="text-slate-700">{f.message}</span>
                        {(f.expected_value || f.actual_value) && (
                          <div className="text-[11px] text-slate-500 mt-0.5 break-all">
                            Expected: {f.expected_value ?? "—"} · Actual:{" "}
                            {f.actual_value ?? "—"}
                          </div>
                        )}
                      </div>
                      <span className="shrink-0">
                        <StatusBadge value={f.severity} />
                      </span>
                    </div>
                  ))}
                </div>
              )}

              {currentInvoice.ai_suggestions.length > 0 && (
                <div className="pt-2 border-t border-slate-100 space-y-1">
                  <div className="text-xs font-semibold text-indigo-700 flex items-center gap-1">
                    <Sparkles className="h-3.5 w-3.5" />
                    AI Review Suggestions
                  </div>
                  {currentInvoice.ai_suggestions.map((s, idx) => (
                    <div key={idx} className="text-xs text-slate-600 break-words">
                      <span className="font-semibold">{s.field}:</span>{" "}
                      {s.suggested_value} ({s.rationale})
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Line Items Table */}
            <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
              <div className="px-4 py-2.5 border-b border-slate-200 text-xs font-bold uppercase tracking-wider text-slate-500">
                Line Items ({currentInvoice.line_items.length})
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-3 py-2 whitespace-nowrap">Pg</th>
                      <th className="px-3 py-2 min-w-[180px]">Description / Category</th>
                      <th className="px-3 py-2 whitespace-nowrap">HSN/SAC</th>
                      <th className="px-3 py-2 text-right whitespace-nowrap">Qty</th>
                      <th className="px-3 py-2 text-right whitespace-nowrap">Taxable</th>
                      <th className="px-3 py-2 text-right whitespace-nowrap">GST + Cess</th>
                      <th className="px-3 py-2 text-right whitespace-nowrap">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {currentInvoice.line_items.length === 0 ? (
                      <tr>
                        <td
                          colSpan={7}
                          className="px-3 py-6 text-center text-slate-400"
                        >
                          No line items extracted.
                        </td>
                      </tr>
                    ) : (
                      currentInvoice.line_items.map((li) => {
                        const gst =
                          Number(li.cgst) +
                          Number(li.sgst) +
                          Number(li.igst) +
                          Number(li.cess);
                        return (
                          <tr key={li.line_item_id}>
                            <td className="px-3 py-2 text-slate-400 whitespace-nowrap">
                              p.{li.page_number}
                            </td>
                            <td className="px-3 py-2">
                              <div className="font-medium text-slate-800">
                                {li.description}
                              </div>
                              {li.expense_category && (
                                <div className="text-[11px] text-indigo-600">
                                  {li.expense_category}
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-2 font-mono whitespace-nowrap">
                              {li.hsn_sac || "—"}
                            </td>
                            <td className="px-3 py-2 text-right whitespace-nowrap">
                              {li.quantity}
                            </td>
                            <td className="px-3 py-2 text-right whitespace-nowrap">
                              {formatINR(li.taxable_value)}
                            </td>
                            <td className="px-3 py-2 text-right whitespace-nowrap">
                              {formatINR(gst)}
                            </td>
                            <td className="px-3 py-2 text-right font-semibold whitespace-nowrap">
                              {formatINR(li.total)}
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ReviewPage() {
  return (
    <Suspense
      fallback={
        <div className="p-12 flex flex-col items-center justify-center gap-2 text-sm text-slate-500">
          <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
          Loading invoice review workspace...
        </div>
      }
    >
      <ReviewInner />
    </Suspense>
  );
}
