import { Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { AppFrame } from "../components/AppFrame";
import { ErrorBanner } from "../components/common";
import { Button, fieldClass } from "../components/ui";
import { fr } from "../i18n/fr";
import { api, session } from "../lib/api";

export function LoginPage() {
  const navigate = useNavigate();
  const [register, setRegister] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await api.post<{ access_token: string }>(
        register ? "/auth/register" : "/auth/login",
        register ? { email, password, display_name: name } : { email, password },
      );
      session.set(result.access_token);
      await navigate("/");
    } catch (failure) {
      setError(failure);
      setBusy(false);
    }
  }

  return (
    <AppFrame stageClassName="auth-stage">
      <main className="paper auth-paper">
        <div className="auth-heading">
          <h1>{register ? fr.auth.register : fr.auth.connection}</h1>
          <p className="text-sm text-muted">{fr.app.slogan}</p>
        </div>
        <form onSubmit={submit} className="auth-form">
          {error ? <ErrorBanner error={error} /> : null}
          {register && (
            <label className="block text-sm font-medium">
              {fr.auth.name}
              <input
                className={fieldClass}
                autoComplete="name"
                required
                maxLength={80}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
          )}
          <label className="block text-sm font-medium">
            {fr.auth.email}
            <input
              className={fieldClass}
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <div>
            <label htmlFor="password" className="block text-sm font-medium">
              {fr.auth.password}
            </label>
            <div className="auth-password">
              <input
                id="password"
                className={fieldClass}
                type={visible ? "text" : "password"}
                autoComplete={register ? "new-password" : "current-password"}
                aria-describedby={register ? "password-hint" : undefined}
                required
                minLength={register ? 12 : undefined}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
              <Button
                variant="ghost"
                size="icon"
                aria-label={visible ? fr.auth.hide : fr.auth.show}
                aria-pressed={visible}
                onClick={() => setVisible(!visible)}
              >
                {visible ? <EyeOff aria-hidden className="size-4" /> : <Eye aria-hidden className="size-4" />}
              </Button>
            </div>
            {register && (
              <p id="password-hint" className="mt-1 text-xs text-muted">
                {fr.auth.passwordHint}
              </p>
            )}
          </div>
          <Button type="submit" variant="primary" size="lg" className="w-full" busy={busy}>
            {register ? fr.auth.register : fr.auth.login}
          </Button>
          <Button
            variant="link"
            className="w-full text-sm"
            onClick={() => {
              setRegister(!register);
              setError(null);
            }}
          >
            {register ? fr.auth.toLogin : fr.auth.toRegister}
          </Button>
        </form>
      </main>
    </AppFrame>
  );
}
