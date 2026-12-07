import { useCallback, useEffect, useRef, useState } from "react";
import { AUTH_EXPIRED_EVENT, getToken, setToken } from "./api.js";
import Login from "./components/Login.jsx";
import Shell from "./components/Shell.jsx";
import { AppSettingsProvider, useToast } from "./ui.jsx";
import { markAppHealthy } from "./components/ErrorBoundary.jsx";

export default function App() {
  const toast = useToast();
  const [token, setTok] = useState(getToken);
  const tokenRef = useRef(token);
  tokenRef.current = token;

  useEffect(() => {
    markAppHealthy();
  }, []);

  const onLogin = useCallback((t) => {
    setToken(t);
    setTok(t);
  }, []);

  // Stable identity: pages put onLogout in effect dependencies.
  const onLogout = useCallback(() => {
    setToken(null);
    setTok(null);
  }, []);

  // Any request that gets a 401 sends the admin back to sign-in, wherever it happened.
  useEffect(() => {
    const expired = () => {
      if (tokenRef.current) toast.info("Your session expired. Please sign in again.");
      setTok(null);
    };
    window.addEventListener(AUTH_EXPIRED_EVENT, expired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, expired);
  }, [toast]);

  // Signing out in another tab signs out here too.
  useEffect(() => {
    const onStorage = (e) => {
      if (e.key === null || e.key === "hackathon:token") setTok(getToken());
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  return (
    <AppSettingsProvider authed={!!token}>
      {token ? <Shell onLogout={onLogout} /> : <Login onLogin={onLogin} />}
    </AppSettingsProvider>
  );
}
