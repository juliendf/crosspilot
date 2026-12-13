import { Link, useLocation } from 'react-router-dom';
import { LogOut, History as HistoryIcon, User, Home, Dumbbell, Sparkles, Trophy, Shield, CalendarRange } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

interface NavbarProps {
    onLogout: () => void;
}

const Navbar = ({ onLogout }: NavbarProps) => {
    const location = useLocation();
    const currentPath = location.pathname;
    const { isAdmin, authConfig } = useAuth();
    const showSignOut = authConfig?.authMode !== 'none';

    const isActive = (path: string) => {
        if (path === '/app' && currentPath === '/app') return true;
        if (path === '/app/benchmarks' && currentPath === '/app/benchmarks') return true;
        if (path === '/app/skills' && currentPath === '/app/skills') return true;
        if (path === '/app/custom' && currentPath === '/app/custom') return true;
        if (path === '/app/plan' && currentPath === '/app/plan') return true;
        if (path === '/app/history' && currentPath === '/app/history') return true;
        if (path === '/app/profile' && currentPath === '/app/profile') return true;
        if (path === '/admin' && currentPath === '/admin') return true;
        return false;
    };

    // Admin Header Logic
    const isAdminRoute = currentPath.startsWith('/admin');

    if (isAdmin && isAdminRoute) {
        return (
            <header className="fixed top-0 left-0 right-0 bg-black/80 backdrop-blur-lg border-b border-zinc-800 z-50">
                <div className="max-w-7xl mx-auto px-4 h-16 flex items-center justify-between">
                    <Link to="/admin" className="flex items-center gap-2 cursor-pointer group">
                        <div className="w-8 h-8 bg-red-600 rounded flex items-center justify-center font-black text-white transform group-hover:rotate-3 transition-transform">
                            C
                        </div>
                        <span className="font-bold text-xl tracking-tight text-white uppercase italic">
                            CROSS<span className="text-red-600">PILOT</span> admin
                        </span>
                    </Link>

                    <div className="flex items-center gap-4">
                        <div className="flex items-center gap-2 text-sm font-medium text-zinc-400">
                            <Shield size={16} className="text-red-500" />
                            <span>User Management</span>
                        </div>
                        <div className="w-px h-4 bg-zinc-800"></div>
                        <Link
                            to="/app"
                            className="flex items-center gap-2 text-sm font-medium text-zinc-400 hover:text-white transition-colors"
                        >
                            <Home size={16} />
                            <span>Back to App</span>
                        </Link>
                        <div className="w-px h-4 bg-zinc-800"></div>
                        {showSignOut && (
                            <button
                                onClick={onLogout}
                                className="text-zinc-400 hover:text-red-400 transition-colors"
                                title="Sign Out"
                            >
                                <LogOut size={20} />
                            </button>
                        )}
                    </div>
                </div>
            </header>
        );
    }

    // Standard Navbar Logic (for /app)
    return (
        <>
            {/* Desktop Header */}
            <header className="fixed top-0 left-0 right-0 bg-black/80 backdrop-blur-lg border-b border-zinc-800 z-50">
                <div className="max-w-7xl mx-auto px-4 h-16 flex items-center justify-between">
                    {/* Logo */}
                    <Link to="/app" className="flex items-center gap-2 cursor-pointer group">
                        <div className="w-8 h-8 bg-cp-yellow rounded flex items-center justify-center font-black text-black transform group-hover:rotate-3 transition-transform">
                            C
                        </div>
                        <span className="font-bold text-xl tracking-tight text-white uppercase italic">
                            CROSS<span className="text-cp-yellow">PILOT</span>
                        </span>
                    </Link>

                    {/* Desktop Navigation */}
                    <nav className="hidden md:flex items-center gap-6">
                        <Link
                            to="/app"
                            className={`text-sm font-bold uppercase tracking-wider transition-colors ${isActive('/app') ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        >
                            Home
                        </Link>
                        <Link
                            to="/app/benchmarks"
                            className={`text-sm font-bold uppercase tracking-wider transition-colors ${isActive('/app/benchmarks') ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        >
                            Benchmarks
                        </Link>
                        <Link
                            to="/app/skills"
                            className={`text-sm font-bold uppercase tracking-wider transition-colors ${isActive('/app/skills') ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        >
                            Skills
                        </Link>
                        <Link
                            to="/app/custom"
                            className={`text-sm font-bold uppercase tracking-wider transition-colors ${isActive('/app/custom') ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        >
                            Custom
                        </Link>
                        <Link
                            to="/app/plan"
                            className={`text-sm font-bold uppercase tracking-wider transition-colors ${isActive('/app/plan') ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                        >
                            Plan
                        </Link>

                        {/* Admin Link */}
                        {isAdmin && (
                            <Link
                                to="/admin"
                                className={`text-sm font-bold uppercase tracking-wider transition-colors flex items-center gap-1 ${isActive('/admin') ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                            >
                                <Shield size={14} />
                                Admin
                            </Link>
                        )}
                    </nav>

                    {/* Desktop User Actions */}
                    <div className="hidden md:flex items-center gap-4">
                        <Link
                            to="/app/history"
                            className={`flex items-center gap-2 text-sm font-medium transition-colors ${currentPath === '/app/history' ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                            title="History"
                        >
                            <HistoryIcon size={20} />
                            <span>History</span>
                        </Link>
                        <Link
                            to="/app/profile"
                            className={`flex items-center gap-2 text-sm font-medium transition-colors ${currentPath === '/app/profile' ? 'text-cp-yellow' : 'text-zinc-400 hover:text-white'}`}
                            title="Profile"
                        >
                            <User size={20} />
                            <span>Profile</span>
                        </Link>
                        <div className="w-px h-4 bg-zinc-800"></div>
                        {showSignOut && (
                            <button
                                onClick={onLogout}
                                className="text-zinc-400 hover:text-red-400 transition-colors"
                                title="Sign Out"
                            >
                                <LogOut size={20} />
                            </button>
                        )}
                    </div>

                    {/* Mobile Header Actions */}
                    <div className="md:hidden flex items-center gap-3">
                        {showSignOut && (
                            <>
                                <div className="w-px h-4 bg-zinc-800"></div>
                                <button
                                    onClick={onLogout}
                                    className="text-zinc-400 hover:text-red-400 transition-colors"
                                    title="Sign Out"
                                >
                                    <LogOut size={20} />
                                </button>
                            </>
                        )}
                    </div>
                </div>
            </header>

            {/* Mobile Bottom Navigation */}
            <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-zinc-950 border-t border-zinc-900 z-50 pb-safe">
                <div className="flex justify-around items-center h-16 px-2">
                    <Link
                        to="/app"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <Home size={20} strokeWidth={isActive('/app') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">Home</span>
                    </Link>
                    <Link
                        to="/app/benchmarks"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app/benchmarks') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <Trophy size={20} strokeWidth={isActive('/app/benchmarks') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">Bench</span>
                    </Link>
                    <Link
                        to="/app/skills"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app/skills') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <Dumbbell size={20} strokeWidth={isActive('/app/skills') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">Skills</span>
                    </Link>
                    <Link
                        to="/app/custom"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app/custom') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <Sparkles size={20} strokeWidth={isActive('/app/custom') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">Custom</span>
                    </Link>
                    <Link
                        to="/app/plan"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app/plan') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <CalendarRange size={20} strokeWidth={isActive('/app/plan') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">Plan</span>
                    </Link>
                    <Link
                        to="/app/history"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app/history') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <HistoryIcon size={20} strokeWidth={isActive('/app/history') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">History</span>
                    </Link>
                    {isAdmin && (
                        <Link
                            to="/admin"
                            className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/admin') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                        >
                            <Shield size={20} strokeWidth={isActive('/admin') ? 2.5 : 2} />
                            <span className="text-[10px] font-medium uppercase tracking-wide">Admin</span>
                        </Link>
                    )}
                    <Link
                        to="/app/profile"
                        className={`flex flex-col items-center justify-center w-full h-full space-y-1 ${isActive('/app/profile') ? 'text-cp-yellow' : 'text-zinc-500 hover:text-zinc-300'}`}
                    >
                        <User size={20} strokeWidth={isActive('/app/profile') ? 2.5 : 2} />
                        <span className="text-[10px] font-medium uppercase tracking-wide">Profile</span>
                    </Link>
                </div>
            </nav>
        </>
    );
};

export default Navbar;
