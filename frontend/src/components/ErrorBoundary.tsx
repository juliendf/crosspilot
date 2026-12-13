import React from 'react';

interface ErrorBoundaryState {
    hasError: boolean;
}

interface ErrorBoundaryProps {
    children: React.ReactNode;
}

const ErrorFallback = () => (
    <div className="min-h-screen bg-black text-white flex flex-col items-center justify-center p-6 text-center">
        <h2 className="text-2xl font-bold text-white mb-4">Something went wrong</h2>
        <p className="text-zinc-400 mb-6 max-w-md">An unexpected error occurred. Please reload the page to continue.</p>
        <button
            onClick={() => window.location.reload()}
            className="bg-cp-yellow text-black font-bold px-6 py-3 rounded-xl hover:bg-yellow-400 transition-colors"
        >
            Reload Page
        </button>
    </div>
);

class ErrorBoundary extends React.Component<ErrorBoundaryProps, ErrorBoundaryState> {
    state: ErrorBoundaryState = { hasError: false };

    static getDerivedStateFromError(): ErrorBoundaryState {
        return { hasError: true };
    }

    componentDidCatch(error: Error, info: React.ErrorInfo) {
        console.error('ErrorBoundary caught:', error, info);
    }

    render() {
        if (this.state.hasError) {
            return <ErrorFallback />;
        }
        return this.props.children;
    }
}

export default ErrorBoundary;
