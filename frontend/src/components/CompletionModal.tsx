import React, { useState } from 'react';
import { X, Star, Save } from 'lucide-react';
import { TimerType } from '../types';
import Button from './Button';

interface CompletionModalProps {
    isOpen: boolean;
    onClose: () => void;
    onSave: (data: { score: string; rating: number }) => void;
    workoutType: TimerType;
    workoutTitle: string;
    error?: string | null;
}

const CompletionModal: React.FC<CompletionModalProps> = ({
    isOpen,
    onClose,
    onSave,
    workoutType,
    workoutTitle,
    error,
}) => {
    const [score, setScore] = useState('');
    const [rating, setRating] = useState(0);
    const [hoverRating, setHoverRating] = useState(0);
    const [isSubmitting, setIsSubmitting] = useState(false);

    if (!isOpen) return null;

    const handleSubmit = () => {
        if (rating === 0) return; // Require rating
        setIsSubmitting(true);
        onSave({ score, rating });
        setIsSubmitting(false);
    };

    const getScoreLabel = () => {
        switch (workoutType) {
            case 'FOR_TIME':
                return 'Time (e.g., 45:30)';
            case 'AMRAP':
                return 'Rounds + Reps';
            case 'EMOM':
            case 'TABATA':
                return 'Notes / Total Reps';
            default:
                return 'Score / Notes';
        }
    };

    return (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-sm z-[100] flex items-center justify-center p-4">
            <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 w-full max-w-md shadow-2xl animate-in fade-in zoom-in duration-200">
                <div className="flex justify-between items-start mb-6">
                    <div>
                        <h3 className="text-xl font-bold text-white">Session Completed!</h3>
                        <p className="text-sm text-zinc-400 mt-1">{workoutTitle}</p>
                    </div>
                    <button onClick={onClose} className="text-zinc-400 hover:text-white transition-colors">
                        <X size={24} />
                    </button>
                </div>

                <div className="space-y-6">
                    {/* Score Input */}
                    <div className="space-y-2">
                        <label className="text-sm font-medium text-zinc-300">
                            {getScoreLabel()}
                        </label>
                        <input
                            type="text"
                            value={score}
                            onChange={(e) => setScore(e.target.value)}
                            className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-3 text-white focus:outline-none focus:border-cp-yellow focus:ring-1 focus:ring-cp-yellow placeholder:text-zinc-600"
                            placeholder={workoutType === 'FOR_TIME' ? "MM:SS" : "Enter your score..."}
                            autoFocus
                        />
                    </div>

                    {/* Rating Input */}
                    <div className="space-y-2">
                        <label className="text-sm font-medium text-zinc-300 block text-center">
                            Rate this Session
                        </label>
                        <div className="flex justify-center gap-2">
                            {[1, 2, 3, 4, 5].map((star) => (
                                <button
                                    key={star}
                                    type="button"
                                    onClick={() => setRating(star)}
                                    onMouseEnter={() => setHoverRating(star)}
                                    onMouseLeave={() => setHoverRating(0)}
                                    className="transition-transform hover:scale-110 focus:outline-none"
                                >
                                    <Star
                                        size={32}
                                        className={`${star <= (hoverRating || rating)
                                                ? 'fill-cp-yellow text-cp-yellow'
                                                : 'text-zinc-600'
                                            } transition-colors`}
                                    />
                                </button>
                            ))}
                        </div>
                    </div>

                    {/* Error */}
                    {error && (
                        <div className="p-3 bg-red-500/10 border border-red-500/20 rounded-lg text-red-400 text-sm">
                            {error}
                        </div>
                    )}

                    {/* Actions */}
                    <div className="flex gap-3 pt-2">
                        <Button variant="ghost" onClick={onClose} className="flex-1">
                            Cancel
                        </Button>
                        <Button
                            onClick={handleSubmit}
                            disabled={isSubmitting || rating === 0}
                            className="flex-1"
                        >
                            <Save size={18} className="mr-2" />
                            Save to History
                        </Button>
                    </div>
                </div>
            </div>
        </div>
    );
};

export default CompletionModal;
