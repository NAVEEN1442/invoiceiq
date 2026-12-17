export type BatchStatus =
  | "CREATED"
  | "UPLOADING"
  | "PROCESSING"
  | "REVIEW_PENDING"
  | "REVIEW_IN_PROGRESS"
  | "REVIEW_COMPLETED"
  | "COMPLETED"
  | "PARTIALLY_FAILED";

export type InvoiceStatus =
  | "UPLOADED"
  | "PROCESSING"
  | "EXTRACTED"
  | "VALIDATING"
  | "REVIEW_REQUIRED"
  | "READY_FOR_REVIEW"
  | "APPROVED"
  | "FINALIZED"
  | "FAILED";

export type ValidationStatus = "PASSED" | "WARNINGS" | "FAILED";
export type ReviewStatus = "PENDING" | "IN_REVIEW" | "APPROVED" | "REJECTED";
export type FindingSeverity = "ERROR" | "WARNING" | "INFO";

export interface PartyInfo {
  name: string | null;
  gstin: string | null;
  gstin_raw: string | null;
  gstin_valid: boolean | null;
  state_code: string | null;
  state_name: string | null;
  pan: string | null;
  address: string | null;
}

export interface LineItem {
  line_item_id: string;
  page_number: number;
  description: string;
  normalized_description: string | null;
  expense_category: string | null;
  hsn_sac: string | null;
  quantity: string;
  unit: string | null;
  unit_price: string;
  discount: string;
  taxable_value: string;
  gst_rate: string | null;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  total: string;
  confidence: Record<string, number>;
}

export interface TaxBreakdown {
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  cess: string;
  other_charges: string;
  round_off: string;
  grand_total: string;
}

export interface ValidationFinding {
  code: string;
  severity: FindingSeverity;
  field: string | null;
  message: string;
  expected_value: string | null;
  actual_value: string | null;
  page_number: number | null;
}

export interface FieldCorrection {
  field: string;
  extracted_value: string | null;
  corrected_value: string | null;
  corrected_by: string | null;
  corrected_at: string;
  reason: string | null;
}

export interface AISuggestion {
  field: string;
  suggested_value: string;
  rationale: string;
  confidence: number;
}

export interface InvoiceRecord {
  batch_id: string;
  invoice_id: string;
  source_file_key: string;
  source_filename: string;
  page_count: number;
  source_pages: number[];
  vendor: PartyInfo;
  buyer: PartyInfo;
  invoice_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  place_of_supply: string | null;
  place_of_supply_code: string | null;
  tax_regime: "INTRA_STATE" | "INTER_STATE" | "UNKNOWN";
  tax: TaxBreakdown;
  currency: string;
  line_items: LineItem[];
  confidence: Record<string, number>;
  uncertain_fields: string[];
  validation_errors: ValidationFinding[];
  validation_status: ValidationStatus;
  review_status: ReviewStatus;
  status: InvoiceStatus;
  corrections: Record<string, FieldCorrection>;
  is_duplicate: boolean;
  ai_enriched: boolean;
  ai_suggestions: AISuggestion[];
  extraction_provider: string;
  failure_reason: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface BatchRecord {
  tenant_id: string;
  batch_id: string;
  batch_name: string;
  total_files: number;
  completed_files: number;
  failed_files: number;
  review_required: number;
  status: BatchStatus;
  created_at: string;
  updated_at: string;
}

export interface ExceptionSummary {
  total_findings: number;
  error_count: number;
  warning_count: number;
  info_count: number;
  invoices_requiring_review: number;
  by_code: Record<string, number>;
}

export interface ExportJobRecord {
  export_id: string;
  batch_id: string;
  export_type: "DRAFT" | "FINAL";
  status: string;
  filename: string;
  file_path: string;
  created_at: string;
}
