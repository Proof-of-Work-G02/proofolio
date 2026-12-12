import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { authClient } from "../api/index.ts";
import { ApiError } from "../api/errors.ts";
import { subscribeToSessionExpiration } from "./sessionEvents.ts";
import type { AuthClient, AuthUser } from "./client.ts";

type AuthStatus = "loading" | "authenticated" | "unauthenticated" | "error";

interface AuthContextValue {
  status: AuthStatus;
  user: AuthUser | null;
  csrfToken: string | null;
  error: string | null;
  logoutError: string | null;
  isLoggingOut: boolean;
  refresh(): Promise<void>;
  loginWithTestUser(): Promise<void>;
  logout(): Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({
  children,
  client = authClient,
}: {
  children: ReactNode;
  client?: AuthClient;
}) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [csrfToken, setCsrfToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  const clearAuth = useCallback(() => {
    setUser(null);
    setCsrfToken(null);
    setError(null);
    setLogoutError(null);
    setStatus("unauthenticated");
  }, []);

  const acceptSession = useCallback((session: Awaited<ReturnType<AuthClient["getMe"]>>) => {
    setUser(session.user);
    setCsrfToken(session.csrfToken);
    setError(null);
    setLogoutError(null);
    setStatus("authenticated");
  }, []);

  const acceptFailure = useCallback((cause: unknown) => {
    setUser(null);
    setCsrfToken(null);
    if (cause instanceof ApiError && cause.status === 401) {
      setError(null);
      setStatus("unauthenticated");
    } else {
      setError(cause instanceof Error ? cause.message : "Could not check your session.");
      setStatus("error");
    }
  }, []);

  const refresh = useCallback(async () => {
    setStatus("loading");
    setError(null);
    try {
      acceptSession(await client.getMe());
    } catch (cause) {
      acceptFailure(cause);
    }
  }, [acceptFailure, acceptSession, client]);

  const loginWithTestUser = useCallback(async () => {
    await client.loginWithTestUser();
    await refresh();
  }, [client, refresh]);

  const logout = useCallback(async () => {
    if (status !== "authenticated") return;
    setIsLoggingOut(true);
    setLogoutError(null);
    try {
      await client.logout();
      clearAuth();
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) {
        clearAuth();
      } else {
        setLogoutError(cause instanceof Error ? cause.message : "Could not sign out.");
      }
    } finally {
      setIsLoggingOut(false);
    }
  }, [clearAuth, client, status]);

  useEffect(() => {
    const unsubscribe = subscribeToSessionExpiration(() => {
      client.invalidate();
      clearAuth();
    });
    void client.getMe().then(acceptSession, acceptFailure);
    return unsubscribe;
  }, [acceptFailure, acceptSession, clearAuth, client]);

  return (
    <AuthContext.Provider
      value={{
        status,
        user,
        csrfToken,
        error,
        logoutError,
        isLoggingOut,
        refresh,
        loginWithTestUser,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (context === null) throw new Error("useAuth must be used within an AuthProvider.");
  return context;
}
