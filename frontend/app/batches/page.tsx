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
import type { BatchRecord } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";

const MAX_FILES = 50;

export default function BatchesPage() {
  const router = useRouter();
  const [batches, setBatches] = useState<BatchRecord[]>([]);
  const [batchName, setBatchName] = useState("December GST Vendor Invoices");
  const [files, setFiles] = useState<File[]>([]);
  const [enableAi, setEnableAi] = useState(true);
  const [dragActive, setDragActive] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const data = await listBatches();
      setBatches(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load batches");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function addFiles(incoming: FileList | null) {
    if (!incoming) return;
    setError(null);
    const allowed = Array.from(incoming).filter((f) =>
      /\.(pdf|png|jpe?g)$/i.test(f.name)
    );
    const merged = [...files, ...allowed].slice(0, MAX_FILES);
    if (files.length + allowed.length > MAX_FILES) {
      setError(`Maximum ${MAX_FILES} invoices allowed per batch.`);
    }
    setFiles(merged);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!batchName.trim() || files.length === 0) {
      setError("Enter a batch name and select at least one invoice file.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const batch = await createBatch(batchName.trim(), files.length);
      await uploadBatchFiles(batch.batch_id, files);
      await completeBatchProcessing(batch.batch_id, enableAi);
      setFiles([]);
      await load();
      router.push(`/review/?batchId=${encodeURIComponent(batch.batch_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">
          Bulk Invoice Upload &amp; Batches
        </h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Drag and drop up to 50 Indian GST invoices (PDF, JPG, PNG) to extract,
          validate, and generate a draft Excel register.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm space-y-5"
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
              Batch Name
            </label>
            <input
              type="text"
              value={batchName}
              onChange={(e) => setBatchName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
              placeholder="e.g., December 2026 Vendor Invoices"
            />
          </div>

          <div className="flex items-end">
            <label className="flex items-center gap-2.5 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-sm text-slate-700 cursor-pointer w-full">
              <input
                type="checkbox"
                checked={enableAi}
                onChange={(e) => setEnableAi(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-indigo-600"
              />
              <Sparkles className="h-4 w-4 text-indigo-500" />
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
            addFiles(e.dataTransfer.files);
          }}
          className={`rounded-xl border-2 border-dashed p-8 text-center transition-colors ${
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
                onClick={() => setFiles([])}
                className="text-rose-600 hover:underline"
              >
                Clear all
              </button>
            </div>
            <div className="max-h-44 overflow-y-auto divide-y divide-slate-100 rounded-lg border border-slate-200">
              {files.map((f, idx) => (
                <div
                  key={`${f.name}-${idx}`}
                  className="flex items-center justify-between px-3 py-2 text-xs bg-white"
                >
                  <span className="flex items-center gap-2 font-medium text-slate-700 truncate">
                    <FileText className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                    {f.name}
                  </span>
                  <div className="flex items-center gap-3 shrink-0">
                    <span className="text-slate-400">
                      {(f.size / 1024).toFixed(1)} KB
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setFiles(files.filter((_, i) => i !== idx))
                      }
                      className="text-slate-400 hover:text-rose-600"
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

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={submitting || files.length === 0}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            {submitting ? "Extracting & Validating..." : "Process Batch"}
          </button>
        </div>
      </form>

      {/* Existing Batches */}
      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 font-semibold text-slate-900">
          All Batches
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500 border-b border-slate-200">
              <tr>
                <th className="px-5 py-3">Batch ID</th>
                <th className="px-5 py-3">Name</th>
                <th className="px-5 py-3">Completed</th>
                <th className="px-5 py-3">Failed</th>
                <th className="px-5 py-3">Review Needed</th>
                <th className="px-5 py-3">Status</th>
                <th className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {batches.map((b) => (
                <tr key={b.batch_id} className="hover:bg-slate-50">
                  <td className="px-5 py-3 font-mono text-xs font-semibold">
                    {b.batch_id}
                  </td>
                  <td className="px-5 py-3">{b.batch_name}</td>
                  <td className="px-5 py-3">
                    {b.completed_files}/{b.total_files}
                  </td>
                  <td className="px-5 py-3">{b.failed_files}</td>
                  <td className="px-5 py-3">{b.review_required}</td>
                  <td className="px-5 py-3">
                    <StatusBadge value={b.status} />
                  </td>
                  <td className="px-5 py-3 text-right space-x-3">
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
              {batches.length === 0 && (
                <tr>
                  <td
                    colSpan={7}
                    className="px-5 py-6 text-center text-sm text-slate-500"
                  >
                    No batches created yet.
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
