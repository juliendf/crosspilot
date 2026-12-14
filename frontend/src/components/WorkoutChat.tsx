import React, { useState, useRef, useEffect } from 'react';
import { GeneratedWorkout, ChatConfirmationProposal, ChatMessage } from '../types';
import { Send, Bot, User, Loader2 } from 'lucide-react';
import MarkdownRenderer from './MarkdownRenderer';
import { createCoachChat } from '../services/workoutService';

interface WorkoutChatProps {
    workoutData: GeneratedWorkout;
    chatKey: string;
    onUpdateWorkout: (data: GeneratedWorkout) => void;
}

const SUGGESTIONS = [
    "Recommended weights?",
    "Movement standards?",
    "Pacing strategy?",
    "Scale down options?"
];

const ChatMessageBubble = React.memo<{ msg: ChatMessage }>(({ msg }) => (
    <div className={`flex items-start gap-3 ${msg.role === 'user' ? 'flex-row-reverse' : ''}`}>
        <div className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 ${msg.role === 'user' ? 'bg-zinc-700 text-zinc-200' : 'bg-cp-yellow text-black'}`}>
            {msg.role === 'user' ? <User size={14} /> : <Bot size={14} />}
        </div>

        <div className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${msg.role === 'user'
            ? 'bg-zinc-800 text-white rounded-tr-none'
            : 'bg-zinc-900/80 border border-zinc-800 text-zinc-300 rounded-tl-none'
            }`}>
            {msg.role === 'model' ? (
                <MarkdownRenderer content={msg.text} compact={true} />
            ) : (
                msg.text
            )}
        </div>
    </div>
));
ChatMessageBubble.displayName = 'ChatMessageBubble';

