import React, { useState, useEffect, useRef, useCallback } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import {
  BackendHealthStatus,
  checkBackendHealthWithRetry,
  classifyApiError,
} from '../services/api';
import { ArrowRight, Lock, Mail, User, Eye, EyeOff, AlertCircle, RefreshCw, Sparkles, Clock } from 'lucide-react';
import { BrandLogo, ContinuumSymbol } from '../components/common/BrandLogo';

export const LoginPage: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, login, register, loginDemo } = useAuth();

  const getPostLoginTarget = useCallback(() => {
    const fromState = (location.state as { from?: string } | null)?.from;
    let stored: string | null = null;
    try {
      stored = sessionStorage.getItem('continuum_post_login_redirect');
    } catch {
      stored = null;
    }
    const candidate = fromState || stored || '/';
    if (candidate.startsWith('/') && !candidate.startsWith('//') && !candidate.startsWith('/login')) {
      return candidate;
    }
    return '/';
  }, [location.state]);

  const consumePostLoginTarget = useCallback(() => {
    const target = getPostLoginTarget();
    try {
      sessionStorage.removeItem('continuum_post_login_redirect');
    } catch {
      // ignore
    }
    return target;
  }, [getPostLoginTarget]);

  const [isSignUp, setIsSignUp] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorCategory, setErrorCategory] = useState<string | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendHealthStatus>('checking');
  const [statusDetail, setStatusDetail] = useState<string>('Connecting to backend...');
  const healthAbortRef = useRef<AbortController | null>(null);

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState('TEAM_MEMBER');

  const isLocalHost =
    typeof window !== 'undefined' &&
    (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1');

  const checkBackend = useCallback(async () => {
    healthAbortRef.current?.abort();
    const controller = new AbortController();
    healthAbortRef.current = controller;

    setBackendStatus('checking');
    setStatusDetail('Checking Backend...');
    try {
      const result = await checkBackendHealthWithRetry({
        signal: controller.signal,
        maxAttempts: isLocalHost ? 2 : 4,
        attemptTimeoutMs: isLocalHost ? 5000 : 12000,
        delaysMs: isLocalHost ? [1000] : [1500, 3000, 5000],
        onProgress: ({ status, detail }) => {
          if (!controller.signal.aborted) {
            setBackendStatus(status);
            setStatusDetail(detail);
          }
        },
      });
      if (!controller.signal.aborted) {
        setBackendStatus(result.status);
        setStatusDetail(result.detail);
      }
    } catch {
      // Aborted on unmount or superseded by manual retry
    }
  }, [isLocalHost]);

  useEffect(() => {
    void checkBackend();
    return () => {
      healthAbortRef.current?.abort();
    };
  }, [checkBackend]);

  if (user) {
    return <Navigate to={getPostLoginTarget()} replace />;
  }

  const handleAuthFailure = (err: any) => {
    const classified = classifyApiError(err, isLocalHost);
    setErrorCategory(classified.category);
    setError(classified.message);

    // If the server explicitly responded with 4xx (invalid credentials, lockout, validation),
    // the authentication API IS reachable — do not mislabel it as offline/unreachable.
    if (!classified.retryable && classified.status && classified.status < 500) {
      setBackendStatus('online');
      setStatusDetail('Connected');
    } else if (classified.category === 'waking_up') {
      setBackendStatus('waking_up');
      setStatusDetail('Backend server is waking up from idle sleep...');
      void checkBackend();
    } else {
      setBackendStatus('offline');
      setStatusDetail('Backend API Unreachable');
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setErrorCategory(null);

    if (isSignUp) {
      if (!name.trim()) {
        setErrorCategory('validation');
        setError('Full name is required.');
        return;
      }
      if (password.length < 8) {
        setErrorCategory('validation');
        setError('Password must be at least 8 characters long.');
        return;
      }
    }

    setLoading(true);
    try {
      if (isSignUp) {
        await register(name.trim(), email.trim(), password, role);
      } else {
        await login(email.trim(), password);
      }
      setBackendStatus('online');
      navigate(consumePostLoginTarget(), { replace: true });
    } catch (err: any) {
      handleAuthFailure(err);
    } finally {
      setLoading(false);
    }
  };

  const handleDemoLogin = async () => {
    setError(null);
    setErrorCategory(null);
    setIsSignUp(false);
    setEmail('demo@continuum.ai');
    setPassword('password123');
    setLoading(true);
    try {
      await loginDemo();
      setBackendStatus('online');
      navigate(consumePostLoginTarget(), { replace: true });
    } catch (err: any) {
      handleAuthFailure(err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col justify-center items-center p-4 relative overflow-hidden">
      <div className="absolute top-1/4 left-1/2 -translate-x-1/2 w-96 h-96 bg-teal-500/10 rounded-full blur-3xl pointer-events-none" />

      <div className="text-center mb-5 relative z-10 max-w-md mx-auto">
        <div className="flex justify-center mb-2.5">
          <BrandLogo variant="full" theme="dark" size="lg" showTagline to="/login" />
        </div>
        <p className="text-xs text-slate-300 leading-relaxed">
          Preserve institutional knowledge, reconstruct employee contributions, and enable seamless project handovers with evidence-grounded intelligence.
        </p>

        <div className="mt-3">
          {backendStatus === 'online' && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-medium bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              {isLocalHost ? 'Backend Connected (Port 8000)' : 'Backend API Connected'}
            </span>
          )}
          {backendStatus === 'degraded' && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-medium bg-teal-500/10 text-teal-300 border border-teal-500/20">
              <span className="w-2 h-2 rounded-full bg-teal-400 animate-pulse" />
              Auth Connected (Vector Search Degraded)
            </span>
          )}
          {backendStatus === 'waking_up' && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-medium bg-sky-500/10 text-sky-300 border border-sky-500/20">
              <Clock className="w-3 h-3 animate-pulse text-sky-400" />
              {statusDetail || 'Backend Waking Up (Cold Start)...'}
            </span>
          )}
          {backendStatus === 'offline' && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-medium bg-amber-500/10 text-amber-300 border border-amber-500/20">
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
              {isLocalHost ? 'Backend Offline (Port 8000)' : 'Backend API Unreachable'}
              <button
                type="button"
                aria-label="Retry backend health check"
                onClick={() => void checkBackend()}
                className="ml-1 text-slate-300 hover:text-white cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
              </button>
            </span>
          )}
          {backendStatus === 'checking' && (
            <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[11px] font-medium bg-slate-800 text-slate-300 border border-slate-700">
              <RefreshCw className="w-3 h-3 animate-spin text-teal-400" />
              Checking Backend...
            </span>
          )}
        </div>
      </div>

      <div className="bg-slate-900 border border-slate-800 rounded-2xl shadow-2xl w-full max-w-md p-8 relative z-10">
        {backendStatus === 'waking_up' && !error && (
          <div className="mb-4 p-3 bg-sky-500/10 border border-sky-500/25 rounded-lg text-sky-200 text-xs flex items-start gap-2">
            <Clock className="w-4 h-4 shrink-0 mt-0.5 text-sky-400" />
            <span className="leading-relaxed">
              Backend server is waking from free-tier sleep (~30–50s). You can still enter credentials and submit — Sign In retries automatically.
            </span>
          </div>
        )}
        <div className="flex p-1 bg-slate-950 rounded-lg mb-6 border border-slate-800">
          <button
            type="button"
            onClick={() => {
              setIsSignUp(false);
              setError(null);
              setErrorCategory(null);
            }}
            className={`flex-1 py-1.5 text-xs font-semibold rounded-md transition-all ${
              !isSignUp ? 'bg-slate-800 text-white shadow-xs' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => {
              setIsSignUp(true);
              setError(null);
              setErrorCategory(null);
            }}
            className={`flex-1 py-1.5 text-xs font-semibold rounded-md transition-all ${
              isSignUp ? 'bg-slate-800 text-white shadow-xs' : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            Create Account
          </button>
        </div>

        {error && (
          <div
            role="alert"
            className={`mb-4 p-3 rounded-lg text-xs flex items-start gap-2 border ${
              errorCategory === 'waking_up'
                ? 'bg-amber-500/10 border-amber-500/30 text-amber-200'
                : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
            }`}
          >
            <AlertCircle
              className={`w-4 h-4 shrink-0 mt-0.5 ${
                errorCategory === 'waking_up' ? 'text-amber-400' : 'text-rose-400'
              }`}
            />
            <div className="leading-relaxed">
              <div className="font-semibold mb-0.5">
                {errorCategory === 'invalid_credentials'
                  ? 'Invalid Credentials'
                  : errorCategory === 'rate_limited'
                    ? 'Account Temporarily Locked'
                    : errorCategory === 'auth_failure'
                      ? 'Authentication Restricted'
                      : errorCategory === 'waking_up'
                        ? 'Backend Waking Up'
                        : errorCategory === 'unavailable'
                          ? 'Backend Unavailable'
                          : 'Sign In Error'}
              </div>
              <span>{error}</span>
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {isSignUp && (
            <div>
              <label htmlFor="auth-name" className="block text-xs font-medium text-slate-300 mb-1">
                Full Name
              </label>
              <div className="relative">
                <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  id="auth-name"
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Alex Mercer"
                  className="w-full pl-9 pr-3 py-2 text-xs bg-slate-950 border border-slate-800 rounded-lg text-white placeholder:text-slate-400 focus:outline-none focus:border-teal-500"
                />
              </div>
            </div>
          )}

          <div>
            <label htmlFor="auth-email" className="block text-xs font-medium text-slate-300 mb-1">
              Work Email
            </label>
            <div className="relative">
              <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                id="auth-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                className="w-full pl-9 pr-3 py-2 text-xs bg-slate-950 border border-slate-800 rounded-lg text-white placeholder:text-slate-400 focus:outline-none focus:border-teal-500"
              />
            </div>
          </div>

          <div>
            <label htmlFor="auth-password" className="block text-xs font-medium text-slate-300 mb-1">
              Password
            </label>
            <div className="relative">
              <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                id="auth-password"
                type={showPassword ? 'text' : 'password'}
                required
                minLength={isSignUp ? 8 : undefined}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={isSignUp ? 'Minimum 8 characters' : 'Enter your password'}
                className="w-full pl-9 pr-10 py-2 text-xs bg-slate-950 border border-slate-800 rounded-lg text-white placeholder:text-slate-400 focus:outline-none focus:border-teal-500"
              />
              <button
                type="button"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                onClick={() => setShowPassword(!showPassword)}
                className="p-1 text-slate-400 hover:text-slate-200 absolute right-2.5 top-1/2 -translate-y-1/2"
              >
                {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          {isSignUp && (
            <div>
              <label htmlFor="auth-role" className="block text-xs font-medium text-slate-300 mb-1">
                Workspace Role
              </label>
              <select
                id="auth-role"
                value={role}
                onChange={(e) => setRole(e.target.value)}
                className="w-full px-3 py-2 text-xs bg-slate-950 border border-slate-800 rounded-lg text-white focus:outline-none focus:border-teal-500"
              >
                <option value="PROJECT_MANAGER">Project Manager</option>
                <option value="TEAM_MEMBER">Team Member (Developer)</option>
                <option value="INCOMING_MEMBER">Incoming Member (Successor)</option>
              </select>
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-2.5 px-4 bg-teal-400 hover:bg-teal-300 text-slate-950 font-bold rounded-lg text-xs transition-colors flex items-center justify-center gap-1.5 shadow-md shadow-teal-500/10 disabled:opacity-50 mt-2 cursor-pointer"
          >
            {loading ? 'Authenticating...' : isSignUp ? 'Create Continuum Account' : 'Sign In to Workspace'}
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </form>

        <div className="mt-6 pt-6 border-t border-slate-800 text-center">
          <p className="text-[11px] text-slate-400 mb-2.5">Evaluating with sample workspace data?</p>
          <button
            type="button"
            onClick={handleDemoLogin}
            disabled={loading}
            className="w-full py-2 px-3 bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700/80 rounded-lg text-xs font-medium transition-colors flex items-center justify-center gap-2 cursor-pointer"
          >
            <Sparkles className="w-3.5 h-3.5 text-teal-400" />
            1-Click Demo Login (demo@continuum.ai)
          </button>
        </div>
      </div>

      <div className="mt-6 text-center text-slate-400 text-[11px] flex items-center gap-2 relative z-10">
        <ContinuumSymbol theme="dark" className="w-4 h-4" />
        <span>Continuum AI {'\u2022'} People Change. Knowledge Continues.</span>
      </div>
    </div>
  );
};
