import apiClient from './apiClient';
import {
    AiModelsListResult,
    AiSettings,
    AiSettingsTestResult,
    AiSettingsUpdatePayload,
} from '../types';

export interface PresetBreakdown {
    preset: string;
    totalGenerations: number;
    totalRegenerations: number;
    regenerationRate: number;
}

export interface IntensityBreakdown {
    band: string;
    totalGenerations: number;
    totalRegenerations: number;
    regenerationRate: number;
}

export interface RegenerationAnalytics {
    totalGenerations: number;
    totalRegenerations: number;
    overallRegenerationRate: number;
    last30DaysGenerations: number;
    last30DaysRegenerations: number;
    last30DaysRate: number;
    byPreset: PresetBreakdown[];
    byIntensityBand: IntensityBreakdown[];
    computedAt?: string;
}

export const getRegenerationAnalytics = async (): Promise<RegenerationAnalytics> => {
    const response = await apiClient.get<RegenerationAnalytics>('/api/admin/analytics/regeneration');
    return response.data;
};

/** Fetch the effective AI provider configuration (admin-only). */
export const getAiSettings = async (): Promise<AiSettings> => {
    const response = await apiClient.get<AiSettings>('/api/admin/ai-settings');
    return response.data;
};

/** Persist the AI provider configuration (admin-only; 403 when ALLOW_UI_AI_CONFIG is off). */
export const updateAiSettings = async (payload: AiSettingsUpdatePayload): Promise<AiSettings> => {
    const response = await apiClient.put<AiSettings>('/api/admin/ai-settings', payload);
    return response.data;
};

/** Probe the AI provider with a minimal health ping (admin-only). */
export const testAiSettings = async (payload: AiSettingsUpdatePayload): Promise<AiSettingsTestResult> => {
    const response = await apiClient.post<AiSettingsTestResult>('/api/admin/ai-settings/test', payload);
    return response.data;
};

/** Query the AI provider for available model identifiers (admin-only). */
export const listAiModels = async (payload: AiSettingsUpdatePayload): Promise<AiModelsListResult> => {
    const response = await apiClient.post<AiModelsListResult>('/api/admin/ai-settings/models', payload);
    return response.data;
};