const WorkoutChat: React.FC<WorkoutChatProps> = ({ workoutData, chatKey: CHAT_KEY, onUpdateWorkout: _onUpdateWorkout }) => {
    const initialCoachMessage = workoutData.coachNotes
        ? workoutData.coachNotes
        : `I've analyzed "${workoutData.title}". How can I help you attack this session?`;

    const [messages, setMessages] = useState<ChatMessage[]>(() => {
        try {
            const stored = sessionStorage.getItem(CHAT_KEY);
            if (stored) return JSON.parse(stored) as ChatMessage[];
        } catch (e) {
            // ignore parse errors
        }
        return [
            {
                role: 'model',
                text: initialCoachMessage
            }
        ];
    });
    const [pendingProposal, setPendingProposal] = useState<ChatConfirmationProposal | null>(null);
    const [input, setInput] = useState('');
    const [isThinking, setIsThinking] = useState(false);
    const [isStreaming, setIsStreaming] = useState(false);
    const [statusMessage, setStatusMessage] = useState<string | null>(null);
    const chatContainerRef = useRef<HTMLDivElement>(null);
    const rafIdRef = useRef<number | null>(null);
    const pendingTextRef = useRef<string>('');

    useEffect(() => {
        try {
            const stored = sessionStorage.getItem(CHAT_KEY);
            if (stored) {
                setMessages(JSON.parse(stored) as ChatMessage[]);
            } else {
                setMessages([{ role: 'model', text: initialCoachMessage }]);
            }

            const storedProposal = sessionStorage.getItem(`${CHAT_KEY}:proposal`);
            setPendingProposal(storedProposal ? JSON.parse(storedProposal) as ChatConfirmationProposal : null);

            const draftKey = `${CHAT_KEY}:draft`;
            const storedDraft = sessionStorage.getItem(draftKey);
            setInput(storedDraft || '');
        } catch (e) {
            setMessages([{ role: 'model', text: initialCoachMessage }]);
            setPendingProposal(null);
            setInput('');
        }

        if (chatContainerRef.current) {
            chatContainerRef.current.scrollTop = 0;
        }
    }, [CHAT_KEY, initialCoachMessage]);

    // Auto-scroll to bottom of chat container only
    useEffect(() => {
        // restore scroll position if available on mount
        try {
            const scrollKey = `${CHAT_KEY}:scroll`;
            const stored = sessionStorage.getItem(scrollKey);
            if (stored && chatContainerRef.current) {
                chatContainerRef.current.scrollTop = Number(stored);
                return;
            }
        } catch (e) {
            // ignore
        }

        if (chatContainerRef.current) {
            chatContainerRef.current.scrollTop = chatContainerRef.current.scrollHeight;
        }
    }, [CHAT_KEY]);

    // persist scroll and messages whenever messages settle (avoid serializing on every SSE chunk)
    useEffect(() => {
        if (isStreaming) return;

        if (chatContainerRef.current) {
            const key = `${CHAT_KEY}:scroll`;
            try {
                sessionStorage.setItem(key, String(chatContainerRef.current.scrollTop));
            } catch (e) {
                // ignore
            }
        }

        try {
            sessionStorage.setItem(CHAT_KEY, JSON.stringify(messages));
            const proposalKey = `${CHAT_KEY}:proposal`;
            if (pendingProposal) {
                sessionStorage.setItem(proposalKey, JSON.stringify(pendingProposal));
            } else {
                sessionStorage.removeItem(proposalKey);
            }
        } catch (e) {
            // ignore
        }
    }, [CHAT_KEY, messages, pendingProposal, isStreaming]);

    // Auto-scroll to bottom on new messages, thinking indicator, or confirmation proposal
    useEffect(() => {
        if (chatContainerRef.current) {
            chatContainerRef.current.scrollTop = chatContainerRef.current.scrollHeight;
        }
    }, [messages, isThinking, pendingProposal]);

    // Debounce draft input persistence to sessionStorage
    useEffect(() => {
        const draftKey = `${CHAT_KEY}:draft`;
        const timeoutId = window.setTimeout(() => {
            try {
                sessionStorage.setItem(draftKey, input);
            } catch (e) {
                // ignore
            }
        }, 300);
        return () => window.clearTimeout(timeoutId);
    }, [CHAT_KEY, input]);

    // Cancel any queued animation frame on unmount
    useEffect(() => {
        return () => {
            if (rafIdRef.current !== null) {
                cancelAnimationFrame(rafIdRef.current);
            }
        };
    }, []);

    const updateLastModelMessage = (text: string) => {
        setMessages(prev => {
            if (prev.length === 0) return prev;
            const lastMsg = prev[prev.length - 1];
            if (lastMsg.role !== 'model' || lastMsg.text === text) return prev;
            return [...prev.slice(0, -1), { ...lastMsg, text }];
        });
    };

    const flushStreamingText = () => {
        if (rafIdRef.current !== null) {
            cancelAnimationFrame(rafIdRef.current);
            rafIdRef.current = null;
        }
        updateLastModelMessage(pendingTextRef.current);
    };

    const sendMessage = async (textToSend: string) => {
        if (!textToSend.trim()) return;

        const userMsg: ChatMessage = { role: 'user', text: textToSend };
        setMessages(prev => [...prev, userMsg]);
        setPendingProposal(null);
        setStatusMessage(null);
        setIsThinking(true);
        setIsStreaming(true);
        setInput('');
        pendingTextRef.current = '';

        try {
            const chatService = createCoachChat(workoutData);
            const stream = await chatService.sendMessageStream({
                message: textToSend,
                history: messages
            });

            // Create placeholder for model response
            setMessages(prev => [...prev, { role: 'model', text: '' }]);

            let fullResponse = '';

            for await (const event of stream) {
                if (event.type === 'status') {
                    setStatusMessage(event.content);
                    setIsThinking(true);
                    continue;
                }

                setIsThinking(false); // Stop thinking once content arrives
                setStatusMessage(null);

                if (event.type === 'text') {
                    fullResponse += event.content;
                    pendingTextRef.current = fullResponse;
                    if (rafIdRef.current === null) {
                        rafIdRef.current = requestAnimationFrame(() => {
                            rafIdRef.current = null;
                            updateLastModelMessage(pendingTextRef.current);
                        });
                    }
                } else if (event.type === 'workout_update') {
                    // Call the parent update handler
                    if (_onUpdateWorkout) {
                        _onUpdateWorkout({
                            ...workoutData,
                            ...event.data,
                        });
                    }
                } else if (event.type === 'confirmation_required') {
                    setPendingProposal({
                        message: event.message,
                        summary: event.summary,
                        proposedWorkout: event.proposedWorkout,
                        instruction: event.instruction,
                        actions: event.actions,
                    });
                }
            }
            flushStreamingText();
            // Drop the trailing empty placeholder if the stream only emitted tool/proposal events.
            if (!pendingTextRef.current.trim()) {
                setMessages(prev => {
                    const last = prev[prev.length - 1];
                    return last && last.role === 'model' && !last.text.trim() ? prev.slice(0, -1) : prev;
                });
            }
            setIsThinking(false);
            setStatusMessage(null);

        } catch (error) {
            console.error("Chat Error", error);
            if (rafIdRef.current !== null) {
                cancelAnimationFrame(rafIdRef.current);
                rafIdRef.current = null;
            }
            setMessages(prev => [...prev, { role: 'model', text: "Sorry, I lost connection to the Roxzone. Try again?" }]);
            setIsThinking(false);
            setStatusMessage(null);
        } finally {
            setIsStreaming(false);
        }
    };

    const handleSendClick = () => {
        sendMessage(input);
    };

    const handleApplyChange = () => {
        if (!pendingProposal) return;
        if (_onUpdateWorkout) {
            _onUpdateWorkout({
                ...workoutData,
                ...pendingProposal.proposedWorkout,
            });
        }
        setMessages(prev => [...prev, { role: 'model', text: 'Done — I applied the proposed change.' }]);
        setPendingProposal(null);
    };

    const handleKeepCurrent = () => {
        setMessages(prev => [...prev, { role: 'model', text: 'Keeping your current workout unchanged.' }]);
        setPendingProposal(null);
    };

    const handleTryAgain = () => {
        const retryInstruction = pendingProposal?.instruction;
        setPendingProposal(null);
        if (retryInstruction) {
            void sendMessage(`Try another option for this change: ${retryInstruction}`);
        }
    };

    const handleKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSendClick();
        }
    };

    return (
        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl overflow-hidden flex flex-col h-[500px] md:h-[750px] shadow-xl">
            {/* Header */}
            <div className="bg-zinc-800/50 p-4 border-b border-zinc-800 flex items-center gap-3">
                <div className="bg-cp-yellow/10 p-2 rounded-lg text-cp-yellow">
                    <Bot size={20} />
                </div>
                <div>
                    <h3 className="font-bold text-white text-sm uppercase">Coach H</h3>
                    <div className="flex items-center gap-1.5">
                        <span className="w-1.5 h-1.5 rounded-full bg-green-500 animate-pulse"></span>
                        <span className="text-xs text-zinc-400">Online</span>
                    </div>
                </div>
            </div>

            {/* Messages Area */}
            <div
                ref={chatContainerRef}
                className="flex-1 overflow-y-auto p-4 space-y-4 bg-zinc-950/50 scrollbar-thin"
            >
                {messages.map((msg, idx) => (
                    <ChatMessageBubble key={idx} msg={msg} />
                ))}

                {isThinking && (
                    <div className="flex items-start gap-3">
                        <div className="w-8 h-8 rounded-full bg-cp-yellow flex items-center justify-center shrink-0">
                            <Bot size={14} className="text-black" />
                        </div>
                        <div className="bg-zinc-900/80 border border-zinc-800 rounded-2xl rounded-tl-none px-4 py-3 flex items-center gap-2">
                            <Loader2 size={14} className="animate-spin text-cp-yellow" />
                            <span className="text-xs text-zinc-400">{statusMessage || 'Thinking...'}</span>
                        </div>
                    </div>
                )}

                {pendingProposal && (
                    <div className="border border-cp-yellow/30 bg-cp-yellow/5 rounded-xl p-4 space-y-3">
                        <p className="text-sm text-zinc-200">{pendingProposal.message}</p>
                        <div className="rounded-lg border border-zinc-800 bg-zinc-950/70 p-3 text-sm text-zinc-300">
                            {pendingProposal.summary}
                        </div>
                        <div className="flex flex-wrap gap-2">
                            <button
                                onClick={handleApplyChange}
                                className="px-3 py-2 rounded-lg bg-cp-yellow text-black text-sm font-semibold hover:bg-yellow-400 transition-colors"
                            >
                                Apply change
                            </button>
                            <button
                                onClick={handleKeepCurrent}
                                className="px-3 py-2 rounded-lg bg-zinc-800 border border-zinc-700 text-zinc-200 text-sm hover:bg-zinc-700 transition-colors"
                            >
                                Keep current
                            </button>
                            <button
                                onClick={handleTryAgain}
                                className="px-3 py-2 rounded-lg bg-zinc-800 border border-zinc-700 text-zinc-200 text-sm hover:bg-zinc-700 transition-colors"
                            >
                                Try again
                            </button>
                        </div>
                    </div>
                )}
            </div>


            {/* Input Area */}
            <div className="bg-zinc-900 border-t border-zinc-800">
                {/* Quick Ask Chips */}
                <div className="px-4 pt-3 flex flex-wrap gap-2">
                    {SUGGESTIONS.map((suggestion) => (
                        <button
                            key={suggestion}
                            onClick={() => sendMessage(suggestion)}
                            disabled={isThinking}
                            className="whitespace-nowrap px-3 py-1.5 rounded-full bg-zinc-800 border border-zinc-700 text-xs text-zinc-300 hover:bg-zinc-700 hover:text-white hover:border-zinc-600 transition-colors disabled:opacity-50"
                        >
                            {suggestion}
                        </button>
                    ))}
                </div>

                <div className="p-4 relative flex items-end gap-2">
                    <textarea
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        onKeyDown={handleKeyDown}
                        placeholder="Ask to change exercises, weights, or pacing..."
                        className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-3 text-sm text-white placeholder:text-zinc-600 focus:outline-none focus:border-cp-yellow/50 focus:ring-1 focus:ring-cp-yellow/50 resize-none min-h-[80px] max-h-[150px]"
                        rows={3}
                    />
                    <button
                        onClick={handleSendClick}
                        disabled={!input.trim() || isThinking}
                        className="bg-cp-yellow hover:bg-yellow-400 disabled:opacity-50 disabled:cursor-not-allowed text-black p-3 rounded-xl transition-colors shadow-lg shadow-yellow-500/10"
                    >
                        <Send size={18} />
                    </button>
                </div>
            </div>
        </div >
    );
};

export default WorkoutChat;
