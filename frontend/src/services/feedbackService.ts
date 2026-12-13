import apiClient from './apiClient';

export interface FeedbackSubmission {
    rating: number;
    category: string;
    message: string;
    metadata: {
        browser: string;
        os: string;
        device_type: string;
        viewport: string;
        language: string;
    };
}

export interface Feedback {
    id: string;
    category: string;
    rating: number;
    message: string;
    created_at: string;
    user_context?: {
        fitness_level?: string;
        primary_goal?: string;
        age?: number;
        hyrox_experience?: string;
    };
    metadata?: {
        browser?: string;
        os?: string;
        device_type?: string;
        viewport?: string;
    };
}

export const submitFeedback = async (
    rating: number,
    category: string,
    message: string
): Promise<void> => {
    // Collect technical metadata automatically
    const userAgent = window.navigator.userAgent;
    let browser = "Unknown";
    if (userAgent.indexOf("Chrome") > -1) browser = "Chrome";
    else if (userAgent.indexOf("Safari") > -1) browser = "Safari";
    else if (userAgent.indexOf("Firefox") > -1) browser = "Firefox";
    else if (userAgent.indexOf("Edge") > -1) browser = "Edge";

    let os = "Unknown";
    if (userAgent.indexOf("Win") !== -1) os = "Windows";
    else if (userAgent.indexOf("Mac") !== -1) os = "MacOS";
    else if (userAgent.indexOf("Linux") !== -1) os = "Linux";
    else if (userAgent.indexOf("Android") !== -1) os = "Android";
    else if (userAgent.indexOf("like Mac") !== -1) os = "iOS";

    const width = window.innerWidth;
    const device_type = width < 768 ? "mobile" : width < 1024 ? "tablet" : "desktop";

    const submission: FeedbackSubmission = {
        rating,
        category,
        message,
        metadata: {
            browser,
            os,
            device_type,
            viewport: `${window.innerWidth}x${window.innerHeight}`,
            language: window.navigator.language
        }
    };

    await apiClient.post('/api/feedback/', submission);
};

export const getAllFeedback = async (): Promise<Feedback[]> => {
    const response = await apiClient.get('/api/feedback/admin');
    return response.data;
};

export const deleteFeedback = async (feedbackId: string): Promise<void> => {
    await apiClient.delete(`/api/feedback/${feedbackId}`);
};
