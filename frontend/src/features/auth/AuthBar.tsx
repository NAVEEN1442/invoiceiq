"use client";

import React, { useEffect, useState } from "react";
import { LogOut, ShieldCheck, UserCheck } from "lucide-react";
import {
  getAuthUserState,
  isCognitoEnabled,
  signOutSession,
  subscribeAuthChange,
  type AuthUserState,
} from "@/lib/auth";
import { useToast } from "@/components/ui/ToastProvider";

export function AuthBar() {
  const toast = useToast();
  const [cognitoMode, setCognitoMode] = useState(false);
  const [auth, setAuth] = useState<AuthUserState>({
    signedIn: false,
    email: null,
    tenantId: null,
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
        {auth.signedIn ? (
          <UserCheck className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
        ) : (
          <ShieldCheck className="h-3.5 w-3.5 text-slate-400 shrink-0" />
        )}
        <span className="truncate font-semibold text-slate-900">
          {auth.signedIn ? auth.email || "Authenticated" : "Session Locked"}
        </span>
      </span>
      {auth.signedIn && (
        <button
          type="button"
          onClick={async () => {
            await signOutSession();
            toast.info("Server session revoked and cookies cleared.", "Signed out");
          }}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 shrink-0"
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign Out
        </button>
      )}
    </div>
  );
}
