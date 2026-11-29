"use client";

import type { Session } from "@supabase/supabase-js";
import { useEffect, useState } from "react";
import { isSupabaseConfigured, supabase } from "@/lib/supabase";

type AuthMode = "signin" | "signup" | "forgot" | "recovery";

type PasswordStrength = {
  checks: { key: string; label: string; met: boolean }[];
  score: number;
  isAcceptable: boolean;
  label: "Weak" | "Fair" | "Good" | "Strong";
  barColor: string;
  textColor: string;
  missingLabels: string[];
};

function evaluatePassword(value: string): PasswordStrength {
  const checks = [
    { key: "length", label: "8+ characters", met: value.length >= 8 },
    { key: "casing", label: "Upper & lowercase", met: /[a-z]/.test(value) && /[A-Z]/.test(value) },
    { key: "number", label: "A number", met: /\d/.test(value) },
    { key: "special", label: "A special character", met: /[^A-Za-z0-9]/.test(value) },
  ];
  const score = checks.filter((item) => item.met).length;
  const isAcceptable = checks[0].met && score >= 3;
  const label = score <= 1 ? "Weak" : score === 2 ? "Fair" : score === 3 ? "Good" : "Strong";
  const barColor =
    score <= 1 ? "bg-rose-500" : score === 2 ? "bg-amber-500" : score === 3 ? "bg-emerald-500" : "bg-emerald-600";
  const textColor = score <= 1 ? "text-rose-700" : score === 2 ? "text-amber-700" : "text-emerald-700";
  const missingLabels = checks.filter((item) => !item.met).map((item) => item.label);
  return { checks, score, isAcceptable, label, barColor, textColor, missingLabels };
}

function PasswordStrengthMeter({ password }: { password: string }) {
  const strength = evaluatePassword(password);
  return (
    <div className="mt-2 space-y-1.5">
      <div className="flex items-center gap-2">
        <div className="grid flex-1 grid-cols-4 gap-1.5" aria-hidden="true">
          {[0, 1, 2, 3].map((idx) => (
            <span
              key={idx}
              className={`h-1.5 rounded-full transition-colors ${
                password.length > 0 && idx < strength.score ? strength.barColor : "bg-black/10"
              }`}
            />
          ))}
        </div>
        {password.length > 0 ? (
          <span className={`text-xs font-semibold ${strength.textColor}`}>{strength.label}</span>
        ) : null}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
        {strength.checks.map((item) => (
          <span key={item.key} className={item.met ? "font-medium text-emerald-700" : "text-muted"}>
            {item.met ? "✓" : "○"} {item.label}
          </span>
        ))}
      </div>
    </div>
  );
}

