import apiClient from './apiClient';
import { UserProfile } from '../types';

export const getUserProfile = async (): Promise<UserProfile> => {
    const response = await apiClient.get('/api/users/profile');
    return response.data;
};

export const updateUserProfile = async (profile: Partial<UserProfile>): Promise<UserProfile> => {
    // Strip server-owned fields not accepted by UserProfileUpdate (extra="forbid")
    // eslint-disable-next-line @typescript-eslint/no-unused-vars -- destructured only to omit these fields from the payload
    const { id, email, tier, role, beta_approved, usage, engagement_metrics, ...updatePayload } = profile;
    const response = await apiClient.put('/api/users/profile', updatePayload);
    return response.data;
};

export const validateBetaCode = async (code: string): Promise<{ message: string }> => {
    const response = await apiClient.post('/api/users/validate-beta-code', { code });
    return response.data;
};

export const getUsers = async (): Promise<UserProfile[]> => {
    const response = await apiClient.get('/api/admin/users');
    return response.data;
};

export const updateUserAsAdmin = async (userId: string, profile: Partial<UserProfile>): Promise<UserProfile> => {
    const response = await apiClient.put(`/api/admin/users/${userId}`, profile);
    return response.data;
};