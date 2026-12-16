"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  FileSpreadsheet,
  FolderUp,
  LayoutDashboard,
  Loader2,
  Menu,
  ShieldCheck,
  SplitSquareHorizontal,
  X,
} from "lucide-react";
import { AuthBar } from "@/components/AuthBar";
import { CognitoLoginScreen } from "@/components/CognitoLoginScreen";
import { ToastProvider } from "@/components/ToastProvider";
import {
  ensureValidToken,
  getAuthUserState,
  handleCognitoCallbackIfPresent,
  isCognitoEnabled,
  subscribeAuthChange,
} from "@/lib/auth";

const NAV_ITEMS = [
  { href: "/", match: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/batches/", match: "/batches", label: "Batches & Upload", icon: FolderUp },
  { href: "/review/", match: "/review", label: "Invoice Review", icon: SplitSquareHorizontal },
  { href: "/reports/", match: "/reports", label: "Reports & Excel", icon: FileSpreadsheet },
];

function ShellContent({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/";
  const [mobileOpen, setMobileOpen] = useState(false);
  const [authReady, setAuthReady] = useState(false);
  const [cognitoRequired, setCognitoRequired] = useState(false);
  const [signedIn, setSignedIn] = useState(false);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    let active = true;

    async function initAuth() {
      const enabled = isCognitoEnabled();
      setCognitoRequired(enabled);
      if (!enabled) {
        setSignedIn(true);
        setAuthReady(true);
        return;
      }

      try {
        await handleCognitoCallbackIfPresent();
        const state = getAuthUserState();
        if (state.signedIn) {
          const valid = await ensureValidToken();
          if (active) setSignedIn(Boolean(valid));
        } else if (active) {
          setSignedIn(false);
        }
      } finally {
        if (active) setAuthReady(true);
      }
    }

    void initAuth();

    const unsub = subscribeAuthChange(() => {
      const enabled = isCognitoEnabled();
      if (!enabled) {
        setSignedIn(true);
        return;
      }
      setSignedIn(getAuthUserState().signedIn);
    });

    return () => {
      active = false;
      unsub();
    };
  }, []);

  function isActiveRoute(match: string): boolean {
    if (match === "/") {
      return pathname === "/" || pathname === "";
    }
    return pathname === match || pathname.startsWith(`${match}/`);
  }

  if (!authReady) {
    return (
      <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center gap-3 p-6 text-center">
        <Loader2 className="h-7 w-7 animate-spin text-indigo-600" />
        <div>
          <div className="text-sm font-semibold text-slate-800">
            Verifying InvoiceIQ session...
          </div>
          <div className="text-xs text-slate-500 mt-0.5">
            Checking Cognito credentials and token freshness.
          </div>
        </div>
      </div>
    );
  }

  if (cognitoRequired && !signedIn) {
    return <CognitoLoginScreen />;
  }

  return (
    <div className="flex min-h-screen bg-slate-50">
      {/* Mobile Backdrop */}
      {mobileOpen && (
        <div
          onClick={() => setMobileOpen(false)}
          className="fixed inset-0 z-30 bg-slate-900/50 backdrop-blur-[1px] lg:hidden"
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 shrink-0 border-r border-slate-800 bg-slate-900 text-slate-100 flex flex-col transition-transform duration-200 ease-out lg:static lg:translate-x-0 ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-indigo-500 flex items-center justify-center font-bold text-white shadow-sm">
              IQ
            </div>
            <div>
              <div className="font-semibold tracking-tight text-white">
                InvoiceIQ
              </div>
              <div className="text-[11px] text-slate-400">
                GST Accounts Payable
              </div>
            </div>
          </Link>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation menu"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = isActiveRoute(item.match);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`flex items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                  active
                    ? "bg-indigo-600 text-white shadow-sm"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                <span className="flex items-center gap-3">
                  <Icon
                    className={`h-4 w-4 ${
                      active ? "text-white" : "text-indigo-400"
                    }`}
                  />
                  {item.label}
                </span>
                {active && (
                  <span className="h-1.5 w-1.5 rounded-full bg-white/90" />
                )}
              </Link>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-800 text-xs text-slate-400 space-y-1.5">
          <div className="flex items-center gap-1.5 text-slate-300 font-medium">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
            GST Checksum &amp; Math
          </div>
          <p className="leading-relaxed text-[11px]">
            Validates 15-char GSTIN format/checksum and arithmetic only. Does not
            certify live GSTN registration.
          </p>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-20 min-h-14 border-b border-slate-200 bg-white/95 backdrop-blur px-4 sm:px-6 py-2 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100 lg:hidden shrink-0"
            >
              <Menu className="h-4 w-4" />
            </button>
            <AuthBar />
          </div>
          <div className="text-xs text-slate-500 hidden sm:block shrink-0">
            Currency:{" "}
            <span className="font-semibold text-slate-700">INR (₹)</span> · Max
            Batch: 50 Invoices
          </div>
        </header>
        <main className="flex-1 p-4 sm:p-6 min-w-0">{children}</main>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <ToastProvider>
      <ShellContent>{children}</ShellContent>
    </ToastProvider>
  );
}
