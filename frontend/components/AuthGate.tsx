"use client";

import type { Session } from "@supabase/supabase-js";
import { useEffect, useState } from "react";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";

type AuthMode = "signin" | "signup" | "forgot" | "recovery";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const [checking, setChecking] = useState(isSupabaseConfigured);
  const [session, setSession] = useState<Session | null>(null);
  const [mode, setMode] = useState<AuthMode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!isSupabaseConfigured) return;
    let active = true;

    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!active) return;
        setSession(data.session ?? null);
        const search = new URLSearchParams(window.location.search);
        const hash = window.location.hash;
        if (data.session && (search.get("reset") === "1" || hash.includes("type=recovery"))) {
          setMode("recovery");
        }
      })
      .finally(() => {
        if (active) setChecking(false);
      });

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!active) return;
      setSession(nextSession ?? null);
      if (event === "PASSWORD_RECOVERY") {
        setMode("recovery");
        setError("");
        setNotice("");
      } else if (event === "SIGNED_OUT") {
        setMode("signin");
        setPassword("");
        setConfirmPassword("");
      }
      setChecking(false);
    });

    return () => {
      active = false;
      subscription.unsubscribe();
    };
  }, []);

  function switchMode(next: AuthMode) {
    setMode(next);
    setError("");
    setNotice("");
    setPassword("");
    setConfirmPassword("");
  }

  async function handleSignIn(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const { error: signInError } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });
      if (signInError) {
        setError(signInError.message);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSignUp(event: React.FormEvent) {
    event.preventDefault();
    if (password.length < 6) {
      setError("Password must be at least 6 characters.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const { data, error: signUpError } = await supabase.auth.signUp({
        email: email.trim(),
        password,
        options: {
          emailRedirectTo: window.location.origin,
        },
      });
      if (signUpError) {
        setError(signUpError.message);
        return;
      }
      if (!data.session) {
        setNotice("Account created! Check your email for a confirmation link before signing in.");
        setPassword("");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create account.");
    } finally {
      setBusy(false);
    }
  }

  async function handleForgotPassword(event: React.FormEvent) {
    event.preventDefault();
    const cleanEmail = email.trim();
    if (!cleanEmail) {
      setError("Enter your email address.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const { error: resetError } = await supabase.auth.resetPasswordForEmail(cleanEmail, {
        redirectTo: `${window.location.origin}/?reset=1`,
      });
      if (resetError) {
        setError(resetError.message);
        return;
      }
      setNotice("Password reset link sent. Check your inbox and spam folder.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send reset email.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdatePassword(event: React.FormEvent) {
    event.preventDefault();
    if (password.length < 6) {
      setError("New password must be at least 6 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const { error: updateError } = await supabase.auth.updateUser({ password });
      if (updateError) {
        setError(updateError.message);
        return;
      }
      setPassword("");
      setConfirmPassword("");
      setMode("signin");
      if (window.location.search.includes("reset=1") || window.location.hash.includes("type=recovery")) {
        window.history.replaceState(null, "", window.location.pathname);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update password.");
    } finally {
      setBusy(false);
    }
  }

  const emailInvalid = email.trim().length > 0 && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
  const passwordTooShort = mode !== "signin" && mode !== "forgot" && password.length > 0 && password.length < 6;
  const passwordsDiffer = mode === "recovery" && confirmPassword.length > 0 && password !== confirmPassword;

  if (checking) {
    return (
      <main className="flex min-h-dvh items-center justify-center bg-[#FAF9F6] px-4">
        <p className="text-muted">Checking your kitchen…</p>
      </main>
    );
  }

  if (!isSupabaseConfigured) {
    return (
      <main className="flex min-h-dvh items-center justify-center px-4 py-10">
        <div className="w-full max-w-md rounded-3xl bg-card p-6 ring-1 ring-black/5">
          <p className="font-serif text-4xl tracking-tight text-ink">Pantry</p>
          <p className="mt-3 text-base text-[#9a3412]">
            Authentication is not configured. Set <code className="rounded bg-paper px-1.5 py-0.5">NEXT_PUBLIC_SUPABASE_URL</code> and{" "}
            <code className="rounded bg-paper px-1.5 py-0.5">NEXT_PUBLIC_SUPABASE_ANON_KEY</code>.
          </p>
        </div>
      </main>
    );
  }

  if (session && mode === "recovery") {
    return (
      <main className="flex min-h-dvh items-center justify-center px-4 py-10">
        <div className="w-full max-w-md rounded-3xl bg-card p-6 shadow-sm ring-1 ring-black/5">
          <p className="text-xs font-semibold uppercase tracking-wider text-herb">Account recovery</p>
          <h1 className="mt-1 font-serif text-3xl tracking-tight text-ink">Set a new password</h1>
          <p className="mt-1 text-sm text-muted">Choose a new password for your Pantry account.</p>

          <form onSubmit={handleUpdatePassword} className="mt-5 space-y-3">
            <div>
              <label htmlFor="recovery-password" className="block text-sm font-semibold text-ink">
                New password
              </label>
              <input
                id="recovery-password"
                type="password"
                autoComplete="new-password"
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="At least 6 characters"
                aria-invalid={passwordTooShort}
                className={`mt-1 h-12 w-full rounded-2xl bg-[#FAF9F6] px-3.5 outline-none ring-1 focus:ring-herb ${
                  passwordTooShort ? "ring-[#9a3412]" : "ring-black/10"
                }`}
              />
              {passwordTooShort ? <p className="mt-1 text-sm text-[#9a3412]">Use at least 6 characters.</p> : null}
            </div>
            <div>
              <label htmlFor="recovery-confirm" className="block text-sm font-semibold text-ink">
                Confirm new password
              </label>
              <input
                id="recovery-confirm"
                type="password"
                autoComplete="new-password"
                required
                minLength={6}
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Repeat new password"
                aria-invalid={passwordsDiffer}
                className={`mt-1 h-12 w-full rounded-2xl bg-[#FAF9F6] px-3.5 outline-none ring-1 focus:ring-herb ${
                  passwordsDiffer ? "ring-[#9a3412]" : "ring-black/10"
                }`}
              />
              {passwordsDiffer ? <p className="mt-1 text-sm text-[#9a3412]">Passwords do not match.</p> : null}
            </div>

            {error ? (
              <p role="alert" className="rounded-2xl bg-[#fde8e2] px-3.5 py-2.5 text-sm text-[#9a3412]">
                {error}
              </p>
            ) : null}

            <button
              type="submit"
              disabled={busy}
              className="h-12 w-full rounded-2xl bg-herb font-semibold text-white disabled:opacity-50"
            >
              {busy ? "Saving password…" : "Save new password"}
            </button>
          </form>
        </div>
      </main>
    );
  }

  if (session) {
    return <>{children}</>;
  }

  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-3xl bg-card p-6 shadow-sm ring-1 ring-black/5">
        <header>
          <p className="inline-flex rounded-full bg-stone-100 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-stone-900">
            PantryChef
          </p>
          <h1 className="mt-3 font-serif text-4xl tracking-tight text-ink">Your kitchen, kept apart</h1>
          <p className="mt-2 text-base text-muted">
            Save Instagram recipes. Cook with what&apos;s actually in your kitchen.
          </p>
        </header>

        <div className="mt-5 grid grid-cols-2 rounded-2xl bg-paper p-1 ring-1 ring-black/5">
          <button
            type="button"
            onClick={() => switchMode("signin")}
            aria-pressed={mode === "signin"}
            className={`h-10 rounded-xl text-sm font-semibold transition-colors ${
              mode === "signin" ? "bg-card text-ink shadow-xs" : "text-muted"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => switchMode("signup")}
            aria-pressed={mode === "signup"}
            className={`h-10 rounded-xl text-sm font-semibold transition-colors ${
              mode === "signup" ? "bg-card text-ink shadow-xs" : "text-muted"
            }`}
          >
            Create Account
          </button>
        </div>

        <form
          onSubmit={mode === "signin" ? handleSignIn : mode === "signup" ? handleSignUp : handleForgotPassword}
          className="mt-5 space-y-3"
        >
          <div>
            <label htmlFor="auth-email" className="block text-sm font-semibold text-ink">
              Email
            </label>
            <input
              id="auth-email"
              type="email"
              autoComplete="email"
              inputMode="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              aria-invalid={emailInvalid}
              className={`mt-1 h-12 w-full rounded-2xl bg-[#FAF9F6] px-3.5 outline-none ring-1 focus:ring-herb ${
                emailInvalid ? "ring-[#9a3412]" : "ring-black/10"
              }`}
            />
            {emailInvalid ? (
              <p className="mt-1 text-sm text-[#9a3412]">Enter a valid email address.</p>
            ) : null}
          </div>

          {mode !== "forgot" ? (
            <div>
              <label htmlFor="auth-password" className="block text-sm font-semibold text-ink">
                Password
              </label>
              <input
                id="auth-password"
                type="password"
                autoComplete={mode === "signin" ? "current-password" : "new-password"}
                required
                minLength={6}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "signup" ? "At least 6 characters" : "Your password"}
                aria-invalid={passwordTooShort}
                className={`mt-1 h-12 w-full rounded-2xl bg-[#FAF9F6] px-3.5 outline-none ring-1 focus:ring-herb ${
                  passwordTooShort ? "ring-[#9a3412]" : "ring-black/10"
                }`}
              />
              {passwordTooShort ? (
                <p className="mt-1 text-sm text-[#9a3412]">Use at least 6 characters.</p>
              ) : null}
            </div>
          ) : null}

          {error ? (
            <p role="alert" className="rounded-2xl bg-[#fde8e2] px-3.5 py-2.5 text-sm text-[#9a3412]">
              {error}
            </p>
          ) : null}

          {notice ? (
            <p role="status" className="rounded-2xl bg-[#e7f3ef] px-3.5 py-2.5 text-sm text-herb">
              {notice}
            </p>
          ) : null}

          <button
            type="submit"
            disabled={busy}
            className="h-12 w-full rounded-2xl bg-herb font-semibold text-white disabled:opacity-50"
          >
            {busy
              ? mode === "signin"
                ? "Signing in…"
                : mode === "signup"
                  ? "Creating account…"
                  : "Sending link…"
              : mode === "signin"
                ? "Sign In"
                : mode === "signup"
                  ? "Create Account"
                  : "Send Reset Link"}
          </button>
        </form>

        <div className="mt-4 text-center">
          {mode !== "forgot" ? (
            <button
              type="button"
              onClick={() => switchMode("forgot")}
              className="text-sm font-semibold text-herb hover:underline"
            >
              Forgot password?
            </button>
          ) : (
            <button
              type="button"
              onClick={() => switchMode("signin")}
              className="text-sm font-semibold text-herb hover:underline"
            >
              Back to Sign In
            </button>
          )}
        </div>

        {/* Modular OAuth slot — uncomment to enable Google sign-in once configured in Supabase:
        <div className="mt-5 border-t border-line pt-4">
          <button
            type="button"
            onClick={() =>
              supabase.auth.signInWithOAuth({
                provider: "google",
                options: { redirectTo: window.location.origin },
              })
            }
            className="h-12 w-full rounded-2xl bg-paper font-semibold text-ink ring-1 ring-black/10"
          >
            Continue with Google
          </button>
        </div>
        */}
      </div>
    </main>
  );
}
