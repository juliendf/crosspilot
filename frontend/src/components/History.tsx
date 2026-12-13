import { useState, useEffect } from 'react';
import axios from 'axios';
import { useNavigate } from 'react-router-dom';
import { Calendar, Clock, Dumbbell, Trash2, CheckCircle, Star } from 'lucide-react';
import { GeneratedWorkout } from '../types';
import { getUserHistory, deleteWorkout } from '../services/workoutService';
import Button from './Button';
import Navbar from './Navbar';
import ConfirmationModal from './ConfirmationModal';


function History() {
    const navigate = useNavigate();
    const [workouts, setWorkouts] = useState<GeneratedWorkout[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    // Delete Modal State
    const [workoutToDelete, setWorkoutToDelete] = useState<string | null>(null);
    const [isDeleting, setIsDeleting] = useState(false);

    useEffect(() => {
        loadHistory();
    }, []);

    const loadHistory = async () => {
        try {
            const data = await getUserHistory();
            setWorkouts(data);
        } catch (err: unknown) {
            console.error(err);
            const detail = axios.isAxiosError(err)
                ? (err.response?.data?.detail as { message?: string } | string | undefined)
                : undefined;
            const message = (typeof detail === 'string' ? detail : detail?.message)
                ?? (err instanceof Error ? err.message : undefined)
                ?? 'Failed to load history';
            setError(message);
        } finally {
            setLoading(false);
        }
    };

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const handleSelectWorkout = (workout: GeneratedWorkout) => {
        navigate('/app/custom', { state: { workout } });
    };

    const handleDeleteClick = (e: React.MouseEvent, id: string) => {
        e.stopPropagation();
        setWorkoutToDelete(id);
    };

    const confirmDelete = async () => {
        if (!workoutToDelete) return;

        setIsDeleting(true);
        try {
            await deleteWorkout(workoutToDelete);
            setWorkouts(prev => prev.filter(w => w.id !== workoutToDelete));
            setWorkoutToDelete(null);
        } catch (err) {
            setError('Failed to delete workout. Please try again.');
            setWorkoutToDelete(null);
        } finally {
            setIsDeleting(false);
        }
    };

    if (loading) {
        return (
            <div className="max-w-4xl mx-auto p-6 text-center">
                <div className="animate-pulse text-zinc-500">Loading history...</div>
            </div>
        );
    }

    if (error) {
        return (
            <div className="max-w-4xl mx-auto p-6 text-center">
                <div className="text-red-500 mb-4">{error}</div>
                <Button onClick={() => navigate(-1)}>Go Back</Button>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
            <Navbar onLogout={handleLogout} />
            <div className="max-w-7xl mx-auto px-4 md:px-6 relative">
                <div className="flex items-center mb-12">
                    <h1 className="text-3xl md:text-5xl font-black tracking-tighter text-white uppercase italic">
                        Workout <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">History</span>
                    </h1>
                </div>

                <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
                    {workouts.length === 0 ? (
                        <div className="text-center py-12 bg-zinc-900/50 rounded-2xl border border-zinc-800">
                            <p className="text-zinc-500">No saved workouts yet.</p>
                        </div>
                    ) : (
                        workouts.map((workout) => (
                            <div
                                key={workout.id}
                                onClick={() => handleSelectWorkout(workout)}
                                className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 cursor-pointer hover:border-cp-yellow transition-all group relative"
                            >
                                <div className="flex justify-between items-start mb-4">
                                    <div>
                                        <h3 className="text-xl font-bold text-white mb-2 group-hover:text-cp-yellow transition-colors">
                                            {workout.title}
                                        </h3>
                                        <div className="flex flex-wrap items-center gap-4 text-sm text-zinc-400">
                                            <div className="flex items-center gap-1">
                                                <Calendar size={14} />
                                                <span>{new Date(workout.createdAt || '').toLocaleDateString()}</span>
                                            </div>
                                            <div className="flex items-center gap-1">
                                                <Clock size={14} />
                                                <span>{workout.timerConfig.durationMinutes || '?'} min</span>
                                            </div>
                                            <div className="flex items-center gap-1">
                                                <Dumbbell size={14} />
                                                <span>{workout.timerConfig.type}</span>
                                            </div>
                                        </div>
                                        {workout.completed && (
                                            <div className="mt-3 flex items-center gap-4">
                                                <div className="flex items-center gap-1.5 px-2 py-1 bg-green-500/10 text-green-500 rounded text-xs font-medium border border-green-500/20">
                                                    <CheckCircle size={12} />
                                                    <span>Completed</span>
                                                </div>
                                                {workout.score && (
                                                    <span className="text-sm text-zinc-300 font-medium">
                                                        Score: <span className="text-white">{workout.score}</span>
                                                    </span>
                                                )}
                                                {workout.rating && (
                                                    <div className="flex items-center gap-1">
                                                        <Star size={14} className="fill-cp-yellow text-cp-yellow" />
                                                        <span className="text-sm text-white">{workout.rating}</span>
                                                    </div>
                                                )}
                                            </div>
                                        )}
                                    </div>
                                    <button
                                        onClick={(e) => handleDeleteClick(e, workout.id!)}
                                        className="p-2 text-zinc-500 hover:text-red-500 hover:bg-zinc-800 rounded-full transition-colors z-10"
                                        title="Delete Workout"
                                    >
                                        <Trash2 size={20} />
                                    </button>
                                </div>
                            </div>
                        ))
                    )}
                </div>

                {/* Delete Confirmation Modal */}
                <ConfirmationModal
                    isOpen={!!workoutToDelete}
                    onClose={() => setWorkoutToDelete(null)}
                    onConfirm={confirmDelete}
                    title="Delete Workout?"
                    message="Are you sure you want to delete this workout? This action cannot be undone."
                    confirmText="Delete"
                    isDangerous={true}
                    isLoading={isDeleting}
                />
            </div>
        </div>
    );
}

export default History;
