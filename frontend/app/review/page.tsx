"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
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
import type { BatchRecord, InvoiceRecord } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";

type FormState = Record<string, string>;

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
  const initialBatchId = params.get("batchId") || "";
  const initialInvoiceId = params.get("invoiceId") || "";

  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [batchId, setBatchId] = useState(initialBatchId);
  const [invoices, setInvoices] = useState<InvoiceRecord[]>([]);
  const [selectedId, setSelectedId] = useState(initialInvoiceId);
  const [sourceUrl, setSourceUrl] = useState<string>("");
  const [currentPage, setCurrentPage] = useState<number>(1);
  const [form, setForm] = useState<FormState>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listBatches()
      .then((list) => {
        setBatches(list);
        if (!batchId && list.length > 0) setBatchId(list[0].batch_id);
      })
      .catch((e) =>
        setError(e instanceof Error ? e.message : "Failed to load batches")
      );
  }, [batchId]);

  const loadInvoices = useCallback(
    async (bId: string, preferredInvId?: string) => {
      if (!bId) return;
      try {
        const list = await listBatchInvoices(bId);
        setInvoices(list);
        const target =
          list.find((i) => i.invoice_id === (preferredInvId || selectedId)) ||
          list[0];
        if (target) {
          setSelectedId(target.invoice_id);
          setForm(toFormState(target));
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load invoices");
      }
    },
    [selectedId]
  );

  useEffect(() => {
    if (batchId) loadInvoices(batchId, initialInvoiceId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [batchId]);

  const currentInvoice = useMemo(
    () => invoices.find((i) => i.invoice_id === selectedId) || null,
    [invoices, selectedId]
  );

  useEffect(() => {
    let active = true;
    setCurrentPage(1);
    if (!currentInvoice) {
      setSourceUrl("");
      return;
    }
    resolveInvoiceSourceUrl(currentInvoice.invoice_id)
      .then((url) => {
        if (active) setSourceUrl(url);
      })
      .catch(() => {
        if (active) setSourceUrl("");
      });
    return () => {
      active = false;
    };
  }, [currentInvoice]);

  function selectInvoice(inv: InvoiceRecord) {
    setSelectedId(inv.invoice_id);
    setForm(toFormState(inv));
    setNotice(null);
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
    if (!currentInvoice) return;
    const base = toFormState(currentInvoice);
    const updates: Record<string, string> = {};
    for (const [k, v] of Object.entries(form)) {
      if (v !== base[k]) {
        updates[k] = v;
      }
    }
    if (Object.keys(updates).length === 0) {
      setNotice("No modified fields to save.");
      return;
    }

    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await patchInvoiceCorrections(
        currentInvoice.invoice_id,
        currentInvoice.version,
        updates
      );
      setInvoices((prev) =>
        prev.map((i) => (i.invoice_id === updated.invoice_id ? updated : i))
      );
      setForm(toFormState(updated));
      setNotice(
        `Saved ${Object.keys(updates).length} correction(s) and re-ran GST validation.`
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save corrections");
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove() {
    if (!currentInvoice) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await approveInvoice(
        currentInvoice.invoice_id,
        currentInvoice.version
      );
      setInvoices((prev) =>
        prev.map((i) => (i.invoice_id === updated.invoice_id ? updated : i))
      );
      setNotice(`Invoice ${updated.invoice_id} approved.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Approval failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleFlag() {
    if (!currentInvoice) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await rejectInvoice(
        currentInvoice.invoice_id,
        currentInvoice.version,
        "Flagged for vendor clarification during review"
      );
      setInvoices((prev) =>
        prev.map((i) => (i.invoice_id === updated.invoice_id ? updated : i))
      );
      setNotice(`Invoice ${updated.invoice_id} flagged for follow-up.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Flagging failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleCompleteBatchReview() {
    if (!batchId) return;
    setBusy(true);
    setError(null);
    try {
      await completeBatchReview(batchId);
      await loadInvoices(batchId);
      setNotice("Batch review completed. Ready for Final Excel export.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not complete review");
    } finally {
      setBusy(false);
    }
  }

  const isImage = currentInvoice
    ? /\.(png|jpe?g)$/i.test(currentInvoice.source_filename)
    : false;

  return (
    <div className="space-y-4 max-w-[1600px] mx-auto">
      {/* Top Toolbar */}
      <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 flex-wrap">
          <select
            value={batchId}
            onChange={(e) => setBatchId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium"
          >
            {batches.length === 0 && <option value="">No batches</option>}
            {batches.map((b) => (
              <option key={b.batch_id} value={b.batch_id}>
                {b.batch_id} — {b.batch_name}
              </option>
            ))}
          </select>

          <div className="flex items-center gap-1.5 overflow-x-auto">
            {invoices.map((inv) => {
              const selected = inv.invoice_id === selectedId;
              return (
                <button
                  key={inv.invoice_id}
                  onClick={() => selectInvoice(inv)}
                  className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors whitespace-nowrap ${
                    selected
                      ? "border-indigo-500 bg-indigo-50 text-indigo-800"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {inv.invoice_number || inv.source_filename} ·{" "}
                  <span
                    className={
                      inv.validation_status === "FAILED"
                        ? "text-rose-600 font-bold"
                        : inv.validation_status === "WARNINGS"
                        ? "text-amber-600 font-bold"
                        : "text-emerald-600 font-bold"
                    }
                  >
                    {inv.validation_status}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={handleCompleteBatchReview}
            disabled={!batchId || busy}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
            Complete Batch Review
          </button>
          {batchId && (
            <Link
              href={`/reports/?batchId=${encodeURIComponent(batchId)}`}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Go to Excel Export →
            </Link>
          )}
        </div>
      </div>

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs font-medium text-emerald-800">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-medium text-rose-700">
          {error}
        </div>
      )}

      {!currentInvoice ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-500">
          Select or upload a batch to begin split-screen invoice review.
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          {/* LEFT PANE: Original Document Viewer */}
          <div className="lg:col-span-5 rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
            <div className="px-4 py-2.5 border-b border-slate-200 bg-slate-50 flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-800 truncate">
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
            <div className="h-[740px] bg-slate-100 flex items-center justify-center overflow-auto">
              {!sourceUrl ? (
                <div className="text-xs text-slate-400">Loading document preview...</div>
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
          <div className="lg:col-span-7 space-y-4">
            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-lg font-bold text-slate-900">
                      {currentInvoice.invoice_id}
                    </h2>
                    <StatusBadge value={currentInvoice.validation_status} />
                    <StatusBadge value={currentInvoice.review_status} />
                  </div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    Version {currentInvoice.version} · Provider:{" "}
                    {currentInvoice.extraction_provider} · Regime:{" "}
                    {currentInvoice.tax_regime}
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    onClick={handleSaveCorrections}
                    disabled={busy}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                  >
                    {busy ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Save className="h-3.5 w-3.5" />
                    )}
                    Save Corrections
                  </button>
                  <button
                    onClick={handleFlag}
                    disabled={busy}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100 disabled:opacity-50"
                  >
                    <Flag className="h-3.5 w-3.5" />
                    Flag
                  </button>
                  <button
                    onClick={handleApprove}
                    disabled={busy}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    <Check className="h-3.5 w-3.5" />
                    Approve
                  </button>
                </div>
              </div>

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
                      return (
                        <div key={key}>
                          <div className="flex items-center justify-between text-[11px] mb-1">
                            <span className="font-medium text-slate-600">
                              {label}
                            </span>
                            <span className="text-slate-400">
                              {correction ? (
                                <span className="text-emerald-700 font-semibold">
                                  Corrected (was {correction.extracted_value})
                                </span>
                              ) : conf !== undefined ? (
                                `${Math.round(conf * 100)}% conf`
                              ) : null}
                            </span>
                          </div>
                          <input
                            type="text"
                            value={form[key] ?? ""}
                            onChange={(e) =>
                              setForm((prev) => ({
                                ...prev,
                                [key]: e.target.value,
                              }))
                            }
                            className={`w-full rounded-lg border px-3 py-1.5 text-sm font-medium focus:outline-none focus:ring-2 ${
                              correction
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
                <AlertTriangle className="h-3.5 w-3.5 text-amber-500" />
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
                      <div>
                        <span className="font-mono font-semibold text-slate-800 mr-2">
                          {f.code}
                        </span>
                        <span className="text-slate-700">{f.message}</span>
                        {(f.expected_value || f.actual_value) && (
                          <div className="text-[11px] text-slate-500 mt-0.5">
                            Expected: {f.expected_value ?? "—"} · Actual:{" "}
                            {f.actual_value ?? "—"}
                          </div>
                        )}
                      </div>
                      <StatusBadge value={f.severity} />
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
                    <div key={idx} className="text-xs text-slate-600">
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
                      <th className="px-3 py-2">Pg</th>
                      <th className="px-3 py-2">Description / Category</th>
                      <th className="px-3 py-2">HSN/SAC</th>
                      <th className="px-3 py-2 text-right">Qty</th>
                      <th className="px-3 py-2 text-right">Taxable</th>
                      <th className="px-3 py-2 text-right">GST + Cess</th>
                      <th className="px-3 py-2 text-right">Total</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {currentInvoice.line_items.map((li) => {
                      const gst =
                        Number(li.cgst) +
                        Number(li.sgst) +
                        Number(li.igst) +
                        Number(li.cess);
                      return (
                        <tr key={li.line_item_id}>
                          <td className="px-3 py-2 text-slate-400">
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
                          <td className="px-3 py-2 font-mono">
                            {li.hsn_sac || "—"}
                          </td>
                          <td className="px-3 py-2 text-right">{li.quantity}</td>
                          <td className="px-3 py-2 text-right">
                            {formatINR(li.taxable_value)}
                          </td>
                          <td className="px-3 py-2 text-right">
                            {formatINR(gst)}
                          </td>
                          <td className="px-3 py-2 text-right font-semibold">
                            {formatINR(li.total)}
                          </td>
                        </tr>
                      );
                    })}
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
        <div className="p-8 text-center text-sm text-slate-500">
          Loading invoice review workspace...
        </div>
      }
    >
      <ReviewInner />
    </Suspense>
  );
}
