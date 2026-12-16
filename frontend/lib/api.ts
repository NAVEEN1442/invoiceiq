import {
  clearStoredSession,
  ensureValidToken,
  isCognitoEnabled,
} from "./auth";
import type {
  BatchRecord,
  ExceptionSummary,
  ExportJobRecord,
  InvoiceRecord,
} from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

function withToken(token: string | null, extra?: HeadersInit): HeadersInit {
  if (!token) return extra || {};
  return {
    ...(extra || {}),
    Authorization: `Bearer ${token}`,
  };
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const cognito = isCognitoEnabled();
  let token = cognito ? await ensureValidToken() : null;
  if (cognito && !token) {
    clearStoredSession();
    throw new Error("Session expired. Please sign in again.");
  }

  let res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: withToken(token, init?.headers),
  });

  if (cognito && res.status === 401) {
    token = await ensureValidToken(true);
    if (!token) {
      clearStoredSession();
      throw new Error("Session expired. Please sign in again.");
    }
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: withToken(token, init?.headers),
    });
    if (res.status === 401) {
      clearStoredSession();
      throw new Error("Session expired. Please sign in again.");
    }
  }

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      detail = body.detail || body.error || detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export function formatINR(value: string | number | null | undefined): string {
  const num = Number(value ?? 0);
  if (Number.isNaN(num)) return "₹0.00";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(num);
}

export async function listBatches(): Promise<BatchRecord[]> {
  const list = await apiFetch<BatchRecord[]>("/api/v1/batches");
  return [...list].sort((a, b) =>
    (b.created_at || b.batch_id).localeCompare(a.created_at || a.batch_id)
  );
}

export async function getBatchDetails(batchId: string): Promise<{
  batch: BatchRecord;
  exception_summary: ExceptionSummary;
}> {
  return apiFetch(`/api/v1/batches/${encodeURIComponent(batchId)}`);
}

export async function createBatch(
  batchName: string,
  expectedFiles: number
): Promise<BatchRecord> {
  return apiFetch<BatchRecord>("/api/v1/batches", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      batch_name: batchName,
      expected_files: expectedFiles,
    }),
  });
}

export async function uploadBatchFiles(
  batchId: string,
  files: File[]
): Promise<{ batch_id: string; uploaded: { invoice_id: string; filename: string }[] }> {
  if (isCognitoEnabled()) {
    // AWS S3 presigned URL flow: request presigned PUT URLs, then upload directly to S3
    const manifest = await apiFetch<{
      batch_id: string;
      uploads: { invoice_id: string; upload_url: string; object_key: string }[];
    }>(`/api/v1/batches/${encodeURIComponent(batchId)}/uploads`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        files: files.map((f) => ({
          filename: f.name,
          content_type: f.type || "application/pdf",
          size_bytes: f.size,
        })),
      }),
    });

    await Promise.all(
      manifest.uploads.map(async (u, idx) => {
        const file = files[idx];
        const putRes = await fetch(u.upload_url, {
          method: "PUT",
          headers: { "Content-Type": file.type || "application/pdf" },
          body: file,
        });
        if (!putRes.ok) {
          throw new Error(`Direct S3 upload failed for ${file.name}`);
        }
      })
    );

    return {
      batch_id: batchId,
      uploaded: manifest.uploads.map((u, idx) => ({
        invoice_id: u.invoice_id,
        filename: files[idx].name,
      })),
    };
  }

  // Local FastAPI multipart upload flow
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  return apiFetch(`/api/v1/batches/${encodeURIComponent(batchId)}/uploads`, {
    method: "POST",
    body: form,
  });
}

export async function completeBatchProcessing(
  batchId: string,
  enableAi = false
): Promise<{ batch: BatchRecord; exception_summary: ExceptionSummary }> {
  return apiFetch(`/api/v1/batches/${encodeURIComponent(batchId)}/complete`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enable_ai: enableAi, provider: "local" }),
  });
}

export async function listBatchInvoices(batchId: string): Promise<InvoiceRecord[]> {
  return apiFetch<InvoiceRecord[]>(
    `/api/v1/batches/${encodeURIComponent(batchId)}/invoices`
  );
}

export async function getInvoice(invoiceId: string): Promise<InvoiceRecord> {
  return apiFetch<InvoiceRecord>(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}`
  );
}

export async function resolveInvoiceSourceUrl(invoiceId: string): Promise<string> {
  const endpoint = `${API_BASE}/api/v1/invoices/${encodeURIComponent(invoiceId)}/source`;
  if (!isCognitoEnabled()) {
    return endpoint;
  }
  const data = await apiFetch<{ source_url: string }>(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}/source`
  );
  return data.source_url;
}

export async function patchInvoiceCorrections(
  invoiceId: string,
  version: number,
  updates: Record<string, string>,
  reason?: string
): Promise<InvoiceRecord> {
  return apiFetch<InvoiceRecord>(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        version,
        updates,
        corrected_by: "accounts_exec",
        reason: reason || "Manual review correction",
      }),
    }
  );
}

export async function approveInvoice(
  invoiceId: string,
  version: number
): Promise<InvoiceRecord> {
  return apiFetch<InvoiceRecord>(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}/approve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version }),
    }
  );
}

export async function rejectInvoice(
  invoiceId: string,
  version: number,
  reason: string
): Promise<InvoiceRecord> {
  return apiFetch<InvoiceRecord>(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}/reject`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ version, reason }),
    }
  );
}

export async function completeBatchReview(batchId: string): Promise<BatchRecord> {
  return apiFetch<BatchRecord>(
    `/api/v1/batches/${encodeURIComponent(batchId)}/review/complete`,
    { method: "POST" }
  );
}

export async function generateExport(
  batchId: string,
  kind: "DRAFT" | "FINAL"
): Promise<ExportJobRecord> {
  const suffix = kind === "FINAL" ? "/exports/final" : "/exports";
  return apiFetch<ExportJobRecord>(
    `/api/v1/batches/${encodeURIComponent(batchId)}${suffix}`,
    { method: "POST" }
  );
}

export async function listBatchExports(batchId: string): Promise<ExportJobRecord[]> {
  return apiFetch<ExportJobRecord[]>(
    `/api/v1/batches/${encodeURIComponent(batchId)}/exports`
  );
}

export async function downloadExportFile(
  exportId: string,
  batchId: string
): Promise<void> {
  if (isCognitoEnabled()) {
    const data = await apiFetch<{ download_url: string }>(
      `/api/v1/exports/${encodeURIComponent(exportId)}/download?batch_id=${encodeURIComponent(batchId)}`
    );
    window.open(data.download_url, "_blank", "noopener,noreferrer");
    return;
  }
  window.open(
    `${API_BASE}/api/v1/exports/${encodeURIComponent(exportId)}/download`,
    "_blank",
    "noopener,noreferrer"
  );
}
