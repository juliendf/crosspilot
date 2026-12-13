import { lazy, Suspense, useEffect, useState } from 'react';
import { BrowserRouter as Router, Navigate, Route, Routes, useNavigate, useSearchParams } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ConfigProvider, useConfig } from './context/ConfigContext';
import ProtectedRoute from './components/ProtectedRoute';
import PublicOnlyRoute from './components/PublicOnlyRoute';
import ErrorBoundary from './components/ErrorBoundary';

const LandingPage = lazy(() => import('./components/LandingPage'));
const Login = lazy(() => import('./components/Login'));
const Signup = lazy(() => import('./components/Signup'));
const Home = lazy(() => import('./components/Home'));
const Skills = lazy(() => import('./components/Skills'));
const Benchmarks = lazy(() => import('./components/Benchmarks'));
const CustomWorkout = lazy(() => import('./components/CustomWorkout'));
const TrainingPlanPage = lazy(() => import('./components/TrainingPlanPage'));
const History = lazy(() => import('./components/History'));
const Profile = lazy(() => import('./components/Profile'));
const AdminDashboard = lazy(() => import('./components/AdminDashboard'));
const SharedWorkout = lazy(() => import('./components/SharedWorkout'));
const PrivacyPolicy = lazy(() => import('./components/PrivacyPolicy'));
const TermsOfService = lazy(() => import('./components/TermsOfService'));
const NotFound = lazy(() => import('./components/NotFound'));
const SetupWizard = lazy(() => import('./components/SetupWizard'));

const PageLoader = () => (
    <div className="min-h-screen bg-black flex items-center justify-center">
        <div className="w-8 h-8 border-2 border-cp-yellow border-t-transparent rounded-full animate-spin" />
    </div>
);

/**
 * Route `/` — dual-mode root.
 * - Self-hosted (`showLandingPage=false`): straight to `/app`, handling the
 *   legacy `?logout=true` sign-out flow (logout + redirect to `/login`, or
 *   `/app` in single-user mode).
 * - SaaS (`showLandingPage=true`): renders the marketing LandingPage, which
 *   owns its own `?logout=true` handling.
 */
function RootRoute() {
    const { config, configLoading } = useConfig();
    const { logout } = useAuth();
    const [searchParams, setSearchParams] = useSearchParams();
    const navigate = useNavigate();
    const [loggingOut, setLoggingOut] = useState(false);

    const isLogout = searchParams.get('logout') === 'true';
    const showLandingPage = config?.showLandingPage === true;
    const authMode = config?.authMode;

    useEffect(() => {
        if (configLoading || loggingOut) return;
        if (isLogout && !showLandingPage) {
            setLoggingOut(true);
            setSearchParams({}, { replace: true });
            const target = authMode === 'none' ? '/app' : '/login';
            void logout()
                .catch((error) => console.error('Logout error:', error))
                .finally(() => navigate(target, { replace: true }));
        }
    }, [configLoading, loggingOut, isLogout, showLandingPage, authMode, logout, navigate, setSearchParams]);

    // Hold the loader while a logout redirect is pending so the effect above
    // always runs before we bounce to /app.
    if (configLoading || loggingOut || (isLogout && !showLandingPage)) {
        return <PageLoader />;
    }

    // First-run setup: no user exists yet (authMode=local) — go to the wizard.
    if (config?.needsSetup && authMode === 'local') {
        return <Navigate to="/setup" replace />;
    }

    if (showLandingPage) {
        return <LandingPage />;
    }

    return <Navigate to="/app" replace />;
}

function App() {
    return (
        <ErrorBoundary>
        <Router>
            <ConfigProvider>
                <AuthProvider>
                <Suspense fallback={<PageLoader />}>
                <Routes>
                    <Route path="/" element={<RootRoute />} />
                    <Route
                        path="/login"
                        element={
                            <PublicOnlyRoute>
                                <Login />
                            </PublicOnlyRoute>
                        }
                    />
                    <Route
                        path="/signup"
                        element={
                            <PublicOnlyRoute>
                                <Signup />
                            </PublicOnlyRoute>
                        }
                    />
                    <Route path="/setup" element={<SetupWizard />} />
                    <Route
                        path="/app"
                        element={
                            <ProtectedRoute>
                                <Home />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/app/benchmarks"
                        element={
                            <ProtectedRoute>
                                <Benchmarks />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/app/skills"
                        element={
                            <ProtectedRoute>
                                <Skills />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/app/custom"
                        element={
                            <ProtectedRoute>
                                <CustomWorkout />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/app/plan"
                        element={
                            <ProtectedRoute>
                                <TrainingPlanPage />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/app/history"
                        element={
                            <ProtectedRoute>
                                <History />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/app/profile"
                        element={
                            <ProtectedRoute>
                                <Profile />
                            </ProtectedRoute>
                        }
                    />
                    <Route
                        path="/admin"
                        element={
                            <ProtectedRoute adminOnly={true}>
                                <AdminDashboard />
                            </ProtectedRoute>
                        }
                    />
                    <Route path="/shared/:shareId" element={<SharedWorkout />} />
                    <Route path="/privacy" element={<PrivacyPolicy />} />
                    <Route path="/terms" element={<TermsOfService />} />
                    <Route path="*" element={<NotFound />} />
                </Routes>
                </Suspense>
                </AuthProvider>
            </ConfigProvider>
        </Router>
        </ErrorBoundary>
    );
}

export default App;
