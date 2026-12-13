import { Link } from 'react-router-dom';
import { Home, ArrowLeft } from 'lucide-react';

function NotFound() {
    return (
        <div className="min-h-screen bg-black text-white flex items-center justify-center selection:bg-cp-yellow selection:text-black">
            <div className="text-center px-6">
                {/* 404 Animation */}
                <div className="mb-8">
                    <h1 className="text-9xl md:text-[200px] font-black tracking-tighter text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600 animate-pulse">
                        404
                    </h1>
                </div>

                {/* Message */}
                <h2 className="text-3xl md:text-4xl font-bold mb-4">
                    Page Not Found
                </h2>
                <p className="text-zinc-400 text-lg mb-12 max-w-md mx-auto">
                    Looks like you've wandered off the course. Let's get you back on track.
                </p>

                {/* Action Buttons */}
                <div className="flex flex-col sm:flex-row gap-4 justify-center">
                    <Link
                        to="/"
                        className="inline-flex items-center justify-center gap-2 bg-cp-yellow text-black px-8 py-4 rounded-full text-lg font-bold hover:bg-yellow-400 transition-all transform hover:scale-105"
                    >
                        <Home size={20} />
                        Go Home
                    </Link>
                    <button
                        onClick={() => window.history.back()}
                        className="inline-flex items-center justify-center gap-2 bg-zinc-900 text-white border border-zinc-800 px-8 py-4 rounded-full text-lg font-bold hover:bg-zinc-800 transition-all"
                    >
                        <ArrowLeft size={20} />
                        Go Back
                    </button>
                </div>

                {/* Branding */}
                <div className="mt-16">
                    <Link to="/" className="text-2xl font-black tracking-tighter italic text-zinc-600 hover:text-zinc-400 transition-colors">
                        CROSS<span className="text-cp-yellow">PILOT</span>.ai
                    </Link>
                </div>
            </div>
        </div>
    );
}

export default NotFound;
