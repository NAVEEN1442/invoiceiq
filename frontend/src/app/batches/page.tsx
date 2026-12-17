"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  FileText,
  FolderUp,
  Loader2,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import {
  completeBatchProcessing,
  createBatch,
  listBatches,
  uploadBatchFiles,
} from "@/lib/api";
import type { BatchRecord } from "@/types";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { useToast } from "@/components/ui/ToastProvider";

const MAX_FILES = 50;

export default function BatchesPage() {
  const router = useRouter();
  const toast = useToast();
  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [loadingBatches, setLoadingBatches] = useState(true);
  const [batchName, setBatchName] = useState("December GST Vendor Invoices");
  const [files, setFiles] = useState<File[]>([]);
  const [enableAi, setEnableAi] = useState(true);
  const [dragActive, setDragActive] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitLabel, setSubmitLabel] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoadingBatches(true);
    try {
      const data = await listBatches();
      setBatches(data);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to load batches";
      setError(msg);
      toast.error(msg, "Could not load batches");
    } finally {
      setLoadingBatches(false);
    }
  }, [toast]);

  useEffect(() => {
    load();
  }, [load]);

  function addFiles(incoming: FileList | null) {
    if (!incoming) return;
    setError(null);
    const arr = Array.from(incoming);
    const allowed = arr.filter((f) => /\.(pdf|png|jpe?g)$/i.test(f.name));
    const skipped = arr.length - allowed.length;
    if (skipped > 0) {
      toast.warning(
        `Skipped ${skipped} unsupported file(s). Only PDF, JPG, and PNG are allowed.`
      );
    }
    const merged = [...files, ...allowed].slice(0, MAX_FILES);
    if (files.length + allowed.length > MAX_FILES) {
      const limitMsg = `Maximum ${MAX_FILES} invoices allowed per batch.`;
      setError(limitMsg);
      toast.warning(limitMsg);
    }
    setFiles(merged);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!batchName.trim() || files.length === 0) {
      setError("Enter a batch name and select at least one invoice file.");
      toast.warning("Enter a batch name and select at least one invoice file.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      setSubmitLabel("Creating batch record...");
      const batch = await createBatch(batchName.trim(), files.length);

      setSubmitLabel(`Uploading ${files.length} invoice file(s)...`);
      await uploadBatchFiles(batch.batch_id, files);

      setSubmitLabel("Starting OCR & GST validation pipeline...");
      await completeBatchProcessing(batch.batch_id, enableAi);

      setFiles([]);
      toast.success(
        `Batch ${batch.batch_id} submitted (${files.length} file(s)). Redirecting to live review...`,
        "Batch processing started"
      );
      router.push(`/review/?batchId=${encodeURIComponent(batch.batch_id)}`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Upload failed";
      setError(msg);
      toast.error(msg, "Batch submission failed");
    } finally {
      setSubmitting(false);
      setSubmitLabel("");
    }
  }

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div>
        <h1 className="text-xl sm:text-2xl font-bold text-slate-900">
          Bulk Invoice Upload &amp; Batches
        </h1>
        <p className="text-xs sm:text-sm text-slate-500 mt-0.5">
          Drag and drop up to 50 Indian GST invoices (PDF, JPG, PNG) to extract,
          validate, and generate a draft Excel register.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-xl border border-slate-200 bg-white p-4 sm:p-6 shadow-sm space-y-5"
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
              Batch Name
            </label>
            <input
              type="text"
              value={batchName}
              disabled={submitting}
              onChange={(e) => setBatchName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-50"
              placeholder="e.g., December 2026 Vendor Invoices"
            />
          </div>

          <div className="flex items-end">
            <label className="flex items-center gap-2.5 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs sm:text-sm text-slate-700 cursor-pointer w-full">
              <input
                type="checkbox"
                checked={enableAi}
                disabled={submitting}
                onChange={(e) => setEnableAi(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600 shrink-0"
              />
              <Sparkles className="h-4 w-4 text-indigo-500 shrink-0" />
              <span>
                Enable AI line-item normalization &amp; expense categorization
              </span>
            </label>
          </div>
        </div>

        {/* Dropzone */}
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            if (!submitting) addFiles(e.dataTransfer.files);
          }}
          className={`rounded-xl border-2 border-dashed p-6 sm:p-8 text-center transition-colors ${
            dragActive
              ? "border-indigo-500 bg-indigo-50"
              : "border-slate-300 bg-slate-50 hover:border-slate-400"
          }`}
        >
          <UploadCloud className="h-10 w-10 text-indigo-500 mx-auto mb-3" />
          <p className="text-sm font-semibold text-slate-800">
            Drop up to 50 PDF, JPG, or PNG invoices here
          </p>
          <p className="text-xs text-slate-500 mt-1">
            Each file is processed as one invoice (single or multi-page).
          </p>
          <label className="mt-4 inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50 cursor-pointer">
            <FolderUp className="h-4 w-4 text-indigo-600" />
            Browse Files
            <input
              type="file"
              multiple
              disabled={submitting}
              accept=".pdf,.png,.jpg,.jpeg"
              onChange={(e) => addFiles(e.target.files)}
              className="hidden"
            />
          </label>
        </div>

        {files.length > 0 && (
          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-600">
              <span>Selected Files ({files.length} / 50)</span>
              <button
                type="button"
                disabled={submitting}
                onClick={() => setFiles([])}
                className="text-rose-600 hover:underline disabled:opacity-50"
              >
                Clear all
              </button>
            </div>
            <div className="max-h-44 overflow-y-auto divide-y divide-slate-100 rounded-lg border border-slate-200">
              {files.map((f, idx) => (
                <div
                  key={`${f.name}-${idx}`}
                  className="flex items-center justify-between gap-2 px-3 py-2 text-xs bg-white min-w-0"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-700 truncate min-w-0">
                    <FileText className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                    <span className="truncate">{f.name}</span>
                  </span>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="text-slate-400">
                      {(f.size / 1024).toFixed(1)} KB
                    </span>
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() =>
                        setFiles(files.filter((_, i) => i !== idx))
                      }
                      aria-label={`Remove ${f.name}`}
                      className="text-slate-400 hover:text-rose-600 disabled:opacity-40"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700">
            {error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs text-slate-500">
            {submitting && submitLabel ? (
              <span className="inline-flex items-center gap-2 font-medium text-indigo-700">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {submitLabel}
              </span>
            ) : null}
          </div>
          <button
            type="submit"
            disabled={submitting || files.length === 0}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            {submitting ? submitLabel || "Processing..." : "Process Batch"}
          </button>
        </div>
      </form>

      {/* Existing Batches */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="px-4 sm:px-5 py-4 border-b border-slate-200 font-semibold text-slate-900">
          All Batches
        </div>

        {loadingBatches ? (
          <div className="p-8 flex flex-col items-center justify-center gap-2 text-center">
            <Loader2 className="h-6 w-6 animate-spin text-indigo-600" />
            <div className="text-sm font-medium text-slate-700">
              Loading invoice batches...
            </div>
          </div>
        ) : batches.length === 0 ? (
          <div className="px-5 py-8 text-center text-sm text-slate-500">
            No batches created yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
                <tr>
                  <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Batch ID</th>
                  <th className="px-4 sm:px-5 py-3">Name</th>
                  <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Completed</th>
                  <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Failed</th>
                  <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Review Needed</th>
                  <th className="px-4 sm:px-5 py-3 whitespace-nowrap">Status</th>
                  <th className="px-4 sm:px-5 py-3 text-right whitespace-nowrap">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {batches.map((b) => (
                  <tr key={b.batch_id} className="hover:bg-slate-50">
                    <td className="px-4 sm:px-5 py-3 font-mono text-xs font-semibold whitespace-nowrap">
                      {b.batch_id}
                    </td>
                    <td className="px-4 sm:px-5 py-3 min-w-[180px]">{b.batch_name}</td>
                    <td className="px-4 sm:px-5 py-3 whitespace-nowrap">
                      {b.completed_files}/{b.total_files}
                    </td>
                    <td className="px-4 sm:px-5 py-3 whitespace-nowrap">{b.failed_files}</td>
                    <td className="px-4 sm:px-5 py-3 whitespace-nowrap">{b.review_required}</td>
                    <td className="px-4 sm:px-5 py-3 whitespace-nowrap">
                      <StatusBadge value={b.status} />
                    </td>
                    <td className="px-4 sm:px-5 py-3 text-right whitespace-nowrap space-x-3">
                      <Link
                        href={`/review/?batchId=${encodeURIComponent(b.batch_id)}`}
                        className="text-xs font-semibold text-indigo-600 hover:underline"
                      >
                        Open Review
                      </Link>
                      <Link
                        href={`/reports/?batchId=${encodeURIComponent(b.batch_id)}`}
                        className="text-xs font-semibold text-slate-600 hover:underline"
                      >
                        Excel &amp; Reports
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
