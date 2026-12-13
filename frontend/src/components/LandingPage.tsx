import { useEffect } from 'react';
import { Link, Navigate, useSearchParams, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Dumbbell, MessageSquare, Activity, Check, ArrowRight } from 'lucide-react';

function LandingPage() {
    const { currentUser, logout } = useAuth();
    const [searchParams] = useSearchParams();
    const navigate = useNavigate();

    useEffect(() => {
        const checkLogout = async () => {
            const isLogout = searchParams.get('logout') === 'true';
            if (isLogout) {
                try {
                    await logout();
                    // Clear the query param without refreshing to keep the user on the landing page
                    navigate('/', { replace: true });
                } catch (error) {
                    console.error('Logout error:', error);
                }
            }
        };
        checkLogout();
    }, [searchParams, navigate, logout]);

    // Only redirect to app if NOT logging out
    const isLoggingOut = searchParams.get('logout') === 'true';
    if (currentUser && !isLoggingOut) {
        return <Navigate to="/app" replace />;
    }


    return (
        <div className="min-h-screen bg-black text-white selection:bg-cp-yellow selection:text-black">
            {/* Navigation */}
            <nav className="fixed top-0 w-full z-50 bg-black/80 backdrop-blur-md border-b border-white/10">
                <div className="max-w-7xl mx-auto px-6 h-20 flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <span className="text-2xl font-black tracking-tighter italic">
                            CROSS<span className="text-cp-yellow">PILOT</span>
                        </span>
                    </div>
                    <div className="flex items-center gap-4">
                        <Link
                            to="/login"
                            className="text-sm font-medium text-zinc-400 hover:text-white transition-colors"
                        >
                            Log in
                        </Link>
                        <Link
                            to="/signup"
                            className="bg-cp-yellow text-black px-5 py-2.5 rounded-full text-sm font-bold hover:bg-yellow-400 transition-colors"
                        >
                            Get Started
                        </Link>
                    </div>
                </div>
            </nav>

            {/* Hero Section */}
            <section className="relative pt-32 pb-20 lg:pt-48 lg:pb-32 overflow-hidden">
                <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,_var(--tw-gradient-stops))] from-cp-yellow/20 via-black to-black opacity-50" />

                <div className="max-w-7xl mx-auto px-6 relative z-10">
                    <div className="max-w-3xl">
                        <h1 className="text-4xl md:text-5xl lg:text-7xl font-black tracking-tight mb-8 leading-tight">
                            Your Personal <br />
                            <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-200">
                                AI Performance Coach
                            </span>
                        </h1>
                        <p className="text-xl text-zinc-400 mb-10 leading-relaxed max-w-2xl">
                            Generate personalized hybrid and high-intensity functional training sessions — tailored to your fitness level, goals, and available equipment. Get real-time coaching advice to push further, every session.
                        </p>
                        <div className="flex flex-col sm:flex-row gap-4">
                            <Link
                                to="/signup"
                                className="inline-flex items-center justify-center gap-2 bg-cp-yellow text-black px-8 py-4 rounded-full text-lg font-bold hover:bg-yellow-400 transition-all transform hover:scale-105"
                            >
                                Start Training Now
                                <ArrowRight size={20} />
                            </Link>
                            <Link
                                to="/login"
                                className="inline-flex items-center justify-center gap-2 bg-zinc-900 text-white border border-zinc-800 px-8 py-4 rounded-full text-lg font-bold hover:bg-zinc-800 transition-all"
                            >
                                Log In
                            </Link>
                        </div>
                    </div>
                </div>
            </section>

            {/* Features Grid */}
            <section className="py-24 bg-zinc-950">
                <div className="max-w-7xl mx-auto px-6">
                    <div className="grid md:grid-cols-3 gap-8">
                        <div className="bg-zinc-900/50 border border-white/5 p-8 rounded-2xl hover:border-cp-yellow/50 transition-colors group">
                            <div className="w-12 h-12 bg-cp-yellow/10 rounded-xl flex items-center justify-center mb-6 group-hover:bg-cp-yellow/20 transition-colors">
                                <Dumbbell className="text-cp-yellow" size={24} />
                            </div>
                            <h3 className="text-xl font-bold mb-4">Smart Workouts</h3>
                            <p className="text-zinc-400 leading-relaxed">
                                AI-generated workouts adapted to your fitness level, available time, and equipment. Never do the same session twice.
                            </p>
                        </div>
                        <div className="bg-zinc-900/50 border border-white/5 p-8 rounded-2xl hover:border-cp-yellow/50 transition-colors group">
                            <div className="w-12 h-12 bg-cp-yellow/10 rounded-xl flex items-center justify-center mb-6 group-hover:bg-cp-yellow/20 transition-colors">
                                <MessageSquare className="text-cp-yellow" size={24} />
                            </div>
                            <h3 className="text-xl font-bold mb-4">AI Coach Chat</h3>
                            <p className="text-zinc-400 leading-relaxed">
                                Have questions about form, pacing, or strategy? Chat with your AI coach anytime for instant, expert advice.
                            </p>
                        </div>

                        {/* Generate Button */}
                        <div className="bg-zinc-900/50 border border-white/5 p-8 rounded-2xl hover:border-cp-yellow/50 transition-colors group">
                            <div className="w-12 h-12 bg-cp-yellow/10 rounded-xl flex items-center justify-center mb-6 group-hover:bg-cp-yellow/20 transition-colors">
                                <Activity className="text-cp-yellow" size={24} />
                            </div>
                            <h3 className="text-xl font-bold mb-4">Workout Library</h3>
                            <p className="text-zinc-400 leading-relaxed">
                                Save every session to your personal library. Revisit past workouts, spot patterns, and build on what works.
                            </p>
                        </div>
                    </div>
                </div>
            </section>


            {/* Pricing Section */}
            <section className="py-24 relative overflow-hidden">
                <div className="max-w-7xl mx-auto px-6">
                    <div className="text-center max-w-2xl mx-auto mb-16">
                        <h2 className="text-3xl md:text-4xl font-black mb-6">Simple, Transparent Pricing</h2>
                        <p className="text-zinc-400">Choose the plan that fits your training volume.</p>
                    </div>

                    <div className="grid md:grid-cols-3 gap-8 max-w-5xl mx-auto">
                        {/* Free Tier */}
                        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 flex flex-col">
                            <div className="mb-8">
                                <h3 className="text-xl font-bold text-zinc-400 mb-2">Free</h3>
                                <div className="flex items-baseline gap-1">
                                    <span className="text-4xl font-black text-white">$0</span>
                                    <span className="text-zinc-500">/month</span>
                                </div>
                            </div>
                            <ul className="space-y-4 mb-8 flex-1">
                                <li className="flex items-center gap-3 text-zinc-300">
                                    <Check size={18} className="text-cp-yellow" />
                                    <span>7 Generated Sessions / Week</span>
                                </li>
                                <li className="flex items-center gap-3 text-zinc-300">
                                    <Check size={18} className="text-cp-yellow" />
                                    <span>AI Coach Chat</span>
                                </li>
                                <li className="flex items-center gap-3 text-zinc-300">
                                    <Check size={18} className="text-cp-yellow" />
                                    <span>Workout History</span>
                                </li>
                            </ul>
                            <Link
                                to="/signup"
                                className="w-full block text-center bg-zinc-800 text-white py-3 rounded-xl font-bold hover:bg-zinc-700 transition-colors"
                            >
                                Get Started
                            </Link>
                        </div>

                        {/* Premium Tier */}
                        <div className="bg-zinc-900 border-2 border-cp-yellow rounded-2xl p-8 flex flex-col relative transform md:-translate-y-4">
                            <div className="absolute top-0 left-1/2 -translate-x-1/2 -translate-y-1/2 bg-cp-yellow text-black px-4 py-1 rounded-full text-xs font-bold uppercase tracking-wide">
                                Most Popular
                            </div>
                            <div className="mb-8">
                                <h3 className="text-xl font-bold text-cp-yellow mb-2">Premium</h3>
                                <div className="flex items-baseline gap-1">
                                    <span className="text-4xl font-black text-white">$9.99</span>
                                    <span className="text-zinc-500">/month</span>
                                </div>
                            </div>
                            <ul className="space-y-4 mb-8 flex-1">
                                <li className="flex items-center gap-3 text-white">
                                    <Check size={18} className="text-cp-yellow" />
                                    <span>30 Generated Sessions / Week</span>
                                </li>
                                <li className="flex items-center gap-3 text-white">
                                    <Check size={18} className="text-cp-yellow" />
                                    <span>AI Coach Chat</span>
                                </li>
                                <li className="flex items-center gap-3 text-white">
                                    <Check size={18} className="text-cp-yellow" />
                                    <span>Priority Support</span>
                                </li>
                            </ul>
                            <Link
                                to="/signup"
                                className="w-full block text-center bg-cp-yellow text-black py-3 rounded-xl font-bold hover:bg-yellow-400 transition-colors"
                            >
                                Get Started
                            </Link>
                        </div>

                        {/* Elite Tier */}
                        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-8 flex flex-col">
                            <div className="mb-8">
                                <h3 className="text-xl font-bold text-purple-400 mb-2">Elite</h3>
                                <div className="flex items-baseline gap-1">
                                    <span className="text-4xl font-black text-white">$19.99</span>
                                    <span className="text-zinc-500">/month</span>
                                </div>
                            </div>
                            <ul className="space-y-4 mb-8 flex-1">
                                <li className="flex items-center gap-3 text-zinc-300">
                                    <Check size={18} className="text-purple-400" />
                                    <span>Unlimited Sessions</span>
                                </li>
                                <li className="flex items-center gap-3 text-zinc-300">
                                    <Check size={18} className="text-purple-400" />
                                    <span>AI Coach Chat</span>
                                </li>
                                <li className="flex items-center gap-3 text-zinc-300">
                                    <Check size={18} className="text-purple-400" />
                                    <span>Early Access to Features</span>
                                </li>
                            </ul>
                            <Link
                                to="/signup"
                                className="w-full block text-center bg-zinc-800 text-white py-3 rounded-xl font-bold hover:bg-zinc-700 transition-colors"
                            >
                                Get Started
                            </Link>
                        </div>
                    </div>
                </div>
            </section>

            {/* Footer */}
            <footer className="py-12 border-t border-white/10 bg-black text-center text-zinc-500 text-sm">
                <div className="flex flex-col items-center gap-4">
                    <div className="flex items-center gap-6">
                        <Link to="/privacy" className="hover:text-white transition-colors">
                            Privacy Policy
                        </Link>
                        <span className="text-zinc-700">•</span>
                        <Link to="/terms" className="hover:text-white transition-colors">
                            Terms of Service
                        </Link>
                    </div>
                    <p>&copy; {new Date().getFullYear()} CrossPilot. All rights reserved.</p>
                </div>
            </footer>
        </div>
    );
}

export default LandingPage;
