import React, { useState } from "react";
import { api } from "./api.js";
import { ErrorMessage } from "./ui.jsx";

export default function Login({ onLogin, message, help }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onLogin(await api("/session/login", { method: "POST", json: { username, password } }));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPassword("");
      setBusy(false);
    }
  }

  return (
    <main className="login-shell">
      <form className="login-card" onSubmit={submit}>
        <img className="brand-mark" alt="" src="/icons/icon.svg" />
        <h1>Accedi a HomeServer</h1>
        <label htmlFor="login-username">Username</label>
        <input id="login-username" autoComplete="username" maxLength={64} value={username}
          onChange={(event) => setUsername(event.target.value)} required />
        <label htmlFor="login-password">Password</label>
        <input id="login-password" type="password" autoComplete="current-password" maxLength={128}
          value={password} onChange={(event) => setPassword(event.target.value)} required />
        {(error || message) && <ErrorMessage>{error || message}</ErrorMessage>}
        <button className="button primary full" disabled={busy}>{busy ? "Verifica…" : "Accedi"}</button>
        <details className="login-foot" open={help || undefined}>
          <summary>Primo accesso o password dimenticata</summary>
          Sul server, esegui <code>docker compose exec backend python -m app.accounts</code> per creare o recuperare l’admin.
        </details>
      </form>
    </main>
  );
}
