"use client";

import React, { useEffect, useState } from "react";
import { LogIn, LogOut, UserCheck } from "lucide-react";
import {
  getAuthUserState,
  isCognitoEnabled,
  signInWithCognito,
  signOutCognito,
  subscribeAuthChange,
  type AuthUserState,
} from "@/lib/auth";
import { useToast } from "@/components/ToastProvider";

export function AuthBar() {
  const toast = useToast();
  const [cognitoMode, setCognitoMode] = useState(false);
  const [auth, setAuth] = useState<AuthUserState>({
    signedIn: false,
    email: null,
    authMethod: null,
  });

  useEffect(() => {
    const enabled = isCognitoEnabled();
    setCognitoMode(enabled);
    if (!enabled) return;

    const sync = () => setAuth(getAuthUserState());
    sync();
    return subscribeAuthChange(sync);
  }, []);

  if (!cognitoMode) {
    return (
      <div className="text-xs sm:text-sm font-medium text-slate-600 truncate">
        Workspace:{" "}
        <span className="text-slate-900 font-semibold">TENANT#LOCAL</span>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2 sm:gap-3 text-xs sm:text-sm min-w-0">
      <span className="inline-flex items-center gap-1.5 text-slate-600 min-w-0">
        {auth.signedIn && (
          <UserCheck className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
        )}
        <span className="truncate font-semibold text-slate-900">
          {auth.signedIn ? auth.email || "Cognito Signed In" : "Not Signed In"}
        </span>
      </span>
      {auth.signedIn ? (
        <button
          type="button"
          onClick={() => {
            signOutCognito();
            toast.info("Signed out of InvoiceIQ.");
          }}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 shrink-0"
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign Out
        </button>
      ) : (
        <button
          type="button"
          onClick={() => void signInWithCognito()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white hover:bg-indigo-700 shrink-0"
        >
          <LogIn className="h-3.5 w-3.5" />
          Sign In
        </button>
      )}
    </div>
  );
}
