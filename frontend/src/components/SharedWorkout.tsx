import { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { getSharedWorkout } from '../services/workoutService';
import { GeneratedWorkout } from '../types';
import MarkdownRenderer from './MarkdownRenderer';

export default function SharedWorkout() {
    const { shareId } = useParams<{ shareId: string }>();
    const [workout, setWorkout] = useState<GeneratedWorkout | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        if (!shareId) return;
        getSharedWorkout(shareId)
            .then(setWorkout)
            .catch(() => setError('This workout link has expired or does not exist.'))
            .finally(() => setLoading(false));
    }, [shareId]);

    return (
        <div className="min-h-screen bg-zinc-950 text-white flex flex-col">
            <header className="px-6 py-4 border-b border-zinc-800 flex items-center justify-between">
                <Link to="/" className="text-cp-yellow font-black text-xl uppercase tracking-tighter">
                    CrossPilot
                </Link>
            </header>

            <main className="flex-1 max-w-3xl mx-auto w-full px-4 py-10">
                {loading && (
                    <div className="text-zinc-400 text-center py-20">Loading workout...</div>
                )}

                {error && (
                    <div className="text-center py-20">
                        <p className="text-zinc-400 mb-4">{error}</p>
                        <Link to="/" className="text-cp-yellow underline text-sm">Go to CrossPilot</Link>
                    </div>
                )}

                {workout && (
                    <div className="space-y-6">
                        <div>
                            <h1 className="text-3xl md:text-4xl font-black uppercase italic tracking-tighter mb-3">
                                {workout.title}
                            </h1>
                            <div className="flex gap-3 text-sm font-medium text-zinc-400">
                                <span className="bg-zinc-800 px-2 py-1 rounded text-zinc-300">
                                    {workout.timerConfig.type}
                                </span>
                                {workout.timerConfig.durationMinutes && (
                                    <span className="bg-zinc-800 px-2 py-1 rounded text-zinc-300">
                                        {workout.timerConfig.durationMinutes} MIN
                                    </span>
                                )}
                            </div>
                        </div>

                        <div className="prose prose-invert max-w-none bg-zinc-900/50 rounded-2xl border border-zinc-800/50 p-6">
                            <MarkdownRenderer content={workout.markdownContent} />
                        </div>
                    </div>
                )}
            </main>

            <div className="sticky bottom-0 bg-zinc-900 border-t border-zinc-800 px-4 py-4 text-center">
                <p className="text-zinc-400 text-sm mb-2">Generate your own AI-powered workout</p>
                <Link
                    to="/"
                    className="inline-block bg-cp-yellow text-black font-bold uppercase tracking-wider text-sm px-6 py-2 rounded-lg hover:bg-yellow-400 transition-colors"
                >
                    Try CrossPilot free
                </Link>
            </div>
        </div>
    );
}