export function AuthGate({ children }: { children: React.ReactNode }) {
  const [checking, setChecking] = useState(isSupabaseConfigured);
  const [session, setSession] = useState<Session | null>(null);
  const [mode, setMode] = useState<AuthMode>("signin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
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
        setName("");
        setPassword("");
        setConfirmPassword("");
        setShowPassword(false);
        setShowConfirmPassword(false);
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
    setName("");
    setPassword("");
    setConfirmPassword("");
    setShowPassword(false);
    setShowConfirmPassword(false);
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
    const cleanName = name.trim();
    if (cleanName.length < 2) {
      setError("Please enter your name (at least 2 characters).");
      return;
    }
    const strength = evaluatePassword(password);
    if (!strength.isAcceptable) {
      setError(
        `Password needs at least 8 characters and 3 of 4 rules (missing: ${strength.missingLabels.join(", ")}).`,
      );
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
          data: { full_name: cleanName },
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
    const strength = evaluatePassword(password);
    if (!strength.isAcceptable) {
      setError(
        `Password needs at least 8 characters and 3 of 4 rules (missing: ${strength.missingLabels.join(", ")}).`,
      );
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
      setShowPassword(false);
      setShowConfirmPassword(false);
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

  if (checking) {
    return (
      <main className="flex min-h-dvh items-center justify-center px-4">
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
    const recoveryStrength = evaluatePassword(password);
    return (
      <main className="flex min-h-dvh items-center justify-center px-4 py-10">
        <div className="w-full max-w-md rounded-3xl bg-card p-6 shadow-sm ring-1 ring-black/5">
          <p className="text-xs font-semibold uppercase tracking-wider text-herb">Account recovery</p>
          <h1 className="mt-1 font-serif text-3xl tracking-tight text-ink">Set a new password</h1>
          <p className="mt-1 text-sm text-muted">Choose a strong password for your Pantry account.</p>

          <form onSubmit={handleUpdatePassword} className="mt-5 space-y-3">
            <div>
              <label htmlFor="recovery-password" className="block text-sm font-semibold text-ink">
                New password
              </label>
              <div className="relative mt-1">
                <input
                  id="recovery-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 8 characters"
                  className="h-12 w-full rounded-2xl bg-paper pl-3.5 pr-16 ring-1 ring-black/10 outline-none focus:ring-herb"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute inset-y-0 right-2 flex items-center px-2 text-xs font-semibold text-muted hover:text-ink"
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              <PasswordStrengthMeter password={password} />
            </div>
            <div>
              <label htmlFor="recovery-confirm" className="block text-sm font-semibold text-ink">
                Confirm new password
              </label>
              <div className="relative mt-1">
                <input
                  id="recovery-confirm"
                  type={showConfirmPassword ? "text" : "password"}
                  autoComplete="new-password"
                  required
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Repeat new password"
                  className="h-12 w-full rounded-2xl bg-paper pl-3.5 pr-16 ring-1 ring-black/10 outline-none focus:ring-herb"
                />
                <button
                  type="button"
                  onClick={() => setShowConfirmPassword((prev) => !prev)}
                  aria-label={showConfirmPassword ? "Hide confirm password" : "Show confirm password"}
                  className="absolute inset-y-0 right-2 flex items-center px-2 text-xs font-semibold text-muted hover:text-ink"
                >
                  {showConfirmPassword ? "Hide" : "Show"}
                </button>
              </div>
            </div>

            {error ? (
              <p role="alert" className="rounded-2xl bg-[#fde8e2] px-3.5 py-2.5 text-sm text-[#9a3412]">
                {error}
              </p>
            ) : null}

            <button
              type="submit"
              disabled={busy || !recoveryStrength.isAcceptable}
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

  const signupStrength = evaluatePassword(password);
  const signupBlocked = mode === "signup" && (name.trim().length < 2 || !signupStrength.isAcceptable);

  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="w-full max-w-md rounded-3xl bg-card p-6 shadow-sm ring-1 ring-black/5">
        <header>
          <p className="font-serif text-[2.6rem] leading-none tracking-tight text-ink">Pantry</p>
          <p className="mt-2 text-base text-muted">
            {mode === "signin"
              ? "Sign in to open your recipes, pantry, and shopping list."
              : mode === "signup"
                ? "Create your personal kitchen account."
                : "Enter your email to get a password reset link."}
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
          {mode === "signup" ? (
            <div>
              <label htmlFor="auth-name" className="block text-sm font-semibold text-ink">
                Name
              </label>
              <input
                id="auth-name"
                type="text"
                autoComplete="name"
                required
                minLength={2}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Your name"
                className="mt-1 h-12 w-full rounded-2xl bg-paper px-3.5 ring-1 ring-black/10 outline-none focus:ring-herb"
              />
            </div>
          ) : null}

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
              className="mt-1 h-12 w-full rounded-2xl bg-paper px-3.5 ring-1 ring-black/10 outline-none focus:ring-herb"
            />
          </div>

          {mode !== "forgot" ? (
            <div>
              <label htmlFor="auth-password" className="block text-sm font-semibold text-ink">
                Password
              </label>
              <div className="relative mt-1">
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={mode === "signin" ? "current-password" : "new-password"}
                  required
                  minLength={mode === "signup" ? 8 : 6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === "signup" ? "At least 8 characters" : "Your password"}
                  className="h-12 w-full rounded-2xl bg-paper pl-3.5 pr-16 ring-1 ring-black/10 outline-none focus:ring-herb"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute inset-y-0 right-2 flex items-center px-2 text-xs font-semibold text-muted hover:text-ink"
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
              {mode === "signup" ? <PasswordStrengthMeter password={password} /> : null}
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
            disabled={busy || signupBlocked}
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
