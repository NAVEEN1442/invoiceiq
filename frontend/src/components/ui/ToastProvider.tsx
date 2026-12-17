"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  X,
  XCircle,
} from "lucide-react";

export type ToastVariant = "success" | "error" | "warning" | "info";

interface ToastItem {
  id: string;
  variant: ToastVariant;
  title?: string;
  message: string;
}

interface ToastContextValue {
  push: (variant: ToastVariant, message: string, title?: string) => void;
  success: (message: string, title?: string) => void;
  error: (message: string, title?: string) => void;
  warning: (message: string, title?: string) => void;
  info: (message: string, title?: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const VARIANT_STYLES: Record<
  ToastVariant,
  { border: string; iconBg: string; iconColor: string; Icon: typeof CheckCircle2 }
> = {
  success: {
    border: "border-emerald-200 bg-white",
    iconBg: "bg-emerald-50",
    iconColor: "text-emerald-600",
    Icon: CheckCircle2,
  },
  error: {
    border: "border-rose-200 bg-white",
    iconBg: "bg-rose-50",
    iconColor: "text-rose-600",
    Icon: XCircle,
  },
  warning: {
    border: "border-amber-200 bg-white",
    iconBg: "bg-amber-50",
    iconColor: "text-amber-600",
    Icon: AlertTriangle,
  },
  info: {
    border: "border-indigo-200 bg-white",
    iconBg: "bg-indigo-50",
    iconColor: "text-indigo-600",
    Icon: Info,
  },
};

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const push = useCallback(
    (variant: ToastVariant, message: string, title?: string) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-4), { id, variant, title, message }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 4500);
    },
    []
  );

  const api = useMemo<ToastContextValue>(
    () => ({
      push,
      success: (msg, title) => push("success", msg, title),
      error: (msg, title) => push("error", msg, title),
      warning: (msg, title) => push("warning", msg, title),
      info: (msg, title) => push("info", msg, title),
    }),
    [push]
  );

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="true"
        className="pointer-events-none fixed bottom-4 right-4 left-4 sm:left-auto z-50 flex flex-col gap-2.5 sm:w-full sm:max-w-sm"
      >
        {toasts.map((t) => {
          const style = VARIANT_STYLES[t.variant];
          const Icon = style.Icon;
          return (
            <div
              key={t.id}
              role="status"
              className={`pointer-events-auto toast-enter flex items-start gap-3 rounded-xl border p-3.5 shadow-lg ring-1 ring-slate-900/5 ${style.border}`}
            >
              <div className={`rounded-lg p-1.5 shrink-0 ${style.iconBg}`}>
                <Icon className={`h-4 w-4 ${style.iconColor}`} />
              </div>
              <div className="min-w-0 flex-1">
                {t.title && (
                  <div className="text-xs font-semibold text-slate-900">
                    {t.title}
                  </div>
                )}
                <div className="text-xs text-slate-600 leading-relaxed break-words">
                  {t.message}
                </div>
              </div>
              <button
                type="button"
                onClick={() => dismiss(t.id)}
                aria-label="Dismiss notification"
                className="rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 shrink-0"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used within a ToastProvider");
  }
  return ctx;
}
