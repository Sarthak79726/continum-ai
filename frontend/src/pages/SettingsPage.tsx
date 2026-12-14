import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import {
  Cpu,
  Database,
  Shield,
  LogOut,
  Info,
  Save,
  CheckCircle2,
  AlertCircle,
  Lock,
  Activity,
} from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { settingsApi } from '../services/api';
import { queryKeys } from '../lib/queryClient';
import { Badge } from '../components/common/Badge';
import { SkeletonBlock } from '../components/common/Skeleton';

const MODEL_PRESETS: Record<string, string[]> = {
  gemini: ['gemini-2.5-flash', 'gemini-2.0-flash', 'gemini-1.5-flash', 'gemini-1.5-pro'],
  demo: ['local-minilm-v2'],
};

export const SettingsPage: React.FC = () => {
  const { user, logout } = useAuth();
  const queryClient = useQueryClient();

  const [provider, setProvider] = useState('gemini');
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('gemini-2.5-flash');
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [probeResult, setProbeResult] = useState<any | null>(null);

  const settingsQuery = useQuery({
    queryKey: queryKeys.settings,
    queryFn: () => settingsApi.getStatus(),
    staleTime: 60_000,
  });

  useEffect(() => {
    const data = settingsQuery.data;
    if (data?.ai_engine) {
      setProvider(data.ai_engine.provider || 'gemini');
      setModel(data.ai_engine.model || 'gemini-2.5-flash');
    }
  }, [settingsQuery.data]);

  const testGeminiMutation = useMutation({
    mutationFn: () => settingsApi.testGemini(),
    onSuccess: (data) => {
      setProbeResult(data);
    },
    onError: (err: any) => {
      setProbeResult({
        ok: false,
        connection_status: 'request_failed',
        error_code: 'request_failed',
        error_detail: err?.response?.data?.detail || err?.message || 'Failed to reach backend test endpoint.',
      });
    },
  });

  const handleProviderChange = (nextProvider: string) => {
    setProvider(nextProvider);
    const presets = MODEL_PRESETS[nextProvider];
    if (presets && presets.length > 0 && !presets.includes(model)) {
      setModel(presets[0]);
    }
  };

  const updateMutation = useMutation({
    mutationFn: () => {
      const payload: { ai_provider?: string; ai_api_key?: string; ai_model?: string } = {
        ai_provider: provider,
        ai_model: model.trim() || undefined,
      };
      // Only send ai_api_key if user typed a new key so existing saved credentials remain intact
      if (apiKey.trim()) {
        payload.ai_api_key = apiKey.trim();
      }
      return settingsApi.update(payload);
    },
    onSuccess: async () => {
      setApiKey('');
      setSaveError(null);
      setSaveSuccess('AI Engine configuration saved successfully.');
      await queryClient.invalidateQueries({ queryKey: queryKeys.settings });
    },
    onError: (err: any) => {
      setSaveSuccess(null);
      setSaveError(err?.response?.data?.detail || err?.message || 'Failed to update settings.');
    },
  });

  const statusData = settingsQuery.data;
  const canEditSettings = user?.role === 'ADMIN' || user?.role === 'PROJECT_MANAGER';

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="text-xl font-bold text-slate-900 tracking-tight">System Settings & Telemetry</h1>
        <p className="text-xs text-slate-600 mt-0.5">
          Workspace profile, configurable AI provider status, and vector database persistence.
        </p>
      </div>

      {/* User Profile Card */}
      <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs">
        <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-4 flex items-center gap-2">
          <Shield className="w-4 h-4 text-teal-600" />
          Active User Profile
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <div>
            <span className="text-slate-500 text-[11px]">Full Name</span>
            <div className="font-semibold text-slate-900 mt-0.5">{user?.name}</div>
          </div>
          <div>
            <span className="text-slate-500 text-[11px]">Work Email</span>
            <div className="font-semibold text-slate-900 mt-0.5 font-mono">{user?.email}</div>
          </div>
          <div>
            <span className="text-slate-500 text-[11px]">Security Tier</span>
            <div className="mt-0.5">
              <Badge variant="active">{user?.role}</Badge>
            </div>
          </div>
        </div>
      </div>

      {/* AI Provider Telemetry & Switcher */}
      <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs">
        <div className="flex items-center justify-between mb-4">
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-2">
            <Cpu className="w-4 h-4 text-cyan-700" />
            Configurable AI Provider Engine
          </h3>
          {statusData?.ai_engine?.is_api_key_configured && (
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200">
              <Lock className="w-3 h-3" /> API Key Stored Securely
            </span>
          )}
        </div>

        {!canEditSettings && (
          <div className="mb-4 p-3 bg-amber-50 border border-amber-200 text-amber-900 rounded-lg text-xs">
            Provider settings are read-only for your role ({user?.role}). Contact a Project Manager or Admin to change inference providers.
          </div>
        )}

        {saveSuccess && (
          <div className="mb-4 p-3 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-lg text-xs flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            <span>{saveSuccess}</span>
          </div>
        )}

        {saveError && (
          <div className="mb-4 p-3 bg-rose-50 border border-rose-200 text-rose-800 rounded-lg text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
            <span>{saveError}</span>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            updateMutation.mutate();
          }}
          className="space-y-4 mb-6"
        >
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">AI Provider</label>
              <select
                value={provider}
                disabled={!canEditSettings}
                onChange={(e) => handleProviderChange(e.target.value)}
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 font-medium disabled:opacity-60"
              >
                <option value="gemini">Google Gemini API (Live LLM — Exclusive)</option>
                <option value="demo">Deterministic Extractive RAG (Offline Fallback)</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">Gemini Model</label>
              <input
                type="text"
                list="model-presets"
                disabled={!canEditSettings}
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="gemini-2.5-flash"
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 font-mono disabled:opacity-60"
              />
              <datalist id="model-presets">
                {(MODEL_PRESETS[provider] || []).map((preset) => (
                  <option key={preset} value={preset} />
                ))}
              </datalist>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                API Key {statusData?.ai_engine?.is_api_key_configured ? '(Leave blank to keep stored key)' : '(Optional)'}
              </label>
              <input
                type="password"
                disabled={!canEditSettings}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={
                  statusData?.ai_engine?.is_api_key_configured ? '•••••••••••• (configured)' : 'Enter new API Key'
                }
                className="w-full px-3 py-2 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-teal-500 font-mono disabled:opacity-60"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <button
              type="button"
              onClick={() => testGeminiMutation.mutate()}
              disabled={testGeminiMutation.isPending}
              className="px-3.5 py-2 bg-slate-100 hover:bg-slate-200 text-slate-800 border border-slate-300 font-semibold rounded-lg text-xs flex items-center gap-1.5 transition-colors disabled:opacity-50"
            >
              <Activity className="w-3.5 h-3.5 text-teal-700" />
              {testGeminiMutation.isPending ? 'Testing Gemini generateContent...' : 'Test Gemini Connection'}
            </button>

            {canEditSettings && (
              <button
                type="submit"
                disabled={updateMutation.isPending}
                className="px-4 py-2 bg-teal-700 hover:bg-teal-600 text-white font-semibold rounded-lg text-xs flex items-center gap-1.5 transition-colors shadow-xs disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                {updateMutation.isPending ? 'Updating...' : 'Save AI Configuration'}
              </button>
            )}
          </div>
        </form>

        {probeResult && (
          <div
            className={`mb-4 p-3 rounded-lg border text-xs space-y-1 ${
              probeResult.ok
                ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                : 'bg-rose-50 border-rose-200 text-rose-900'
            }`}
          >
            <div className="flex items-center justify-between font-semibold">
              <span className="flex items-center gap-1.5">
                {probeResult.ok ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                ) : (
                  <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
                )}
                {probeResult.ok
                  ? `Live Gemini Connected (${probeResult.model})`
                  : `Gemini Connection Failed (${probeResult.error_code || probeResult.connection_status})`}
              </span>
              {typeof probeResult.latency_ms === 'number' && (
                <span className="font-mono text-[11px]">{Math.round(probeResult.latency_ms)} ms</span>
              )}
            </div>
            <div className="text-[11px] font-mono opacity-85">
              Source: {probeResult.config_source || statusData?.ai_engine?.config_source || 'unknown'}
              {probeResult.http_status ? ` · HTTP ${probeResult.http_status}` : ''}
              {probeResult.error_detail ? ` · ${probeResult.error_detail}` : ''}
            </div>
          </div>
        )}

        <div className="p-3 bg-slate-50 rounded-lg border border-slate-200 text-[11px] text-slate-600 space-y-1">
          <div className="flex items-center gap-1 font-semibold text-slate-800">
            <Info className="w-3.5 h-3.5 text-teal-600" />
            Zero-Cost Local Execution Supported
          </div>
          <p className="leading-relaxed">
            When configured to local deterministic mode or without external keys, AST analysis and SentenceTransformers vector grounding run natively without external billing.
          </p>
        </div>
      </div>

      {/* Vector Database & Storage */}
      <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs">
        <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider mb-4 flex items-center gap-2">
          <Database className="w-4 h-4 text-indigo-600" />
          Database & Vector Storage
        </h3>
        {settingsQuery.isLoading ? (
          <SkeletonBlock className="h-24 w-full" />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            <div>
              <span className="text-slate-500 text-[11px]">Relational Persistence</span>
              <div className="font-semibold text-slate-800 font-mono mt-0.5">
                {statusData?.storage?.database || 'Restricted / Unavailable'}
              </div>
            </div>
            <div>
              <span className="text-slate-500 text-[11px]">Semantic Vector Store</span>
              <div className="font-semibold text-slate-800 font-mono mt-0.5">
                {statusData?.storage?.vector_store || 'Restricted / Unavailable'}
              </div>
            </div>
            <div>
              <span className="text-slate-500 text-[11px]">Vector Endpoint / Path</span>
              <div className="font-mono text-slate-600 text-[11px] mt-0.5">
                {statusData?.storage?.vector_dir || 'Restricted'}
              </div>
            </div>
            <div>
              <span className="text-slate-500 text-[11px]">Document Upload Directory</span>
              <div className="font-mono text-slate-600 text-[11px] mt-0.5">
                {statusData?.storage?.upload_dir || 'Restricted'}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Security & Sign Out */}
      <div className="bg-white p-6 rounded-xl border border-slate-200 shadow-xs flex items-center justify-between">
        <div>
          <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">End Active Session</h4>
          <p className="text-xs text-slate-600 mt-0.5">Sign out and clear local workspace caches on this browser.</p>
        </div>
        <button
          type="button"
          onClick={logout}
          className="px-4 py-2 bg-rose-50 hover:bg-rose-100 text-rose-800 border border-rose-200 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition-colors"
        >
          <LogOut className="w-3.5 h-3.5" />
          Sign Out
        </button>
      </div>
    </div>
  );
};
