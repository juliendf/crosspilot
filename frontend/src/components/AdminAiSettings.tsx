import React, { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import {
    Bot,
    CheckCircle2,
    Database,
    Loader2,
    Plug,
    RefreshCw,
    Server,
    XCircle,
} from 'lucide-react';
import Button from './Button';
import {
    AiCapabilityMode,
    AiProvider,
    AiSettings,
    AiSettingsTestResult,
    AiSettingsUpdatePayload,
} from '../types';
import { getAiSettings, listAiModels, testAiSettings, updateAiSettings } from '../services/adminService';

/** Quick-fill presets for common OpenAI-compatible endpoints. */
const BASE_URL_PRESETS: { label: string; url: string }[] = [
    { label: 'OpenAI', url: 'https://api.openai.com/v1' },
    { label: 'OpenRouter', url: 'https://openrouter.ai/api/v1' },
    { label: 'Ollama (Local)', url: 'http://host.docker.internal:11434/v1' },
];

const CAPABILITY_OPTIONS: { value: AiCapabilityMode; label: string }[] = [
    { value: 'auto', label: 'Auto (detect)' },
    { value: 'true', label: 'Yes' },
    { value: 'false', label: 'No' },
];

/** Extracts the backend `detail` message from an Axios error, if any. */
const extractDetail = (error: unknown): string | undefined => {
    if (!axios.isAxiosError(error)) return undefined;
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (detail && typeof detail === 'object' && 'message' in detail) {
        return String((detail as { message?: unknown }).message);
    }
    return error.message;
};

interface AdminAiSettingsProps {
    /** Renders a borderless variant for embedding (e.g. the setup wizard). */
    embedded?: boolean;
    /** Called after a successful save (used by the setup wizard to advance). */
    onAfterSave?: () => void;
    /** Optional "Skip for now" action (used by the setup wizard). */
    onSkip?: () => void;
}

/**
 * Admin form for the multi-provider AI configuration: Gemini (default) or any
 * OpenAI-compatible endpoint, with connection testing and persistence via
 * /api/admin/ai-settings.
 */
const AdminAiSettings: React.FC<AdminAiSettingsProps> = ({ embedded = false, onAfterSave, onSkip }) => {
    const [settings, setSettings] = useState<AiSettings | null>(null);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [testing, setTesting] = useState(false);
    const [testResult, setTestResult] = useState<AiSettingsTestResult | null>(null);
    const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

    // Form state
    const [provider, setProvider] = useState<AiProvider>('gemini');
    const [baseUrl, setBaseUrl] = useState('');
    const [model, setModel] = useState('');
    const [apiKey, setApiKey] = useState('');
    const [clearApiKey, setClearApiKey] = useState(false);
    const [timeoutSeconds, setTimeoutSeconds] = useState(20);
    const [supportsJsonMode, setSupportsJsonMode] = useState<AiCapabilityMode>('auto');
    const [supportsTools, setSupportsTools] = useState<AiCapabilityMode>('auto');
    const [availableModels, setAvailableModels] = useState<string[]>([]);
    const [loadingModels, setLoadingModels] = useState(false);
    const [modelsError, setModelsError] = useState<string | null>(null);
    const [manualModel, setManualModel] = useState(false);

    const applySettings = useCallback((s: AiSettings) => {
        setSettings(s);
        setProvider(s.provider);
        setBaseUrl(s.baseUrl);
        // On a fresh install (env defaults with no DB config yet), keep Model
        // empty initially so it is only populated by Fetch models or user input.
        const isFreshDefault = s.source === 'env' && (embedded || !s.hasApiKey);
        setModel(isFreshDefault ? '' : s.model);
        setTimeoutSeconds(s.timeoutSeconds);
        setSupportsJsonMode(s.supportsJsonMode);
        setSupportsTools(s.supportsTools);
        setApiKey('');
        setClearApiKey(false);
    }, [embedded]);

    const fetchModels = useCallback(async (payload: AiSettingsUpdatePayload, silent: boolean) => {
        setLoadingModels(true);
        if (!silent) setModelsError(null);
        try {
            const res = await listAiModels(payload);
            if (res.ok && res.models.length > 0) {
                setAvailableModels(res.models);
                setManualModel(false);
                setModelsError(null);
                setModel((prev) => (prev.trim() ? prev : res.models[0]));
            } else if (!silent) {
                setAvailableModels([]);
                setModelsError(res.error ?? 'No models returned by provider.');
            }
        } catch (error) {
            if (!silent) {
                setAvailableModels([]);
                setModelsError(extractDetail(error) ?? 'Failed to fetch models.');
            }
        } finally {
            setLoadingModels(false);
        }
    }, []);

    useEffect(() => {
        let cancelled = false;
        const load = async () => {
            try {
                const data = await getAiSettings();
                if (!cancelled) {
                    applySettings(data);
                    const canAutoFetch =
                        data.editable &&
                        ((data.provider === 'openai_compatible' && Boolean(data.baseUrl.trim())) ||
                            (data.provider === 'gemini' && data.hasApiKey));
                    if (canAutoFetch) {
                        void fetchModels(
                            {
                                provider: data.provider,
                                baseUrl: data.baseUrl,
                                model: data.model,
                                timeoutSeconds: data.timeoutSeconds,
                                supportsJsonMode: data.supportsJsonMode,
                                supportsTools: data.supportsTools,
                            },
                            true
                        );
                    }
                }
            } catch (error) {
                console.error('Failed to load AI settings', error);
                if (!cancelled) {
                    setFeedback({ type: 'error', message: extractDetail(error) ?? 'Failed to load AI settings.' });
                }
            } finally {
                if (!cancelled) setLoading(false);
            }
        };
        void load();
        return () => { cancelled = true; };
    }, [applySettings, fetchModels]);

    const handleProviderChange = (next: AiProvider) => {
        setProvider(next);
        setAvailableModels([]);
        setModelsError(null);
        setManualModel(false);
        setTestResult(null);
        setClearApiKey(false);
        setApiKey('');
        setModel(settings && next === settings.provider && settings.source === 'database' ? settings.model : '');
    };

    const handleBaseUrlChange = (next: string) => {
        setBaseUrl(next);
        setAvailableModels([]);
        setModelsError(null);
    };

    // Stay disabled until a successful load confirms the UI may edit settings.
    const editable = settings?.editable === true;

    /** Clears the pending key input whenever "Clear stored key" is toggled on. */
    const handleClearApiKeyChange = (value: boolean) => {
        setClearApiKey(value);
        if (value) setApiKey('');
    };

    const buildPayload = (): AiSettingsUpdatePayload => {
        const payload: AiSettingsUpdatePayload = {
            provider,
            baseUrl: baseUrl.trim(),
            model: model.trim(),
            timeoutSeconds,
            supportsJsonMode,
            supportsTools,
        };
        if (clearApiKey) payload.clearApiKey = true;
        else if (apiKey.trim()) payload.apiKey = apiKey.trim();
        return payload;
    };

    const handleTest = async () => {
        setTesting(true);
        setTestResult(null);
        setFeedback(null);
        try {
            const result = await testAiSettings(buildPayload());
            setTestResult(result);
        } catch (error) {
            console.error('AI connection test failed', error);
            setTestResult({ ok: false, latencyMs: 0, model: model.trim(), error: extractDetail(error) ?? 'Connection test failed.' });
        } finally {
            setTesting(false);
        }
    };

    const handleSave = async () => {
        setSaving(true);
        setFeedback(null);
        try {
            const updated = await updateAiSettings(buildPayload());
            applySettings(updated);
            setFeedback({ type: 'success', message: 'AI settings saved.' });
            onAfterSave?.();
        } catch (error) {
            console.error('Failed to save AI settings', error);
            setFeedback({ type: 'error', message: extractDetail(error) ?? 'Failed to save AI settings.' });
        } finally {
            setSaving(false);
        }
    };

    return (
        <AiSettingsForm
            embedded={embedded}
            settings={settings}
            loading={loading}
            editable={editable}
            saving={saving}
            testing={testing}
            testResult={testResult}
            feedback={feedback}
            provider={provider}
            baseUrl={baseUrl}
            model={model}
            apiKey={apiKey}
            clearApiKey={clearApiKey}
            timeoutSeconds={timeoutSeconds}
            supportsJsonMode={supportsJsonMode}
            supportsTools={supportsTools}
            availableModels={availableModels}
            loadingModels={loadingModels}
            modelsError={modelsError}
            manualModel={manualModel}
            onProviderChange={handleProviderChange}
            onBaseUrlChange={handleBaseUrlChange}
            onModelChange={setModel}
            onFetchModels={() => { void fetchModels(buildPayload(), false); }}
            onToggleManualModel={() => setManualModel((prev) => !prev)}
            onApiKeyChange={setApiKey}
            onClearApiKeyChange={handleClearApiKeyChange}
            onTimeoutChange={setTimeoutSeconds}
            onJsonModeChange={setSupportsJsonMode}
            onToolsChange={setSupportsTools}
            onTest={handleTest}
            onSave={handleSave}
            onSkip={onSkip}
        />
    );
};

// Shared form props; `embedded` switches between card and borderless layouts.
interface FormProps {
    embedded?: boolean;
    settings: AiSettings | null;
    loading: boolean;
    editable: boolean;
    saving: boolean;
    testing: boolean;
    testResult: AiSettingsTestResult | null;
    feedback: { type: 'success' | 'error'; message: string } | null;
    provider: AiProvider;
    baseUrl: string;
    model: string;
    apiKey: string;
    clearApiKey: boolean;
    timeoutSeconds: number;
    supportsJsonMode: AiCapabilityMode;
    supportsTools: AiCapabilityMode;
    availableModels: string[];
    loadingModels: boolean;
    modelsError: string | null;
    manualModel: boolean;
    onProviderChange: (v: AiProvider) => void;
    onBaseUrlChange: (v: string) => void;
    onModelChange: (v: string) => void;
    onFetchModels: () => void;
    onToggleManualModel: () => void;
    onApiKeyChange: (v: string) => void;
    onClearApiKeyChange: (v: boolean) => void;
    onTimeoutChange: (v: number) => void;
    onJsonModeChange: (v: AiCapabilityMode) => void;
    onToolsChange: (v: AiCapabilityMode) => void;
    onTest: () => void;
    onSave: () => void;
    onSkip?: () => void;
}

const inputClass = 'w-full p-3 rounded bg-zinc-950 border border-zinc-800 focus:border-cp-yellow focus:outline-none text-white disabled:opacity-50 disabled:cursor-not-allowed';

const AiSettingsForm: React.FC<FormProps> = (props) => {
    const {
        embedded = false,
        settings,
        loading,
        editable,
        saving,
        testing,
        testResult,
        feedback,
        provider,
        baseUrl,
        model,
        apiKey,
        clearApiKey,
        timeoutSeconds,
        supportsJsonMode,
        supportsTools,
        availableModels,
        loadingModels,
        modelsError,
        manualModel,
        onProviderChange,
        onBaseUrlChange,
        onModelChange,
        onFetchModels,
        onToggleManualModel,
        onApiKeyChange,
        onClearApiKeyChange,
        onTimeoutChange,
        onJsonModeChange,
        onToolsChange,
        onTest,
        onSave,
        onSkip,
    } = props;

    // Keep the timeout field as a raw string while typing so backspacing does
    // not snap the value back mid-edit; commit (clamped) on blur / Enter.
    const [timeoutInput, setTimeoutInput] = useState<string>(String(timeoutSeconds));

    useEffect(() => {
        setTimeoutInput(String(timeoutSeconds));
    }, [timeoutSeconds]);

    const commitTimeout = () => {
        const parsed = Number(timeoutInput);
        const clamped = Math.min(300, Math.max(5, Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : 20));
        setTimeoutInput(String(clamped));
        onTimeoutChange(clamped);
    };

    if (loading) {
        return (
            <div className="p-8 text-center text-zinc-500">
                <Loader2 size={24} className="animate-spin mx-auto mb-2 text-cp-yellow" />
                Loading AI settings...
            </div>
        );
    }

    const hasStoredKeyForProvider = Boolean(settings?.hasApiKey && settings.provider === provider);

    const form = (
        <div className="space-y-5">
            {/* Read-only notice: values come from .env and ALLOW_UI_AI_CONFIG is off. */}
            {settings && !settings.editable && (
                <div className="bg-yellow-500/10 border border-yellow-500/20 rounded-lg p-4 text-sm text-yellow-200 flex items-start gap-2">
                    <Server size={16} className="mt-0.5 shrink-0" />
                    <span>
                        AI settings are managed by environment variables and cannot be edited from the UI
                        (<code className="font-mono">ALLOW_UI_AI_CONFIG=false</code>). Values below are read-only.
                    </span>
                </div>
            )}

            {/* Provider */}
            <div>
                <label className="block text-sm font-medium mb-1 text-zinc-300">Provider</label>
                <select
                    value={provider}
                    onChange={(e) => onProviderChange(e.target.value as AiProvider)}
                    disabled={!editable}
                    className={inputClass}
                >
                    <option value="gemini">Google Gemini</option>
                    <option value="openai_compatible">OpenAI-Compatible</option>
                </select>
            </div>

            {/* OpenAI-compatible presets */}
            {provider === 'openai_compatible' && (
                <div className="flex flex-wrap gap-2">
                    {BASE_URL_PRESETS.map((preset) => (
                        <button
                            key={preset.label}
                            type="button"
                            disabled={!editable}
                            onClick={() => onBaseUrlChange(preset.url)}
                            className="px-3 py-1 rounded-full text-xs font-bold border transition-colors disabled:opacity-50 bg-zinc-900 text-zinc-400 border-zinc-800 hover:border-cp-yellow hover:text-cp-yellow"
                        >
                            {preset.label}
                        </button>
                    ))}
                </div>
            )}

            {/* Base URL */}
            {provider === 'openai_compatible' && (
                <div>
                    <label className="block text-sm font-medium mb-1 text-zinc-300">Base URL</label>
                    <input
                        type="text"
                        value={baseUrl}
                        onChange={(e) => onBaseUrlChange(e.target.value)}
                        disabled={!editable}
                        placeholder="http://localhost:11434/v1 or https://api.openai.com/v1"
                        className={inputClass}
                    />
                </div>
            )}

            {/* Model */}
            <div>
                <div className="flex items-center justify-between mb-1">
                    <label className="text-sm font-medium text-zinc-300">Model</label>
                    <div className="flex items-center gap-3">
                        {availableModels.length > 0 && (
                            <button
                                type="button"
                                disabled={!editable}
                                onClick={onToggleManualModel}
                                className="text-xs text-zinc-400 hover:text-cp-yellow transition-colors disabled:opacity-50"
                            >
                                {manualModel ? 'Choose from list' : 'Type manually'}
                            </button>
                        )}
                        <button
                            type="button"
                            disabled={!editable || loadingModels}
                            onClick={onFetchModels}
                            className="inline-flex items-center gap-1.5 text-xs font-medium text-cp-yellow hover:underline disabled:opacity-50"
                        >
                            {loadingModels ? <Loader2 size={12} className="animate-spin" /> : <RefreshCw size={12} />}
                            {loadingModels ? 'Fetching...' : 'Fetch models'}
                        </button>
                    </div>
                </div>
                {availableModels.length > 0 && !manualModel ? (
                    <select
                        value={model}
                        onChange={(e) => onModelChange(e.target.value)}
                        disabled={!editable}
                        className={inputClass}
                    >
                        {model && !availableModels.includes(model) && (
                            <option value={model}>{model}</option>
                        )}
                        {availableModels.map((m) => (
                            <option key={m} value={m}>{m}</option>
                        ))}
                    </select>
                ) : (
                    <input
                        type="text"
                        value={model}
                        onChange={(e) => onModelChange(e.target.value)}
                        disabled={!editable}
                        className={inputClass}
                    />
                )}
                {modelsError && (
                    <p className="mt-1 text-xs text-red-400">{modelsError}</p>
                )}
            </div>

            {/* API key — always rendered so a fresh install can enter it for any provider. */}
            <div>
                <label className="block text-sm font-medium mb-1 text-zinc-300">API Key</label>
                {hasStoredKeyForProvider && settings?.apiKeyPreview && (
                    <div className="mb-2 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-zinc-800 border border-zinc-700 text-xs font-mono text-zinc-300">
                        {settings.apiKeyPreview}
                    </div>
                )}
                <input
                    type="password"
                    value={apiKey}
                    onChange={(e) => onApiKeyChange(e.target.value)}
                    disabled={!editable || clearApiKey}
                    placeholder={hasStoredKeyForProvider ? 'Leave blank to keep existing key' : 'Paste API key'}
                    autoComplete="new-password"
                    className={inputClass}
                />
                {provider === 'openai_compatible' && (
                    <p className="mt-1 text-xs text-zinc-500">Optional for local servers such as Ollama.</p>
                )}
                {hasStoredKeyForProvider && (
                    <label className="mt-2 flex items-center gap-2 text-xs text-zinc-400 cursor-pointer w-fit">
                        <input
                            type="checkbox"
                            checked={clearApiKey}
                            onChange={(e) => onClearApiKeyChange(e.target.checked)}
                            disabled={!editable}
                            className="accent-cp-yellow"
                        />
                        Clear stored key
                    </label>
                )}
            </div>

            {/* Timeout */}
            <div>
                <label className="block text-sm font-medium mb-1 text-zinc-300">Timeout (seconds)</label>
                <input
                    type="number"
                    min={5}
                    max={300}
                    value={timeoutInput}
                    onChange={(e) => setTimeoutInput(e.target.value)}
                    onBlur={commitTimeout}
                    onKeyDown={(e) => { if (e.key === 'Enter') commitTimeout(); }}
                    disabled={!editable}
                    className={inputClass}
                />
                <p className="mt-1 text-xs text-zinc-500">5–300 seconds. Allow more time for slow local models.</p>
            </div>

            {/* Capabilities */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                    <label className="block text-sm font-medium mb-1 text-zinc-300">JSON Mode</label>
                    <select
                        value={supportsJsonMode}
                        onChange={(e) => onJsonModeChange(e.target.value as AiCapabilityMode)}
                        disabled={!editable}
                        className={inputClass}
                    >
                        {CAPABILITY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                </div>
                <div>
                    <label className="block text-sm font-medium mb-1 text-zinc-300">Tool Calling</label>
                    <select
                        value={supportsTools}
                        onChange={(e) => onToolsChange(e.target.value as AiCapabilityMode)}
                        disabled={!editable}
                        className={inputClass}
                    >
                        {CAPABILITY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                </div>
            </div>

            {/* Test result */}
            {testResult && (
                testResult.ok ? (
                    <div className="bg-green-500/10 border border-green-500/20 rounded-lg p-3 text-sm text-green-300 flex items-center gap-2">
                        <CheckCircle2 size={16} />
                        Connected in {testResult.latencyMs} ms (model: {testResult.model})
                    </div>
                ) : (
                    <div className="bg-red-500/10 border border-red-500/20 rounded-lg p-3 text-sm text-red-300 flex items-start gap-2">
                        <XCircle size={16} className="mt-0.5 shrink-0" />
                        <span>{testResult.error ?? 'Connection test failed.'}</span>
                    </div>
                )
            )}

            {/* Feedback */}
            {feedback && (
                <div className={`rounded-lg p-3 text-sm ${
                    feedback.type === 'success'
                        ? 'bg-green-500/10 border border-green-500/20 text-green-300'
                        : 'bg-red-500/10 border border-red-500/20 text-red-300'
                }`}>
                    {feedback.message}
                </div>
            )}

            {/* Actions */}
            <div className="flex flex-wrap items-center gap-3 pt-1">
                <Button
                    variant="secondary"
                    onClick={onTest}
                    disabled={!editable || saving || testing}
                    className="gap-2"
                >
                    {testing ? <Loader2 size={16} className="animate-spin" /> : <Plug size={16} />}
                    {testing ? 'Testing...' : 'Test Connection'}
                </Button>
                <Button
                    onClick={onSave}
                    disabled={!editable || saving || testing}
                    className="gap-2"
                >
                    {saving ? <Loader2 size={16} className="animate-spin" /> : null}
                    {saving ? 'Saving...' : 'Save Settings'}
                </Button>
                {onSkip && (
                    <Button variant="ghost" onClick={onSkip} disabled={saving || testing}>
                        Skip for now
                    </Button>
                )}
            </div>
        </div>
    );

    if (!embedded) {
        return (
            <div className="bg-zinc-900 border border-zinc-800 rounded-xl overflow-hidden">
                <div className="p-6 border-b border-zinc-800 flex items-center justify-between">
                    <h2 className="text-xl font-bold flex items-center gap-2">
                        <Bot size={20} className="text-cp-yellow" />
                        AI Provider
                    </h2>
                    {settings && (
                        <span className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider border ${
                            settings.source === 'database'
                                ? 'bg-cp-yellow/10 text-cp-yellow border-cp-yellow/30'
                                : 'bg-zinc-800 text-zinc-400 border-zinc-700'
                        }`}>
                            {settings.source === 'database' ? <Database size={12} /> : <Server size={12} />}
                            {settings.source === 'database' ? 'Database' : 'Environment'}
                        </span>
                    )}
                </div>
                <div className="p-6">
                    {form}
                </div>
            </div>
        );
    }

    return form;
};

export default AdminAiSettings;
