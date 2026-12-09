import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { User } from '../types';
import { authApi, setOnUnauthorizedHandler } from '../services/api';
import { queryClient } from '../lib/queryClient';

interface AuthContextType {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string, role?: string) => Promise<void>;
  loginDemo: () => Promise<void>;
  logout: () => void;
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined);

function safeReadStoredUser(): User | null {
  try {
    const saved = localStorage.getItem('continuum_user');
    return saved ? (JSON.parse(saved) as User) : null;
  } catch {
    localStorage.removeItem('continuum_user');
    return null;
  }
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(safeReadStoredUser);
  const [token, setToken] = useState<string | null>(() => {
    try {
      return localStorage.getItem('continuum_token');
    } catch {
      return null;
    }
  });
  // Do NOT block hydrated SPA UI if both token & user are already in localStorage
  const [isLoading, setIsLoading] = useState<boolean>(() => {
    const hasToken = !!localStorage.getItem('continuum_token');
    const hasUser = !!safeReadStoredUser();
    return hasToken && !hasUser;
  });

  const clearAuthSession = useCallback(() => {
    localStorage.removeItem('continuum_token');
    localStorage.removeItem('continuum_user');
    localStorage.removeItem('continuum_selected_project_id');
    queryClient.clear();
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    setOnUnauthorizedHandler(clearAuthSession);
    return () => setOnUnauthorizedHandler(null);
  }, [clearAuthSession]);

  useEffect(() => {
    let active = true;
    const checkAuth = async () => {
      const storedToken = localStorage.getItem('continuum_token');
      if (storedToken) {
        try {
          const profile = await authApi.getCurrentUser();
          if (!active) return;
          setUser(profile);
          localStorage.setItem('continuum_user', JSON.stringify(profile));
        } catch (err: any) {
          if (!active) return;
          // Only invalidate stored session on explicit 401/403 auth rejection, not transient cold-start timeouts
          const status = err?.response?.status;
          if (status === 401 || status === 403) {
            clearAuthSession();
          }
        }
      }
      if (active) setIsLoading(false);
    };
    checkAuth();
    return () => {
      active = false;
    };
  }, [clearAuthSession]);

  const login = async (email: string, password: string) => {
    const res = await authApi.login({ email, password });
    queryClient.clear();
    localStorage.removeItem('continuum_selected_project_id');
    localStorage.setItem('continuum_token', res.access_token);
    localStorage.setItem('continuum_user', JSON.stringify(res.user));
    setToken(res.access_token);
    setUser(res.user);
  };

  const register = async (name: string, email: string, password: string, role?: string) => {
    const res = await authApi.register({ name, email, password, role });
    queryClient.clear();
    localStorage.removeItem('continuum_selected_project_id');
    localStorage.setItem('continuum_token', res.access_token);
    localStorage.setItem('continuum_user', JSON.stringify(res.user));
    setToken(res.access_token);
    setUser(res.user);
  };

  const loginDemo = async () => {
    await login('demo@continuum.ai', 'password123');
  };

  const logout = () => {
    void authApi.logout();
    clearAuthSession();
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        isAuthenticated: !!token,
        isLoading,
        login,
        register,
        loginDemo,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

