import type { Metadata } from "next";
import Link from "next/link";
import {
  FileSpreadsheet,
  FolderUp,
  LayoutDashboard,
  SplitSquareHorizontal,
  ShieldCheck,
} from "lucide-react";
import { AuthBar } from "@/components/AuthBar";
import "./globals.css";

export const metadata: Metadata = {
  title: "InvoiceIQ — Indian GST Invoice Automation",
  description:
    "AI-powered Indian GST invoice extraction, validation, human review, and Excel export platform.",
};

const NAV_ITEMS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/batches/", label: "Batches & Upload", icon: FolderUp },
  { href: "/review/", label: "Invoice Review", icon: SplitSquareHorizontal },
  { href: "/reports/", label: "Reports & Excel", icon: FileSpreadsheet },
];

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <div className="flex min-h-screen">
          {/* Sidebar */}
          <aside className="w-64 shrink-0 border-r border-slate-200 bg-slate-900 text-slate-100 flex flex-col">
            <div className="px-5 py-5 border-b border-slate-800">
              <div className="flex items-center gap-2.5">
                <div className="h-8 w-8 rounded-lg bg-indigo-500 flex items-center justify-center font-bold text-white">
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
              </div>
            </div>

            <nav className="flex-1 px-3 py-4 space-y-1">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-slate-300 hover:bg-slate-800 hover:text-white transition-colors"
                  >
                    <Icon className="h-4 w-4 text-indigo-400" />
                    {item.label}
                  </Link>
                );
              })}
            </nav>

            <div className="p-4 border-t border-slate-800 text-xs text-slate-400 space-y-1.5">
              <div className="flex items-center gap-1.5 text-slate-300 font-medium">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                GST Checksum &amp; Math
              </div>
              <p className="leading-relaxed text-[11px]">
                Validates 15-char GSTIN format/checksum and arithmetic only.
                Does not certify live GSTN registration.
              </p>
            </div>
          </aside>

          {/* Main Content */}
          <div className="flex-1 flex flex-col min-w-0">
            <header className="h-14 border-b border-slate-200 bg-white px-6 flex items-center justify-between">
              <AuthBar />
              <div className="text-xs text-slate-500">
                Currency: <span className="font-semibold text-slate-700">INR (₹)</span> · Max Batch: 50 Invoices
              </div>
            </header>
            <main className="flex-1 p-6">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
