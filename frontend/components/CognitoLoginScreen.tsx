"use client";

import React, { useState } from "react";
import {
  ArrowRight,
  ExternalLink,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Lock,
  Mail,
  ShieldCheck,
} from "lucide-react";
import {
  completeNewPasswordSrp,
  isHostedUiEnabled,
  isSrpEnabled,
  signInWithCognito,
  signInWithSrp,
} from "@/lib/auth";
import { useToast } from "@/components/ToastProvider";

export function CognitoLoginScreen() {
  const toast = useToast();
  const srpAvailable = isSrpEnabled();
  const hostedAvailable = isHostedUiEnabled();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [challengeMode, setChallengeMode] = useState(false);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSrpLogin(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim() || !password) {
      setError("Enter both your email address and password.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await signInWithSrp(email, password);
      if (res.status === "NEW_PASSWORD_REQUIRED") {
        setChallengeMode(true);
        toast.info(
          "Please choose a permanent password to complete first-time setup.",
          "Password change required"
        );
      } else {
        toast.success(
          `Signed in as ${res.email || email.trim()}.`,
          "Welcome to InvoiceIQ"
        );
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Authentication failed";
      setError(msg);
      toast.error(msg, "Sign-in failed");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCompleteNewPassword(e: React.FormEvent) {
    e.preventDefault();
    if (newPassword.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await completeNewPasswordSrp(newPassword);
      toast.success(
        `Password updated. Signed in as ${res.email || email}.`,
        "Account activated"
      );
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Could not update password";
      setError(msg);
      toast.error(msg, "Password update failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-4 sm:p-6">
      <div className="w-full max-w-4xl grid grid-cols-1 lg:grid-cols-12 rounded-2xl overflow-hidden shadow-2xl border border-slate-800 bg-white">
        {/* Left Brand Panel */}
        <div className="lg:col-span-5 bg-slate-900 text-slate-100 p-6 sm:p-8 flex flex-col justify-between gap-6">
          <div className="space-y-4">
            <div className="flex items-center gap-3">
              <div className="h-10 w-10 rounded-xl bg-indigo-500 flex items-center justify-center font-bold text-white shadow-sm">
                IQ
              </div>
              <div>
                <div className="text-lg font-bold tracking-tight text-white">
                  InvoiceIQ
                </div>
                <div className="text-xs text-slate-400">
                  GST Accounts Payable Automation
                </div>
              </div>
            </div>

            <h1 className="text-xl sm:text-2xl font-bold text-white leading-snug pt-2">
              Automated Indian GST extraction, validation &amp; Excel register
              sign-off.
            </h1>
            <p className="text-xs sm:text-sm text-slate-400 leading-relaxed">
              Sign in with your workspace Cognito account to upload invoice
              batches, review Textract &amp; Groq AI extractions, and export
              6-sheet GST workbooks.
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 space-y-2 text-xs text-slate-300">
            <div className="flex items-center gap-2 font-semibold text-emerald-400">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              Zero-Password-Transit SRP Auth
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              Verified via AWS Cognito <code className="text-slate-300">USER_SRP_AUTH</code>.
              Your password never leaves your browser in plaintext, and short-lived
              JWTs renew automatically in session storage.
            </p>
          </div>
        </div>

        {/* Right Form Panel */}
        <div className="lg:col-span-7 p-6 sm:p-10 flex flex-col justify-center bg-white">
          {!challengeMode ? (
            <div className="space-y-6">
              <div>
                <h2 className="text-xl font-bold text-slate-900">
                  Sign in to your workspace
                </h2>
                <p className="text-xs sm:text-sm text-slate-500 mt-1">
                  Enter your AWS Cognito credentials to continue.
                </p>
              </div>

              {srpAvailable ? (
                <form onSubmit={handleSrpLogin} className="space-y-4">
                  <div>
                    <label
                      htmlFor="login-email"
                      className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5"
                    >
                      Email Address
                    </label>
                    <div className="relative">
                      <Mail className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        id="login-email"
                        type="email"
                        autoComplete="email"
                        required
                        disabled={submitting}
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        placeholder="you@company.com"
                        className="w-full rounded-lg border border-slate-300 pl-9 pr-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-50"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="login-password"
                      className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5"
                    >
                      Password
                    </label>
                    <div className="relative">
                      <Lock className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        id="login-password"
                        type={showPassword ? "text" : "password"}
                        autoComplete="current-password"
                        required
                        disabled={submitting}
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        placeholder="Enter your Cognito password"
                        className="w-full rounded-lg border border-slate-300 pl-9 pr-10 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100 disabled:bg-slate-50"
                      />
                      <button
                        type="button"
                        onClick={() => setShowPassword((v) => !v)}
                        aria-label={
                          showPassword ? "Hide password" : "Show password"
                        }
                        className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-600"
                      >
                        {showPassword ? (
                          <EyeOff className="h-4 w-4" />
                        ) : (
                          <Eye className="h-4 w-4" />
                        )}
                      </button>
                    </div>
                  </div>

                  {error && (
                    <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
                      {error}
                    </div>
                  )}

                  <button
                    type="submit"
                    disabled={submitting}
                    className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60 disabled:cursor-not-allowed"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Verifying with Cognito SRP...
                      </>
                    ) : (
                      <>
                        Sign In
                        <ArrowRight className="h-4 w-4" />
                      </>
                    )}
                  </button>
                </form>
              ) : (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-800">
                  Direct SRP login requires{" "}
                  <code>NEXT_PUBLIC_COGNITO_USER_POOL_ID</code>. Use Cognito
                  Hosted UI below to sign in.
                </div>
              )}

              {hostedAvailable && (
                <div className="pt-4 border-t border-slate-100 space-y-2.5">
                  <div className="text-[11px] uppercase tracking-wider text-slate-400 text-center font-semibold">
                    Or continue with AWS Hosted UI
                  </div>
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void signInWithCognito()}
                    className="w-full inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <ExternalLink className="h-3.5 w-3.5 text-indigo-600" />
                    Sign in via Cognito Hosted UI (OAuth PKCE)
                  </button>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-5">
              <div>
                <div className="inline-flex items-center gap-1.5 rounded-full bg-indigo-50 border border-indigo-200 px-2.5 py-0.5 text-[11px] font-semibold text-indigo-700 mb-2">
                  <KeyRound className="h-3 w-3" />
                  First-Time Sign-In
                </div>
                <h2 className="text-xl font-bold text-slate-900">
                  Set your permanent password
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  Account <span className="font-semibold text-slate-700">{email}</span>{" "}
                  requires a permanent password (8+ chars, uppercase, lowercase,
                  number, and symbol).
                </p>
              </div>

              <form onSubmit={handleCompleteNewPassword} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                    New Password
                  </label>
                  <input
                    type="password"
                    required
                    disabled={submitting}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Minimum 8 characters"
                    className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1.5">
                    Confirm New Password
                  </label>
                  <input
                    type="password"
                    required
                    disabled={submitting}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter new password"
                    className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                  />
                </div>

                {error && (
                  <div className="rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-700">
                    {error}
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => {
                      setChallengeMode(false);
                      setError(null);
                    }}
                    className="rounded-lg border border-slate-300 px-3.5 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    Back
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="flex-1 inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                  >
                    {submitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        Updating password...
                      </>
                    ) : (
                      "Save Password & Sign In"
                    )}
                  </button>
                </div>
              </form>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
