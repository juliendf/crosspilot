import React, { useState, useEffect, useRef } from 'react';
import { TimerConfig } from '../types';
import { Play, Pause, RotateCcw, CheckCircle2, SkipForward, Flag } from 'lucide-react';
import Button from './Button';
import { useWakeLock } from '../hooks/useWakeLock';



interface WorkoutTimerProps {
    config: TimerConfig;
}

interface SplitRecord {
    id: number;
    label: string;
    time: string;
    mode: string;
}

const WorkoutTimer: React.FC<WorkoutTimerProps> = ({ config }) => {
    // State
    const [timeLeft, setTimeLeft] = useState(0); // In seconds
    const [isActive, setIsActive] = useState(false);
    const [currentRound, setCurrentRound] = useState(1);
    const [isResting, setIsResting] = useState(false); // For Tabata Rest OR EMOM Transition
    const [isFinished, setIsFinished] = useState(false);
    const [splits, setSplits] = useState<SplitRecord[]>([]);

    const intervalRef = useRef<number | null>(null);
    const timerStateRef = useRef({
        displaySeconds: 0,
        remainingMs: 0, // Remaining ms for countdowns, or elapsed ms for FOR_TIME
        round: 1,
        isResting: false,
        lastTickMs: 0,
    });
    const { request: requestWakeLock, release: releaseWakeLock } = useWakeLock();

    // Helper: Check if EMOM has a transition time
    const hasEmomTransition = config.type === 'EMOM' && !!config.transitionSeconds && config.transitionSeconds > 0;
    // Fallback for legacy restSeconds if AI produces it
    const hasEmomRest = config.type === 'EMOM' && !!config.restSeconds && config.restSeconds > 0;

    const isIntervalType = config.type === 'TABATA' || hasEmomTransition || hasEmomRest;

    const getInitialSeconds = () => {
        switch (config.type) {
            case 'AMRAP':
                return (config.durationMinutes || 20) * 60;
            case 'EMOM':
                return config.intervalSeconds || 60;
            case 'TABATA':
                return config.intervalSeconds || 20;
            case 'FOR_TIME':
            default:
                return 0;
        }
    };

    const getWorkSeconds = () => config.intervalSeconds || (config.type === 'TABATA' ? 20 : 60);
    const getRestSeconds = () => config.transitionSeconds || config.restSeconds || 10;

    // Initialize timer based on config
    useEffect(() => {
        resetTimer();
        // eslint-disable-next-line react-hooks/exhaustive-deps -- resetTimer is recreated each render; this effect intentionally runs only when config changes
    }, [config]);

    const resetTimer = () => {
        releaseWakeLock();
        setIsActive(false);
        setIsFinished(false);
        setIsResting(false);
        setCurrentRound(1);
        setSplits([]);
        if (intervalRef.current) clearInterval(intervalRef.current);

        const initialSeconds = getInitialSeconds();
        timerStateRef.current = {
            displaySeconds: initialSeconds,
            remainingMs: initialSeconds * 1000,
            round: 1,
            isResting: false,
            lastTickMs: performance.now(),
        };
        setTimeLeft(initialSeconds);
    };

    const toggleTimer = () => {
        if (isFinished) return;
        const now = performance.now();
        if (!isActive) {
            // Preserve sub-second remainingMs/elapsedMs across pause/resume
            timerStateRef.current.lastTickMs = now;
            requestWakeLock();
        } else {
            // Capture fractional elapsed ms right before pausing
            const deltaMs = Math.max(0, now - timerStateRef.current.lastTickMs);
            if (config.type === 'FOR_TIME') {
                timerStateRef.current.remainingMs += deltaMs;
            } else {
                timerStateRef.current.remainingMs = Math.max(0, timerStateRef.current.remainingMs - deltaMs);
            }
            timerStateRef.current.lastTickMs = now;
            releaseWakeLock();
        }
        setIsActive(!isActive);
    };

    // Helper to format time string
    const formatTime = (seconds: number) => {
        const m = Math.floor(seconds / 60);
        const s = seconds % 60;
        return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    };

    const getIntervalLabel = () => {
        if (hasEmomTransition) return isResting ? '(Transition)' : '(Work)';
        return isResting ? '(Rest)' : '(Work)';
    };

    const handleSplit = () => {
        const timeString = formatTime(timeLeft);
        let label = `Split ${splits.length + 1}`;

        if (isIntervalType) {
            label = `Round ${currentRound} ${getIntervalLabel()}`;
        } else if (config.type === 'EMOM') {
            label = `Round ${currentRound}`;
        } else if (config.type === 'AMRAP') {
            label = `Round ${splits.length + 1}`;
        }

        const newSplit: SplitRecord = {
            id: Date.now(),
            label,
            time: timeString,
            mode: config.type === 'FOR_TIME' ? 'Elapsed' : 'Left'
        };

        setSplits(prev => [newSplit, ...prev]);
    };

    /**
     * Advance timerStateRef by one interval/phase.
     * Returns true when the workout is finished, false if it transitioned to a next phase.
     */
    const advanceOnePhase = (overflowMs: number): boolean => {
        const state = timerStateRef.current;

        if (isIntervalType) {
            if (state.isResting) {
                if (config.rounds && state.round >= config.rounds) {
                    return true;
                }
                const nextDurationMs = getWorkSeconds() * 1000;
                state.isResting = false;
                state.round += 1;
                state.remainingMs = nextDurationMs - overflowMs;
                return false;
            }
            if (config.rounds && state.round >= config.rounds) {
                return true;
            }
            const nextDurationMs = getRestSeconds() * 1000;
            state.isResting = true;
            state.remainingMs = nextDurationMs - overflowMs;
            return false;
        }

        if (config.type === 'EMOM') {
            if (config.rounds && state.round >= config.rounds) {
                return true;
            }
            const nextDurationMs = (config.intervalSeconds || 60) * 1000;
            state.round += 1;
            state.remainingMs = nextDurationMs - overflowMs;
            return false;
        }

        // AMRAP ends when countdown reaches 0
        return true;
    };

    const finishWorkout = () => {
        timerStateRef.current.displaySeconds = 0;
        timerStateRef.current.remainingMs = 0;
        setTimeLeft(0);
        setIsFinished(true);
        setIsActive(false);
        releaseWakeLock();
        if (intervalRef.current) clearInterval(intervalRef.current);
    };

    const handleSkip = () => {
        if (!isIntervalType && config.type !== 'EMOM') return;
        const finished = advanceOnePhase(0);
        timerStateRef.current.lastTickMs = performance.now();
        if (finished) {
            finishWorkout();
            return;
        }
        const nextSeconds = Math.ceil(timerStateRef.current.remainingMs / 1000);
        timerStateRef.current.displaySeconds = nextSeconds;
        setIsResting(timerStateRef.current.isResting);
        setCurrentRound(timerStateRef.current.round);
        setTimeLeft(nextSeconds);
    };

    useEffect(() => {
        if (!isActive || isFinished) {
            if (intervalRef.current) clearInterval(intervalRef.current);
            return;
        }

        timerStateRef.current.lastTickMs = performance.now();

        const tick = () => {
            const now = performance.now();
            const state = timerStateRef.current;
            const deltaMs = Math.max(0, now - state.lastTickMs);
            state.lastTickMs = now;

            if (config.type === 'FOR_TIME') {
                state.remainingMs += deltaMs;
                const nextSeconds = Math.floor(state.remainingMs / 1000);
                if (nextSeconds !== state.displaySeconds) {
                    state.displaySeconds = nextSeconds;
                    setTimeLeft(nextSeconds);
                }
                return;
            }

            state.remainingMs -= deltaMs;

            // Advance through one or more phases cleanly if the tab was background-throttled.
            let phaseChanged = false;
            while (state.remainingMs <= 0) {
                const overflowMs = -state.remainingMs;
                const finished = advanceOnePhase(overflowMs);
                phaseChanged = true;
                if (finished) {
                    finishWorkout();
                    return;
                }
            }

            const nextSeconds = Math.ceil(state.remainingMs / 1000);
            if (phaseChanged) {
                setIsResting(state.isResting);
                setCurrentRound(state.round);
            }
            if (nextSeconds !== state.displaySeconds || phaseChanged) {
                state.displaySeconds = nextSeconds;
                setTimeLeft(nextSeconds);
            }
        };

        intervalRef.current = window.setInterval(tick, 200);
        return () => {
            if (intervalRef.current) clearInterval(intervalRef.current);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps -- timer state lives in timerStateRef so transitions never restart the interval
    }, [isActive, isFinished, config, isIntervalType]);

    const getStatusText = () => {
        if (isFinished) return 'SESSION COMPLETE';
        if (config.type === 'FOR_TIME') return 'ELAPSED TIME';
        if (config.type === 'AMRAP') return 'TIME REMAINING';

        if (isResting) {
            return hasEmomTransition ? 'TRANSITION' : 'REST';
        }

        return 'WORK INTERVAL';
    };

    const getTotalRounds = () => config.rounds ? `/ ${config.rounds}` : '';
    const canSkip = (config.type === 'EMOM' || config.type === 'TABATA') && !isFinished;

    // Dynamic Styles based on state
    const getContainerStyles = () => {
        if (isFinished) return "border-green-500/30 bg-green-950/20 shadow-[inset_0_0_40px_-10px_rgba(34,197,94,0.2)]";
        if (!isActive) return "border-zinc-800 bg-black/40";
        if (isResting) return "border-blue-500/40 bg-blue-950/20 shadow-[inset_0_0_60px_-10px_rgba(59,130,246,0.2)]";
        return "border-cp-yellow/40 bg-yellow-950/20 shadow-[inset_0_0_60px_-10px_rgba(234,179,8,0.2)]";
    };

    const getTextColor = () => {
        if (isFinished) return 'text-green-500';
        if (!isActive) return 'text-white';
        if (isResting) return 'text-blue-400';
        return 'text-cp-yellow';
    };

    return (
        <div className={`w-full transition-all duration-500 border-b p-6 flex flex-col items-center justify-center relative overflow-hidden ${getContainerStyles()}`}>

            {/* Ambient Background Pulse */}
            {isActive && !isResting && (
                <div className="absolute inset-0 bg-gradient-to-tr from-cp-yellow/10 to-transparent opacity-50 animate-pulse pointer-events-none"></div>
            )}
            {isActive && isResting && (
                <div className="absolute inset-0 bg-gradient-to-tr from-blue-500/10 to-transparent opacity-50 animate-pulse pointer-events-none"></div>
            )}

            {/* Reset Button (Top Right) */}
            <button
                onClick={resetTimer}
                className="absolute top-4 right-4 p-2 rounded-lg text-zinc-600 hover:bg-zinc-800 hover:text-zinc-300 transition-colors z-20"
                title="Reset Timer"
            >
                <RotateCcw size={16} />
            </button>

            {/* Header Info */}
            <div className="flex items-center gap-2 mb-4 z-10">
                <span className={`px-2 py-0.5 rounded text-xs font-bold uppercase tracking-wider transition-colors duration-300 ${isFinished ? 'bg-green-900 text-green-200' :
                    isResting ? 'bg-blue-900 text-blue-200' :
                        isActive ? 'bg-yellow-900 text-yellow-200' :
                            'bg-zinc-800 text-zinc-400'
                    }`}>
                    {config.type === 'FOR_TIME' ? 'STOPWATCH' : config.type}
                </span>
                {(config.type === 'EMOM' || config.type === 'TABATA') && (
                    <span className="text-zinc-500 text-xs font-mono">
                        ROUND {currentRound} {getTotalRounds()}
                    </span>
                )}
            </div>

            {/* Main Timer Display */}
            <div className={`text-7xl sm:text-8xl font-black font-mono tabular-nums tracking-tight z-10 mb-2 transition-colors duration-300 ${getTextColor()}`}>
                {formatTime(timeLeft)}
            </div>

            <div className={`text-xs font-bold tracking-[0.2em] mb-6 z-10 uppercase transition-colors duration-300 ${isResting ? 'text-blue-400/60' : isActive ? 'text-zinc-500' : 'text-zinc-600'
                }`}>
                {getStatusText()}
            </div>

            {/* Controls */}
            <div className="flex items-center justify-center gap-4 z-10 w-full max-w-md">

                {/* Split Button */}
                <Button
                    onClick={handleSplit}
                    variant="secondary"
                    className="w-14 h-14 rounded-full p-0 flex items-center justify-center bg-zinc-800/50 border border-zinc-700 hover:bg-zinc-700 backdrop-blur-sm"
                    title="Record Split"
                    disabled={isFinished}
                >
                    <Flag size={20} className="text-zinc-400" />
                </Button>

                {/* Play/Pause */}
                <Button
                    onClick={toggleTimer}
                    className={`w-20 h-20 rounded-full p-0 flex items-center justify-center shadow-2xl transition-all duration-300 ${isFinished
                        ? 'bg-green-500 text-black hover:bg-green-400'
                        : isActive
                            ? isResting
                                ? 'bg-blue-900/80 text-blue-200 border border-blue-500/50 hover:bg-blue-800'
                                : 'bg-zinc-900 text-white border border-zinc-600 hover:bg-zinc-800'
                            : 'bg-cp-yellow hover:bg-yellow-400 text-black scale-110'
                        }`}
                >
                    {isFinished ? <CheckCircle2 size={32} /> : isActive ? <Pause size={32} fill="currentColor" /> : <Play size={32} fill="currentColor" className="ml-1" />}
                </Button>

                {/* Skip Button (Conditional) */}
                <div className="w-14 h-14 flex items-center justify-center">
                    {canSkip && (
                        <Button
                            onClick={handleSkip}
                            variant="secondary"
                            className="w-14 h-14 rounded-full p-0 flex items-center justify-center bg-zinc-800/50 border border-zinc-700 hover:bg-zinc-700 backdrop-blur-sm"
                            title="Skip Interval"
                        >
                            <SkipForward size={20} className="text-zinc-400" />
                        </Button>
                    )}
                </div>
            </div>

            {/* Splits List */}
            {splits.length > 0 && (
                <div className="w-full max-w-xs mt-6 z-10 animate-in slide-in-from-bottom-2">
                    <div className="max-h-32 overflow-y-auto pr-2 scrollbar-thin space-y-1.5">
                        {splits.map((split) => (
                            <div key={split.id} className="flex justify-between items-center text-xs text-zinc-400 border-b border-zinc-800/50 pb-1.5 last:border-0">
                                <span className="font-medium text-zinc-500">{split.label}</span>
                                <div className="flex items-center gap-2">
                                    <span className="text-[10px] uppercase tracking-wider text-zinc-600">{split.mode}</span>
                                    <span className="font-mono text-cp-yellow/80">{split.time}</span>
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
            )}

        </div>
    );
};

export default WorkoutTimer;
