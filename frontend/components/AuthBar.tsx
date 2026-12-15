"use client";

import React, { useEffect, useState } from "react";
import { LogIn, LogOut } from "lucide-react";
import {
  getStoredToken,
  handleCognitoCallbackIfPresent,
  isCognitoEnabled,
  signInWithCognito,
  signOutCognito,
} from "@/lib/auth";

export function AuthBar() {
  const [cognitoMode, setCognitoMode] = useState(false);
  const [signedIn, setSignedIn] = useState(false);

  useEffect(() => {
    const enabled = isCognitoEnabled();
    setCognitoMode(enabled);
    if (!enabled) return;

    handleCognitoCallbackIfPresent().then((exchanged) => {
      setSignedIn(exchanged || Boolean(getStoredToken()));
    });
  }, []);

  if (!cognitoMode) {
    return (
      <div className="text-sm font-medium text-slate-600">
        Workspace: <span className="text-slate-900 font-semibold">TENANT#LOCAL</span>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="text-slate-600">
        Auth:{" "}
        <span className="font-semibold text-slate-900">
          {signedIn ? "Cognito Signed In" : "Not Signed In"}
        </span>
      </span>
      {signedIn ? (
        <button
          onClick={signOutCognito}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <LogOut className="h-3.5 w-3.5" />
          Sign Out
        </button>
      ) : (
        <button
          onClick={() => void signInWithCognito()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white hover:bg-indigo-700"
        >
          <LogIn className="h-3.5 w-3.5" />
          Sign In
        </button>
      )}
    </div>
  );
}
