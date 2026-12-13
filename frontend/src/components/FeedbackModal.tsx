import { useState, useEffect, Fragment } from 'react';
import { Dialog, Transition } from '@headlessui/react';
import { AlertCircle, X, CheckCircle, Send, Bug, Lightbulb, Settings, MessageSquare } from 'lucide-react';
import { submitFeedback } from '../services/feedbackService';

interface FeedbackModalProps {
    isOpen: boolean;
    onClose: () => void;
    prefillMessage?: string;
}

const CATEGORIES = [
    { id: 'Bug Report', name: 'Bug Report', icon: Bug, description: "Something isn't working" },
    { id: 'New Feature Request', name: 'New Feature', icon: Lightbulb, description: "I have an idea" },
    { id: 'Change Existing Feature', name: 'Change Request', icon: Settings, description: "Improve a feature" },
    { id: 'Technical Limitation', name: 'Tech Issue', icon: AlertCircle, description: "Device/performance" },
    { id: 'Other', name: 'Other', icon: MessageSquare, description: "General feedback" },
];

const FeedbackModal = ({ isOpen, onClose, prefillMessage }: FeedbackModalProps) => {
    const [rating, setRating] = useState(5);
    const [category, setCategory] = useState(CATEGORIES[1]);
    const [message, setMessage] = useState(prefillMessage ?? '');

    useEffect(() => {
        if (isOpen && prefillMessage) {
            setMessage(prefillMessage);
            setCategory(CATEGORIES[0]); // Bug Report
        }
    }, [isOpen, prefillMessage]);
    const [isSubmitting, setIsSubmitting] = useState(false);
    const [submitted, setSubmitted] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (message.length < 10) {
            setError("Please enter at least 10 characters.");
            return;
        }

        setIsSubmitting(true);
        setError(null);

        try {
            await submitFeedback(rating, category.id, message);
            setSubmitted(true);
            setTimeout(() => {
                onClose();
                // Reset form after closing
                setTimeout(() => {
                    setSubmitted(false);
                    setMessage(prefillMessage ?? '');
                    setRating(5);
                    setCategory(prefillMessage ? CATEGORIES[0] : CATEGORIES[1]);
                }, 300);
            }, 2000);
        } catch (err) {
            console.error(err);
            setError("Failed to send feedback. Please try again.");
        } finally {
            setIsSubmitting(false);
        }
    };

    return (
        <Transition appear show={isOpen} as={Fragment}>
            <Dialog as="div" className="relative z-50" onClose={onClose}>
                <Transition.Child
                    as={Fragment}
                    enter="ease-out duration-300"
                    enterFrom="opacity-0"
                    enterTo="opacity-100"
                    leave="ease-in duration-200"
                    leaveFrom="opacity-100"
                    leaveTo="opacity-0"
                >
                    <div className="fixed inset-0 bg-black/80 backdrop-blur-sm" />
                </Transition.Child>

                <div className="fixed inset-0 overflow-y-auto">
                    <div className="flex min-h-full items-center justify-center p-4 text-center">
                        <Transition.Child
                            as={Fragment}
                            enter="ease-out duration-300"
                            enterFrom="opacity-0 scale-95"
                            enterTo="opacity-100 scale-100"
                            leave="ease-in duration-200"
                            leaveFrom="opacity-100 scale-100"
                            leaveTo="opacity-0 scale-95"
                        >
                            <Dialog.Panel className="w-full max-w-lg transform overflow-hidden rounded-2xl bg-zinc-900 border border-zinc-800 p-6 text-left align-middle shadow-xl transition-all">
                                <div className="flex justify-between items-start mb-6">
                                    <Dialog.Title as="h3" className="text-xl font-black italic uppercase text-white flex items-center gap-2">
                                        {submitted ? (
                                            <>
                                                <CheckCircle className="text-cp-yellow" />
                                                Feedback Sent!
                                            </>
                                        ) : (
                                            <>
                                                <MessageSquare className="text-cp-yellow" />
                                                Send Feedback
                                            </>
                                        )}
                                    </Dialog.Title>
                                    <button onClick={onClose} className="text-zinc-500 hover:text-white transition-colors">
                                        <X size={20} />
                                    </button>
                                </div>

                                {submitted ? (
                                    <div className="py-8 text-center">
                                        <p className="text-zinc-300 mb-2">Thank you for helping us improve!</p>
                                        <p className="text-zinc-500 text-sm">Your feedback has been securely received.</p>
                                    </div>
                                ) : (
                                    <form onSubmit={handleSubmit} className="space-y-6">
                                        {/* Category Selection */}
                                        <div>
                                            <label className="block text-xs font-bold text-zinc-400 uppercase tracking-wider mb-2">
                                                Category
                                            </label>
                                            <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
                                                {CATEGORIES.map((cat) => (
                                                    <button
                                                        key={cat.id}
                                                        type="button"
                                                        onClick={() => setCategory(cat)}
                                                        className={`flex flex-col items-center justify-center p-3 rounded-lg border text-xs text-center transition-all ${
                                                            category.id === cat.id
                                                                ? 'bg-cp-yellow/10 border-cp-yellow text-cp-yellow'
                                                                : 'bg-zinc-800/50 border-zinc-700 text-zinc-400 hover:bg-zinc-800'
                                                        }`}
                                                    >
                                                        <cat.icon size={18} className="mb-1" />
                                                        {cat.name}
                                                    </button>
                                                ))}
                                            </div>
                                        </div>

                                        {/* Rating */}
                                        <div>
                                            <label className="block text-xs font-bold text-zinc-400 uppercase tracking-wider mb-2">
                                                How would you rate your experience?
                                            </label>
                                            <div className="flex gap-2 justify-center bg-zinc-800/30 p-3 rounded-xl border border-zinc-800">
                                                {[1, 2, 3, 4, 5].map((star) => (
                                                    <button
                                                        key={star}
                                                        type="button"
                                                        onClick={() => setRating(star)}
                                                        className={`text-2xl transition-transform hover:scale-110 ${
                                                            rating >= star ? 'grayscale-0' : 'grayscale opacity-30'
                                                        }`}
                                                    >
                                                        ⭐
                                                    </button>
                                                ))}
                                            </div>
                                        </div>

                                        {/* Message */}
                                        <div>
                                            <label htmlFor="message" className="block text-xs font-bold text-zinc-400 uppercase tracking-wider mb-2">
                                                Details
                                            </label>
                                            <textarea
                                                id="message"
                                                rows={4}
                                                className="w-full bg-black border border-zinc-700 rounded-xl p-3 text-white placeholder-zinc-600 focus:outline-none focus:border-cp-yellow transition-colors resize-none text-sm"
                                                placeholder="Tell us what happened or what you'd like to see..."
                                                value={message}
                                                onChange={(e) => setMessage(e.target.value)}
                                            />
                                            <div className="flex justify-between mt-1">
                                                <span className={`text-xs ${message.length > 0 && message.length < 10 ? 'text-red-500' : 'text-zinc-600'}`}>
                                                    Min 10 chars
                                                </span>
                                                <span className="text-xs text-zinc-600">{message.length}/1000</span>
                                            </div>
                                        </div>

                                        {/* Error Message */}
                                        {error && (
                                            <div className="bg-red-500/10 border border-red-500/20 rounded-lg p-3 flex items-center gap-2 text-red-400 text-sm">
                                                <AlertCircle size={16} />
                                                {error}
                                            </div>
                                        )}

                                        {/* Actions */}
                                        <div className="flex justify-end gap-3 pt-2">
                                            <button
                                                type="button"
                                                onClick={onClose}
                                                className="px-4 py-2 rounded-lg text-zinc-400 hover:text-white text-sm font-medium transition-colors"
                                            >
                                                Cancel
                                            </button>
                                            <button
                                                type="submit"
                                                disabled={isSubmitting || message.length < 10}
                                                className="px-6 py-2 bg-cp-yellow text-black rounded-lg text-sm font-bold uppercase tracking-wide hover:bg-yellow-400 disabled:opacity-50 disabled:cursor-not-allowed transition-all flex items-center gap-2"
                                            >
                                                {isSubmitting ? (
                                                    <>Processing...</>
                                                ) : (
                                                    <>Send Feedback <Send size={16} /></>
                                                )}
                                            </button>
                                        </div>
                                        
                                        <p className="text-center text-[10px] text-zinc-600">
                                            Device info will be included automatically to help us debug.
                                        </p>
                                    </form>
                                )}
                            </Dialog.Panel>
                        </Transition.Child>
                    </div>
                </div>
            </Dialog>
        </Transition>
    );
};

export default FeedbackModal;
