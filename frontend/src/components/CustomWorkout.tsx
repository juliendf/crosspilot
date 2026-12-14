import { useState, useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import Navbar from './Navbar';
import { Dumbbell, Timer, Flame, MessageSquare, ChevronRight, Sparkles, AlertCircle, Save, X, CheckCircle, Clock, Share2, Copy, RefreshCw } from 'lucide-react';
import CompletionModal from './CompletionModal';
import ConfirmationModal from './ConfirmationModal';
import { PresetOption, TimerType, GeneratedWorkout, WorkoutState, GenerationSnapshot, WorkoutStreamPartial } from '../types';
import { generateWorkout, generateWorkoutStream, regenerateWorkout, saveWorkout, shareWorkout, WorkoutApiError } from '../services/workoutService';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import FeedbackModal from './FeedbackModal';

import WorkoutTimer from './WorkoutTimer';
import WorkoutChat from './WorkoutChat';
import SegmentedControl from './SegmentedControl/SegmentedControl';
import MarkdownRenderer from './MarkdownRenderer';
import Button from './Button';
import EquipmentSelector from './EquipmentSelector';
import { ALL_EQUIPMENT } from '../data/equipment';


// --- Constants ---
const PRESETS: PresetOption[] = [
    // --- Endurance & Hybrid ---
    {
        id: 'endurance',
        label: 'Long Intensity',
        category: 'endurance',
        description: 'Aerobic engine',
        promptSuffix: 'Focus on long-duration, steady-state intensity and aerobic capacity.',
        features: ['Zone 2 focus', '60min+ duration', 'Low technical demand', 'Steady pacing'],
        focusMovements: ['Running', 'Rowing', 'SkiErg', 'Light carries'],
        icon: <Activity size={18} />
    },
    {
        id: 'running',
        label: 'Improve Running',
        category: 'endurance',
        description: 'Endurance & speed',
        promptSuffix: 'Focus on aerobic capacity and running efficiency.',
        features: ['Interval training', 'Pace work', 'Speed endurance', 'Track style drills'],
        focusMovements: ['800m repeats', 'Tempo runs', 'Cadence drills', 'Hill sprints'],
        icon: <Activity size={18} />
    },
    {
        id: 'race_sim',
        label: 'Race Simulation',
        category: 'endurance',
        description: 'Competition prep',
        promptSuffix: 'Simulate the demands of a full hybrid endurance race.',
        features: ['Compromised running', 'Station transitions', 'High volume', 'Race pace simulation'],
        focusMovements: ['Sled pushes', 'Sandbag lunges', 'Wall balls', 'Burpee broad jumps'],
        icon: <Flag size={18} />
    },
    {
        id: 'stations',
        label: 'Functional Skills',
        category: 'endurance',
        description: 'Master movements',
        promptSuffix: 'Focus on functional fitness stations (Sleds, Burpees, Lunges, Wall Balls, etc.).',
        features: ['Sled proficiency', 'Wall ball volume', 'Burpee efficiency', 'Functional movement flow'],
        focusMovements: ['Heavy sleds', 'High-rep kettlebells', 'Farmers walk', 'Box jumps'],
        icon: <Box size={18} />
    },
    {
        id: 'weight_loss',
        label: 'Lose Weight',
        category: 'endurance',
        description: 'Metabolic demand',
        promptSuffix: 'Focus on maximum calorie burn and metabolic stress.',
        features: ['High intensity intervals', 'Full body movement', 'Short rest periods', 'Calorie-dense work'],
        focusMovements: ['Assault bike', 'Burpees', 'Thrusters', 'Bodyweight complexes'],
        icon: <Flame size={18} />
    },

    // --- Strength & Technical ---
    {
        id: 'strength_tech',
        label: 'Strength & Tech',
        category: 'strength',
        description: 'Lifts & gymnastics',
        promptSuffix: 'Focus on absolute strength, power, and technical functional movement.',
        features: ['Heavy lifting', 'Skill proficiency', 'Technical skill work', 'Precision movements'],
        focusMovements: ['Barbell work', 'Toes-to-bar', 'Full cleans', 'Double unders'],
        icon: <Dumbbell size={18} />
    },
    {
        id: 'olympic',
        label: 'Olympic Power',
        category: 'strength',
        description: 'Cleans & Snatches',
        promptSuffix: 'Focus on explosive power and technical proficiency in Olympic lifts.',
        features: ['Snatch variations', 'Clean & Jerk', 'Explosive power', 'Barbell skill work'],
        focusMovements: ['Snatches', 'Clean & Jerk', 'Hang pulls', 'Power cleans'],
        icon: <Zap size={18} />
    },
    {
        id: 'gymnastics',
        label: 'Gymnastic Skill',
        category: 'strength',
        description: 'Bodyweight mastery',
        promptSuffix: 'Focus on gymnastic/calisthenic skills and core stability.',
        features: ['Pull-ups/Muscle-ups', 'Handstand work', 'Core isolation', 'Bodyweight mastery'],
        focusMovements: ['Muscle-ups', 'Handstand walks', 'L-Sits', 'Strict pull-ups'],
        icon: <Fist size={18} />
    },
    {
        id: 'metcon_grind',
        label: 'Metcon Grind',
        category: 'strength',
        description: 'High power output',
        promptSuffix: 'High-power output metcons. Heavy weights moved fast.',
        features: ['Heavy output metcons', 'Barbell cycling', 'High technical demand', 'Explosive transitions'],
        focusMovements: ['Heavy thrusters', 'Chest-to-bar', 'Deadlift intervals', 'Wall walks'],
        icon: <Flame size={18} />
    },
    {
        id: 'base_strength',
        label: 'Base Strength',
        category: 'strength',
        description: 'Big compound lifts',
        promptSuffix: 'Focus on raw absolute strength and powerlifting fundamentals.',
        features: ['Squat/Deadlift/Bench', 'Low rep focus', 'Pure power', 'High recovery time'],
        focusMovements: ['Back squats', 'Deadlifts', 'Bench press', 'Military press'],
        icon: <Dumbbell size={18} />
    },
    {
        id: 'func_bodybuilding',
        label: 'Func. Bodybuilding',
        category: 'strength',
        description: 'Aesthetics & function',
        promptSuffix: 'Focus on functional hypertrophy and structural balance.',
        features: ['Muscle hypertrophy', 'Unilateral work', 'Structural balance', 'Controlled tempo'],
        focusMovements: ['Split squats', 'Strict press', 'Weighted pull-ups', 'DB Row'],
        icon: <Users size={18} />
    },

    // --- General/Shared ---
    {
        id: 'sweat',
        label: 'Make Me Sweat',
        category: 'endurance',
        description: 'High intensity grit',
        promptSuffix: 'Maximum intensity and grit. Non-stop movement.',
        features: ['Grit focus', 'Short rest intervals', 'Constant movement', 'Max heart rate'],
        focusMovements: ['Wall balls', 'Box jumps', 'Burpees', 'Air bike'],
        icon: <Droplet size={18} />
    },
    {
        id: 'metabolism',
        label: 'Improve Metabolism',
        category: 'strength',
        description: 'EPOC & fat burning',
        promptSuffix: 'Focus on short, explosive bursts to maximize EPOC.',
        features: ['Sprints', 'Heavy functional bursts', 'Contrast training', 'Max metabolic stress'],
        focusMovements: ['Deadlifts', 'Kettlebell swings', 'Plyometrics', 'Row sprints'],
        icon: <Zap size={18} />
    },
    {
        id: 'partner',
        label: 'Duo Session',
        category: 'endurance',
        description: 'Partner synergy',
        promptSuffix: 'Designed for 2 athletes. Focus on synergy.',
        features: ['Partner work', 'IGOUGO format', 'Shared workload', 'Communication focus'],
        focusMovements: ['Sync burpees', 'Partner carries', 'Split row/run', 'Med ball toss'],
        icon: <Users size={18} />
    },
    {
        id: 'easy',
        label: 'Easy Session',
        category: 'endurance',
        description: 'Low complexity flow',
        promptSuffix: 'Low complexity, moderate intensity focus.',
        features: ['Active recovery', 'Mobility flow', 'Low technical demand', 'Stress reduction'],
        focusMovements: ['Yoga flow', 'Zone 1-2 row', 'Dynamic stretching', 'Walking'],
        icon: <Smile size={18} />
    },
    {
        id: 'grip',
        label: 'Improve Grip',
        category: 'strength',
        description: 'Posterior & forearm',
        promptSuffix: 'Focus on grip strength and forearm endurance.',
        features: ['Hang work', 'Farmers carry', 'Heavy sled pull', 'Forearm endurance'],
        focusMovements: ['Farmers walk', 'Pull-up bar hangs', 'Towel pull-ups', 'Suitcase carry'],
        icon: <Hand size={18} />
    },
];

// Icon placeholders since we don't have all lucide icons imported above
function Flag({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z" /><line x1="4" x2="4" y1="22" y2="15" /></svg> }
function Activity({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2" /></svg> }
function Box({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /><line x1="3.27" y1="6.96" x2="12" y2="12.01" /><line x1="20.73" y1="6.96" x2="12" y2="12.01" /></svg> }
function Hand({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 11V6a2 2 0 0 0-2-2v0a2 2 0 0 0-2 2v0" /><path d="M14 10V4a2 2 0 0 0-2-2v0a2 2 0 0 0-2 2v2" /><path d="M10 10.5V6a2 2 0 0 0-2-2v0a2 2 0 0 0-2 2v8" /><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15" /></svg> }
function Users({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87" /><path d="M16 3.13a4 4 0 0 1 0 7.75" /></svg> }
function Zap({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" /></svg> }
function Droplet({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z" /></svg> }
function Smile({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10" /><path d="M8 14s1.5 2 4 2 4-2 4-2" /><line x1="9" y1="9" x2="9.01" y2="9" /><line x1="15" y1="9" x2="15.01" y2="9" /></svg> }
function Fist({ size }: { size: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M18 10V5a2 2 0 0 0-2-2v0a2 2 0 0 0-2 2v2" /><path d="M14 10V3a2 2 0 0 0-2-2v0a2 2 0 0 0-2 2v2" /><path d="M10 10.5V3a2 2 0 0 0-2-2v0a2 2 0 0 0-2 2v5" /><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15" /></svg> }


function CustomWorkout() {
    const location = useLocation();
    const navigate = useNavigate();

    const resetFormState = () => {
        setSelectedPreset(null);
        setStyleCategory('endurance');
        setSelectedStructure(null);
        setIntensity(5);
        setDuration(45);
        setCustomInstructions('');
        setSelectedEquipment(ALL_EQUIPMENT);
        setNumberOfAthletes(1);
        setBaseWorkoutContext(undefined);
        setPageTitle('Custom');
        setPageSubtitle('Workout');
        setIsPreviewMode(false);
        setWorkout({ data: null, isLoading: false, error: null });
        setWorkoutHistory([]);
        setActiveMobilePanel('workout');
    };



    // --- State ---
    // Mobile panel state: 'workout' | 'timer' | 'chat'
    const [activeMobilePanel, setActiveMobilePanel] = useState<'workout' | 'timer' | 'chat'>('workout');

    const [selectedPreset, setSelectedPreset] = useState<string | null>(null);
    const [styleCategory, setStyleCategory] = useState<'endurance' | 'strength'>('endurance');
    const [selectedStructure, setSelectedStructure] = useState<TimerType | null>(null);
    const [intensity, setIntensity] = useState(5);
    const [duration, setDuration] = useState(45);
    const [customInstructions, setCustomInstructions] = useState('');
    const [selectedEquipment, setSelectedEquipment] = useState<string[]>(ALL_EQUIPMENT);
    const [numberOfAthletes, setNumberOfAthletes] = useState(1);
    const [baseWorkoutContext, setBaseWorkoutContext] = useState<string | undefined>(undefined);

    // Dynamic Heading State
    const [pageTitle, setPageTitle] = useState('Custom');
    const [pageSubtitle, setPageSubtitle] = useState('Workout');

    const [isPreviewMode, setIsPreviewMode] = useState(false);

    const [workout, setWorkout] = useState<WorkoutState>({
        data: null,
        isLoading: false,
        error: null
    });
    const [streamingPreview, setStreamingPreview] = useState<WorkoutStreamPartial | null>(null);

    const [isFeedbackOpen, setIsFeedbackOpen] = useState(false);
    const [feedbackPrefill, setFeedbackPrefill] = useState('');
    const { userProfile, setUserProfile } = useAuth();
    const { config } = useConfig();
    const showFeedback = config?.showLandingPage === true;
    const userUsage = userProfile?.usage ?? null;
    // Weekly quota UI only applies when the deployment enforces rate limits
    // and the current tier actually has a finite limit.
    const quotaActive = !!config?.enableRateLimits && !!userUsage && userUsage.limit !== -1;
    const [isSharing, setIsSharing] = useState(false);
    const [shareUrl, setShareUrl] = useState<string | null>(null);

    // Regeneration state
    // regenerationCount: how many times the user has regenerated in this session (0, 1, or 2)
    // sessionId: UUID grouping the initial generation + its re-rolls
    // generationSnapshot: frozen copy of form params captured at generation time
    const [regenerationCount, setRegenerationCount] = useState(0);
    const [sessionId, setSessionId] = useState<string>('');
    const [generationSnapshot, setGenerationSnapshot] = useState<GenerationSnapshot | null>(null);
    const [isRegenerating, setIsRegenerating] = useState(false);
    const [showRegenConfirm, setShowRegenConfirm] = useState(false);
    const [workoutHistory, setWorkoutHistory] = useState<string[]>([]);

    // Handle AI Augmentation
    const handleAugmentWorkout = async () => {
        if (!workout.data) return;

        const baseWorkout = workout.data;
        setWorkout(prev => ({ ...prev, isLoading: true, error: null }));
        setIsPreviewMode(false);

        try {
            const augmentedData = await generateWorkout(
                null, // No preset
                baseWorkout.timerConfig.type,
                5, // Default intensity
                "", // No custom instructions
                [], // Default equipment
                baseWorkout.timerConfig.durationMinutes || 60,
                baseWorkout.markdownContent, // Pass the base workout content
                numberOfAthletes // Pass current number of athletes to maintain context
            );

            // Preserve the original title and ensure timer config matches
            augmentedData.title = baseWorkout.title;
            augmentedData.timerConfig = baseWorkout.timerConfig;

            setWorkout({ data: augmentedData, isLoading: false, error: null });
        } catch (err) {
            console.error("Augmentation failed:", err);
            // Fallback to the original workout if augmentation fails
            setWorkout({
                data: baseWorkout,
                isLoading: false,
                error: null
            });
            setAugmentError("AI Augmentation failed. You can still perform the workout as is.");
            setTimeout(() => setAugmentError(null), 5000);
        }
    };

    const handleShareWorkout = async () => {
        if (!workout.data) return;
        setIsSharing(true);
        try {
            const result = await shareWorkout(workout.data);
            // PUBLIC_BASE_URL may make the backend return an absolute URL; a
            // relative /shared/{id} is resolved against the running instance.
            const url = new URL(result.shareUrl, window.location.origin).toString();
            setShareUrl(url);
            await navigator.clipboard.writeText(url);
        } catch (err) {
            console.error('Share failed:', err);
        } finally {
            setIsSharing(false);
        }
    };

    // Handle incoming workout or initial values
    useEffect(() => {
        if (!location.state) {
            resetFormState();
            return;
        }

        // 1. Existing Generated Workout (Preview Mode)
        if (location.state?.workout) {
            const baseWorkout = location.state.workout as GeneratedWorkout;
            setWorkout({ data: baseWorkout, isLoading: false, error: null });
            setIsPreviewMode(true);
            window.scrollTo(0, 0);
        } else {
            setWorkout({ data: null, isLoading: false, error: null });
            setIsPreviewMode(false);
        }

        setSelectedPreset(null);
        setStyleCategory('endurance');
        setSelectedStructure(null);
        setIntensity(5);
        setDuration(45);
        setCustomInstructions('');
        setSelectedEquipment(ALL_EQUIPMENT);
        setNumberOfAthletes(1);
        setBaseWorkoutContext(undefined);
        setPageTitle('Custom');
        setPageSubtitle('Workout');

        // 2. Initial Form Values (e.g. from Skills page)
        if (location.state?.initialValues) {
            const values = location.state.initialValues;
            if (values.customInstructions) setCustomInstructions(values.customInstructions);
            if (values.structure) setSelectedStructure(values.structure);
            if (values.intensity) setIntensity(values.intensity);
            if (values.duration) setDuration(values.duration);
            if (values.numberOfAthletes) setNumberOfAthletes(values.numberOfAthletes);
            if (values.baseWorkout) setBaseWorkoutContext(values.baseWorkout);
        }

        // 3. Dynamic Titles
        if (location.state?.pageTitle) setPageTitle(location.state.pageTitle);
        if (location.state?.pageSubtitle) setPageSubtitle(location.state.pageSubtitle);

        // Handle incoming coach mode override if passed
        if (location.state?.coachMode) {
            // Maybe auto-expand options? For now just ensuring accessible
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps -- state belongs to the navigation identified by location.key
    }, [location.key]);

    // Save Modal State
    const [isSaveModalOpen, setIsSaveModalOpen] = useState(false);
    const [saveTitle, setSaveTitle] = useState('');
    const [isSaving, setIsSaving] = useState(false);

    // Completion Modal State
    const [isCompletionModalOpen, setIsCompletionModalOpen] = useState(false);
    const [augmentError, setAugmentError] = useState<string | null>(null);
    const [saveError, setSaveError] = useState<string | null>(null);
    const [completeError, setCompleteError] = useState<string | null>(null);

    // --- Handlers ---

    // Switch from Preview to Form for Enhancement
    const handleConfigureEnhancement = () => {
        if (!workout.data) return;

        // 1. Populate Form State
        setBaseWorkoutContext(workout.data.markdownContent);
        setCustomInstructions(`Benchmark - ${workout.data.title}. Focus: ${workout.data.coachNotes || 'Complete as prescribed.'}`);
        setSelectedStructure(workout.data.timerConfig.type);
        setDuration(workout.data.timerConfig.durationMinutes || 60);
        // Keep current numberOfAthletes as is (it might have been adjusted in preview)

        // 2. Reset View to Form
        setWorkout({ data: null, isLoading: false, error: null });
        setIsPreviewMode(false);

        // 3. Update Title Context
        setPageTitle('Enhance');
        setPageSubtitle('Benchmark');

        // Scroll to top
        window.scrollTo(0, 0);
    };

    const handleGenerate = async () => {
        setWorkout({ data: null, isLoading: true, error: null });
        setStreamingPreview(null);

        // Snapshot the current form params and reset regeneration state for this new session
        const newSessionId = crypto.randomUUID();
        const snapshot: GenerationSnapshot = {
            preset: selectedPreset,
            structure: selectedStructure,
            intensity,
            customInstructions,
            equipment: selectedEquipment,
            duration,
            baseWorkout: baseWorkoutContext,
            numberOfAthletes,
        };
        setSessionId(newSessionId);
        setGenerationSnapshot(snapshot);
        setRegenerationCount(0);
        setWorkoutHistory([]);

        try {
            const data = await generateWorkoutStream(
                selectedPreset, // Send preset ID, backend will look up focusMovements
                selectedStructure,
                intensity,
                customInstructions,
                selectedEquipment,
                duration,
                baseWorkoutContext, // Pass base workout context if present
                numberOfAthletes,
                (partial) => setStreamingPreview(partial)
            );

            // If enhancing, restore title
            if (baseWorkoutContext && location.state?.workout?.title) {
                data.title = location.state.workout.title + " (Custom)";
            }

            setStreamingPreview(null);
            setWorkout({ data, isLoading: false, error: null });
            // Accumulate workout history for diversity context on regeneration
            setWorkoutHistory([data.markdownContent]);
            setUserProfile(prev => prev?.usage ? { ...prev, usage: { ...prev.usage, count: prev.usage.count + 1 } } : prev);
        } catch (err) {
            setStreamingPreview(null);
            const message = err instanceof WorkoutApiError ? err.message : 'Failed to generate workout. Please try again.';
            const errorCode = err instanceof WorkoutApiError ? err.errorCode : 'internal_error';
            setWorkout({
                data: null,
                isLoading: false,
                error: message,
                errorCode,
                errorAt: new Date().toISOString(),
            });
        }
    };

    /**
     * Kick off a regeneration using the frozen snapshot.
     * Called either directly (1st regen) or after the confirmation dialog (2nd regen).
     */
    const handleRegenerate = async () => {
        if (!generationSnapshot) return;
        setShowRegenConfirm(false);
        setIsRegenerating(true);
        setWorkout(prev => ({ ...prev, isLoading: true, error: null }));

        // Enrich the snapshot with the full workout history so Gemini
        // can produce a genuinely different result on re-roll.
        const snapshotWithPrevious: GenerationSnapshot = {
            ...generationSnapshot,
            previousWorkouts: workoutHistory,
        };

        try {
            const data = await regenerateWorkout(sessionId, snapshotWithPrevious);
            const nextCount = regenerationCount + 1;
            setRegenerationCount(nextCount);
            setWorkout({ data, isLoading: false, error: null });
            // Accumulate workout history for next regen
            setWorkoutHistory(prev => [...prev, data.markdownContent]);
            // 2nd regen consumed a quota slot
            if (nextCount === 2) {
                setUserProfile(prev => prev?.usage ? { ...prev, usage: { ...prev.usage, count: prev.usage.count + 1 } } : prev);
            }
        } catch (err) {
            const message = err instanceof WorkoutApiError ? err.message : 'Failed to regenerate workout. Please try again.';
            const errorCode = err instanceof WorkoutApiError ? err.errorCode : 'internal_error';
            setWorkout(prev => ({
                ...prev,
                isLoading: false,
                error: message,
                errorCode,
                errorAt: new Date().toISOString(),
            }));
        } finally {
            setIsRegenerating(false);
        }
    };

    /**
     * Handle the Regenerate button click.
     * 1st click → run immediately (free).
     * 2nd click → show quota confirmation dialog first.
     */
    const handleRegenerateClick = () => {
        if (regenerationCount === 0 || !quotaActive) {
            // Free regeneration (or quota enforcement disabled).
            handleRegenerate();
        } else {
            // 2nd regeneration costs a quota slot — confirm first
            setShowRegenConfirm(true);
        }
    };

    // ...

    <Button
        onClick={handleConfigureEnhancement}
        variant="outline"
        className="flex-1 border-cp-yellow text-cp-yellow hover:bg-cp-yellow/10"
    >
        <Sparkles size={20} className="mr-2" />
        Enhance with AI
    </Button>

    const handleUpdateWorkout = (newData: GeneratedWorkout) => {
        setWorkout(prev => ({
            ...prev,
            data: prev.data ? { ...prev.data, ...newData } : newData,
        }));
    };

    const handleOpenSaveModal = () => {
        if (workout.data) {
            setSaveTitle(workout.data.title);
            setIsSaveModalOpen(true);
        }
    };

    const handleSaveWorkout = async () => {
        if (!workout.data || !saveTitle.trim()) return;

        setIsSaving(true);
        try {
            const workoutToSave = { ...workout.data, title: saveTitle };
            await saveWorkout(workoutToSave);
            setIsSaveModalOpen(false);
            // Redirect to history
            navigate('/app/history');
        } catch (error) {
            setSaveError('Failed to save workout.');
        } finally {
            setIsSaving(false);
        }
    };

    const handleCompleteWorkout = async ({ score, rating }: { score: string; rating: number }) => {
        if (!workout.data) return;

        setIsSaving(true);
        try {
            const workoutToSave = {
                ...workout.data,
                title: workout.data.title || `Workout ${new Date().toLocaleDateString()}`, // Ensure title exists
                completed: true,
                completedAt: new Date().toISOString(),
                score,
                rating
            };
            await saveWorkout(workoutToSave);
            setIsCompletionModalOpen(false);
            // Navigate to history instead of setting view
            navigate('/app/history');
        } catch (error) {
            console.error(error);
            setCompleteError('Failed to save completed workout.');
        } finally {
            setIsSaving(false);
        }
    };

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    // --- Renders ---

    // 1. Hero / Landing State
    if (!workout.data && !workout.isLoading) {
        const isPreConfigured = !!baseWorkoutContext || pageTitle.includes('Skills') || pageTitle.includes('Mobility') || pageTitle.includes('Recovery') || pageTitle.includes('Enhance');

        return (
            <>
            <div className="min-h-screen bg-black text-zinc-100 font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
                <Navbar onLogout={handleLogout} />
                <div className="max-w-7xl mx-auto px-4 md:px-6">

                    {/* Header Content */}
                    <header className="mb-12 relative">

                        <h1 className="text-3xl md:text-5xl font-black tracking-tighter mb-2 text-white uppercase italic">
                            {pageTitle} <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">{pageSubtitle}</span>
                        </h1>
                        <p className="text-zinc-400 text-lg leading-relaxed">
                            Generate elite-level functional fitness workouts tailored to your goals, equipment, and recovery state.
                        </p>
                    </header>

                    {/* Error Banner */}
                    {workout.error && (
                        <div className="mb-8 p-4 bg-red-500/10 border border-red-500/30 rounded-xl flex items-start gap-3">
                            <AlertCircle className="text-red-400 shrink-0 mt-0.5" size={18} />
                            <div className="flex-1 min-w-0">
                                <div className="flex items-center gap-2 flex-wrap">
                                    <p className="text-red-400 font-semibold text-sm">Generation failed</p>
                                    {workout.errorCode && (
                                        <span className="text-[10px] font-mono bg-red-500/20 text-red-400 px-1.5 py-0.5 rounded">
                                            {workout.errorCode}
                                        </span>
                                    )}
                                </div>
                                <p className="text-red-300/70 text-sm mt-0.5">{workout.error}</p>
                                <div className="mt-2 flex items-center gap-4">
                                    {showFeedback && (
                                        <button
                                            onClick={() => {
                                                setFeedbackPrefill(`[${workout.errorAt ?? new Date().toISOString()}] error_code: ${workout.errorCode ?? 'unknown'}\nMessage: ${workout.error}\n\nWhat I was doing:\n`);
                                                setIsFeedbackOpen(true);
                                            }}
                                            className="text-xs text-red-400/70 hover:text-red-400 underline underline-offset-2 transition-colors"
                                        >
                                            Report this error
                                        </button>
                                    )}
                                    <button
                                        onClick={handleGenerate}
                                        className="text-xs text-cp-yellow/70 hover:text-cp-yellow underline underline-offset-2 transition-colors"
                                    >
                                        Try Again
                                    </button>
                                </div>
                            </div>
                            <button
                                onClick={() => setWorkout(prev => ({ ...prev, error: null, errorCode: null }))}
                                className="text-red-400/60 hover:text-red-400 transition-colors shrink-0"
                            >
                                <X size={16} />
                            </button>
                        </div>
                    )}

                    {/* Main Form */}
                    <div className="space-y-10">




                        {/* Section 1: Focus */}
                        {!isPreConfigured && (
                            <section>
                                <div className="flex items-center justify-between mb-6">
                                    <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide flex items-center gap-3">
                                        <Dumbbell className="text-cp-yellow" size={24} />
                                        Training Focus
                                    </h2>
                                    {/* Style Toggle */}
                                    <div className="flex bg-zinc-900 p-1 rounded-xl border border-zinc-800">
                                        <button
                                            onClick={() => { setStyleCategory('endurance'); setSelectedPreset(null); }}
                                            className={`px-4 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all ${styleCategory === 'endurance'
                                                ? 'bg-cp-yellow text-black'
                                                : 'text-zinc-500 hover:text-white'
                                                }`}
                                        >
                                            Endurance
                                        </button>
                                        <button
                                            onClick={() => { setStyleCategory('strength'); setSelectedPreset(null); }}
                                            className={`px-4 py-1.5 rounded-lg text-xs font-bold uppercase tracking-wider transition-all ${styleCategory === 'strength'
                                                ? 'bg-cp-yellow text-black'
                                                : 'text-zinc-500 hover:text-white'
                                                }`}
                                        >
                                            Strength
                                        </button>
                                    </div>
                                </div>
                                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                                    {PRESETS.filter(p => !p.category || p.category === styleCategory).map((preset) => (
                                        <button
                                            key={preset.id}
                                            onClick={() => setSelectedPreset(selectedPreset === preset.id ? null : preset.id)}
                                            className={`group p-4 rounded-2xl border text-left transition-all duration-300 hover:-translate-y-1 ${selectedPreset === preset.id
                                                ? 'bg-cp-yellow text-black border-cp-yellow shadow-lg shadow-yellow-500/20'
                                                : 'bg-zinc-900 border-zinc-800 text-zinc-400 hover:border-cp-yellow/50'
                                                }`}
                                        >
                                            <div className={`w-10 h-10 rounded-lg flex items-center justify-center mb-3 transition-colors ${selectedPreset === preset.id
                                                ? 'bg-black text-cp-yellow'
                                                : 'bg-zinc-800 text-white group-hover:bg-cp-yellow group-hover:text-black'
                                                }`}>
                                                {preset.icon}
                                            </div>
                                            <div className="font-bold text-sm mb-1">{preset.label}</div>
                                            <div className={`text-[10px] leading-tight ${selectedPreset === preset.id ? 'text-black/70' : 'text-zinc-500'}`}>
                                                {preset.description}
                                            </div>
                                        </button>
                                    ))}
                                </div>

                                {/* Session Detail Preview */}
                                {selectedPreset && (
                                    <div className="mt-6 p-5 rounded-2xl bg-zinc-900/50 border border-cp-yellow/20 animate-in fade-in slide-in-from-top-4 duration-500">
                                        <div className="flex items-start gap-4">
                                            <div className="p-3 bg-cp-yellow/10 rounded-xl text-cp-yellow">
                                                {PRESETS.find(p => p.id === selectedPreset)?.icon}
                                            </div>
                                            <div className="flex-1">
                                                <div className="flex items-center justify-between mb-3">
                                                    <h3 className="font-black text-white uppercase tracking-wider text-sm">
                                                        Session Overview: <span className="text-cp-yellow ml-2">{PRESETS.find(p => p.id === selectedPreset)?.label}</span>
                                                    </h3>
                                                </div>
                                                <div className="flex flex-wrap gap-2 mb-4">
                                                    {PRESETS.find(p => p.id === selectedPreset)?.features?.map((feature, idx) => (
                                                        <span key={idx} className="px-3 py-1 bg-black rounded-full text-[10px] font-bold text-zinc-400 border border-zinc-800 flex items-center gap-2">
                                                            <div className="w-1 h-1 bg-cp-yellow rounded-full shadow-[0_0_8px_rgba(250,255,0,0.5)]" />
                                                            {feature}
                                                        </span>
                                                    ))}
                                                </div>
                                                <div className="bg-black/40 rounded-xl p-3 border border-white/5">
                                                    <p className="text-[10px] font-bold text-zinc-500 uppercase tracking-widest mb-2">Example Movements</p>
                                                    <div className="flex flex-wrap gap-x-4 gap-y-1">
                                                        {PRESETS.find(p => p.id === selectedPreset)?.focusMovements?.map((move, idx) => (
                                                            <span key={idx} className="text-[11px] text-zinc-300 flex items-center gap-1.5">
                                                                <CheckCircle className="text-cp-yellow" size={10} />
                                                                {move}
                                                            </span>
                                                        ))}
                                                    </div>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                )}
                            </section>
                        )}

                        {/* Section 2: Structure */}
                        <section>
                            <div className="mb-6">
                                <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide flex items-center gap-3">
                                    <Timer className="text-cp-yellow" size={24} />
                                    Structure
                                </h2>
                            </div>
                            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                                {(['FOR_TIME', 'AMRAP', 'EMOM', 'TABATA'] as TimerType[]).map((type) => (
                                    <button
                                        key={type}
                                        onClick={() => setSelectedStructure(selectedStructure === type ? null : type)}
                                        className={`px-4 py-3 rounded-2xl border font-bold text-sm tracking-wider transition-all duration-300 hover:-translate-y-0.5 ${selectedStructure === type
                                            ? 'bg-zinc-100 text-black border-white'
                                            : 'bg-zinc-900 border-zinc-800 text-zinc-400 hover:border-cp-yellow/50'
                                            }`}
                                    >
                                        {type.replace('_', ' ')}
                                    </button>
                                ))}
                            </div>
                        </section>

                        {/* Section 3: Intensity */}
                        <section>
                            <div className="flex items-center justify-between mb-6">
                                <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide flex items-center gap-3">
                                    <Flame className="text-cp-yellow" size={24} />
                                    Intensity
                                </h2>
                                <span className={`text-2xl font-black ${intensity <= 3 ? 'text-green-500' : intensity <= 7 ? 'text-cp-yellow' : 'text-red-500'
                                    }`}>
                                    {intensity}<span className="text-sm text-zinc-600 font-medium ml-1">/ 10</span>
                                </span>
                            </div>
                            <div className="bg-zinc-900 p-6 rounded-2xl border border-zinc-800">
                                <input
                                    type="range"
                                    min="0"
                                    max="10"
                                    value={intensity}
                                    onChange={(e) => setIntensity(parseInt(e.target.value))}
                                    className="w-full h-2 bg-zinc-800 rounded-lg appearance-none cursor-pointer accent-cp-yellow"
                                />
                                <div className="flex justify-between mt-3 text-xs font-medium text-zinc-500 uppercase tracking-wider">
                                    <span>Recovery</span>
                                    <span>Standard</span>
                                    <span>Performance</span>
                                </div>
                            </div>
                        </section>

                        {/* Section 4: Duration */}
                        <section>
                            <div className="flex items-center justify-between mb-6">
                                <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide flex items-center gap-3">
                                    <Clock className="text-cp-yellow" size={24} />
                                    Duration
                                </h2>
                                <span className="text-2xl font-black text-cp-yellow">
                                    {duration}<span className="text-sm text-zinc-600 font-medium ml-1">MIN</span>
                                </span>
                            </div>
                            <div className="bg-zinc-900 p-6 rounded-2xl border border-zinc-800">
                                <input
                                    type="range"
                                    min="15"
                                    max="60"
                                    step="5"
                                    value={duration}
                                    onChange={(e) => setDuration(parseInt(e.target.value))}
                                    className="w-full h-2 bg-zinc-800 rounded-lg appearance-none cursor-pointer accent-cp-yellow"
                                />
                                <div className="flex justify-between mt-3 text-xs font-medium text-zinc-500 uppercase tracking-wider">
                                    <span>15 Min</span>
                                    <span>30 Min</span>
                                    <span>45 Min</span>
                                    <span>60 Min</span>
                                </div>
                            </div>
                        </section>

                        {/* Section 5: Equipment */}
                        {!isPreConfigured && (
                        <section>
                            <div className="mb-6">
                                <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide flex items-center gap-3">
                                    <Dumbbell className="text-cp-yellow" size={24} />
                                    Equipment
                                </h2>
                            </div>
                            <EquipmentSelector selected={selectedEquipment} onChange={setSelectedEquipment} />
                        </section>
                        )}

                        {/* Section 6: Custom Instructions */}
                        <section>
                            <div className="mb-6">
                                <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide flex items-center gap-3">
                                    <MessageSquare className="text-cp-yellow" size={24} />
                                    Custom Instructions
                                </h2>
                            </div>
                            <textarea
                                value={customInstructions}
                                onChange={(e) => setCustomInstructions(e.target.value)}
                                placeholder="e.g., I have a knee injury, so no lunges. Focus on upper body power."
                                className="w-full bg-zinc-900 border border-zinc-800 rounded-2xl p-4 text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-cp-yellow focus:ring-1 focus:ring-cp-yellow transition-all min-h-[100px]"
                            />
                        </section>

                        {/* Generate Button */}
                        <div className="pt-4 pb-20">
                            {quotaActive && (
                                <p className="text-center text-xs text-zinc-500 mb-3">
                                    {userUsage.count} / {userUsage.limit} sessions used this week
                                    {userUsage.count >= userUsage.limit && (
                                        <span className="ml-2 text-red-400">— limit reached, resets Monday</span>
                                    )}
                                </p>
                            )}
                            <Button
                                onClick={handleGenerate}
                                size="lg"
                                disabled={quotaActive && userUsage.count >= userUsage.limit}
                                className="w-full text-lg font-bold uppercase tracking-widest h-16"
                            >
                                <Sparkles className="mr-2" size={20} />
                                Generate Workout
                                <ChevronRight className="ml-2" size={20} />
                            </Button>
                        </div>

                    </div>
                </div>
            </div>
            {showFeedback && (
                <FeedbackModal
                    isOpen={isFeedbackOpen}
                    onClose={() => setIsFeedbackOpen(false)}
                    prefillMessage={feedbackPrefill}
                />
            )}
            </>
        );
    }

    // 2. Loading State (renders the same 3-column dashboard shell to avoid layout jumps)
    if (workout.isLoading) {
        return (
            <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24">
                <Navbar onLogout={handleLogout} />
                <main className="max-w-7xl mx-auto p-4 lg:p-8 grid lg:grid-cols-3 gap-8 items-start">
                    {/* Left Column: Streaming Header + Workout Plan */}
                    <div className="lg:col-span-2 space-y-6">
                        <div className="bg-zinc-900 rounded-2xl border border-zinc-800 p-6 lg:p-8">
                            <div className="flex items-center gap-2 text-cp-yellow text-xs font-bold uppercase tracking-widest mb-3">
                                <Sparkles size={14} className="animate-pulse" />
                                <span>Designing Your Session...</span>
                            </div>
                            {streamingPreview?.title ? (
                                <h1 className="text-3xl md:text-4xl font-black text-white mb-3 uppercase italic tracking-tighter">
                                    {streamingPreview.title}
                                </h1>
                            ) : (
                                <div className="h-9 w-2/3 bg-zinc-800 rounded-lg animate-pulse mb-4" />
                            )}
                            <div className="flex gap-3 mb-6">
                                <div className="h-7 w-20 bg-zinc-800 rounded animate-pulse" />
                                <div className="h-7 w-16 bg-zinc-800 rounded animate-pulse" />
                            </div>
                            <div className="grid grid-cols-3 gap-2">
                                <div className="h-10 md:h-12 bg-zinc-800/70 rounded-xl animate-pulse" />
                                <div className="h-10 md:h-12 bg-zinc-800/70 rounded-xl animate-pulse" />
                                <div className="h-10 md:h-12 bg-zinc-800/70 rounded-xl animate-pulse" />
                            </div>
                        </div>

                        <div className="bg-zinc-900/50 rounded-2xl border border-zinc-800/50 p-6 lg:p-8">
                            {streamingPreview?.markdownContent ? (
                                <div className="prose prose-invert max-w-none">
                                    <MarkdownRenderer content={streamingPreview.markdownContent} />
                                </div>
                            ) : (
                                <div className="space-y-4 animate-pulse">
                                    <p className="text-sm text-zinc-500">Analyzing recovery state and equipment...</p>
                                    <div className="h-5 w-40 bg-zinc-800 rounded" />
                                    <div className="h-4 w-full bg-zinc-800/70 rounded" />
                                    <div className="h-4 w-5/6 bg-zinc-800/70 rounded" />
                                    <div className="h-4 w-4/6 bg-zinc-800/70 rounded" />
                                </div>
                            )}
                        </div>
                    </div>

                    {/* Right Column: Timer + Coach H placeholders (aligned with left column) */}
                    <div className="hidden lg:block lg:col-span-1 space-y-6 lg:sticky lg:top-24">
                        <div className="bg-zinc-900 rounded-2xl border border-zinc-800 p-6 flex flex-col items-center justify-center shadow-2xl">
                            <span className="px-2 py-0.5 rounded text-xs font-bold uppercase tracking-wider bg-zinc-800 text-zinc-500 mb-4">
                                {selectedStructure || 'TIMER'}
                            </span>
                            <div className="text-7xl font-black font-mono tabular-nums tracking-tight text-zinc-700 mb-2">
                                00:00
                            </div>
                            <div className="text-xs font-bold tracking-[0.2em] uppercase text-zinc-600 mb-6">
                                PREPARING TIMER
                            </div>
                            <div className="w-20 h-20 rounded-full bg-zinc-800/80 animate-pulse" />
                        </div>

                        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl overflow-hidden flex flex-col h-[500px] md:h-[750px] shadow-xl">
                            <div className="bg-zinc-800/50 p-4 border-b border-zinc-800 flex items-center gap-3">
                                <div className="w-9 h-9 rounded-lg bg-cp-yellow/10 animate-pulse" />
                                <div className="space-y-1.5">
                                    <div className="h-3.5 w-20 bg-zinc-800 rounded animate-pulse" />
                                    <div className="h-2.5 w-14 bg-zinc-800/70 rounded animate-pulse" />
                                </div>
                            </div>
                            <div className="flex-1 p-4 space-y-3 bg-zinc-950/50 animate-pulse">
                                <div className="h-16 w-4/5 bg-zinc-900 border border-zinc-800 rounded-2xl" />
                                <p className="text-xs text-zinc-600 pl-1">Preparing coaching notes...</p>
                            </div>
                        </div>
                    </div>
                </main>
            </div>
        );
    }

    // 3. Error State
    if (workout.error) {
        return (
            <div className="min-h-screen bg-cp-dark flex flex-col items-center justify-center p-6 text-center">
                <div className="w-16 h-16 bg-red-500/10 rounded-full flex items-center justify-center text-red-500 mb-6">
                    <AlertCircle size={32} />
                </div>
                <h2 className="text-2xl font-bold text-white mb-2">Generation Failed</h2>
                <div className="flex items-center justify-center gap-2 mb-2">
                    {workout.errorCode && (
                        <span className="text-[10px] font-mono bg-red-500/20 text-red-400 px-1.5 py-0.5 rounded">
                            {workout.errorCode}
                        </span>
                    )}
                </div>
                <p className="text-zinc-400 mb-4 max-w-md">{workout.error}</p>
                {showFeedback && (
                    <button
                        onClick={() => {
                            setFeedbackPrefill(`Error code: ${workout.errorCode ?? 'unknown'}\n\n${workout.error}`);
                            setIsFeedbackOpen(true);
                        }}
                        className="text-sm text-zinc-500 hover:text-zinc-300 underline underline-offset-2 transition-colors mb-8"
                    >
                        Report this error
                    </button>
                )}
                <Button onClick={() => setWorkout({ data: null, isLoading: false, error: null, errorCode: null })}>
                    Try Again
                </Button>
                {showFeedback && (
                    <FeedbackModal
                        isOpen={isFeedbackOpen}
                        onClose={() => setIsFeedbackOpen(false)}
                        prefillMessage={feedbackPrefill}
                    />
                )}
            </div>
        );
    }

    // 4. Result State (Dashboard)
    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24">
            {/* Header */}
            <Navbar onLogout={handleLogout} />

            <main className="max-w-7xl mx-auto p-4 lg:p-8 grid lg:grid-cols-3 gap-8 items-start">

                {/* Left Column: Content (Plan) */}
                <div className="lg:col-span-2 space-y-6">

                    {/* Header Card: Title, Tags, Actions */}
                    <div className="bg-zinc-900 rounded-2xl border border-zinc-800 p-6 lg:p-8">
                        <div className="mb-6">
                            {isPreviewMode && (
                                <div className="mb-4 p-3 bg-cp-yellow/10 border border-cp-yellow/30 rounded-lg flex items-start gap-3">
                                    <AlertCircle className="text-cp-yellow shrink-0 mt-0.5" size={18} />
                                    <div>
                                        <p className="text-sm text-cp-yellow font-bold">Preview Mode</p>
                                        <p className="text-xs text-zinc-400 mt-1">
                                            Preview — start as-is or customise and regenerate with AI.
                                        </p>

                                    </div>
                                </div>
                            )}
                            {augmentError && (
                                <div className="mb-4 p-3 bg-red-500/10 border border-red-500/20 rounded-lg flex items-center gap-2">
                                    <AlertCircle className="text-red-400 shrink-0" size={16} />
                                    <p className="text-red-400 text-sm flex-1">{augmentError}</p>
                                    <button onClick={() => setAugmentError(null)} className="text-red-400/60 hover:text-red-400 transition-colors">
                                        <X size={14} />
                                    </button>
                                </div>
                            )}
                            <h1 className="text-3xl md:text-4xl font-black text-white mb-3 uppercase italic tracking-tighter">
                                {workout.data!.title}
                            </h1>
                            <div className="flex gap-3 text-sm font-medium text-zinc-400">
                                <span className="bg-zinc-800 px-2 py-1 rounded text-zinc-300">
                                    {workout.data!.timerConfig.type}
                                </span>
                                {workout.data!.timerConfig.durationMinutes && (
                                    <span className="bg-zinc-800 px-2 py-1 rounded text-zinc-300">
                                        {workout.data!.timerConfig.durationMinutes} MIN
                                    </span>
                                )}
                            </div>
                        </div>

                        {/* Action Bar */}
                        <div className="flex flex-col gap-2">
                        <div className="flex flex-row gap-2">
                            {isPreviewMode ? (
                                <>
                                    <Button
                                        onClick={() => setIsPreviewMode(false)}
                                        className="flex-1 bg-cp-yellow text-black hover:bg-yellow-400 border-none font-bold uppercase tracking-wider text-xs md:text-sm h-10 md:h-12"
                                    >
                                        <Timer size={16} className="mr-1.5 md:mr-2" />
                                        Start
                                    </Button>
                                    <Button
                                        onClick={handleAugmentWorkout}
                                        variant="outline"
                                        className="flex-1 border-cp-yellow text-cp-yellow hover:bg-cp-yellow/10 text-xs md:text-sm h-10 md:h-12"
                                    >
                                        <Sparkles size={16} className="mr-1.5 md:mr-2" />
                                        Customise for me
                                    </Button>
                                    <Button
                                        onClick={handleShareWorkout}
                                        variant="outline"
                                        disabled={isSharing}
                                        className="border-zinc-600 text-zinc-300 hover:bg-zinc-700 text-xs md:text-sm h-10 md:h-12 px-3"
                                    >
                                        <Share2 size={16} className="mr-1.5 md:mr-2" />
                                        {isSharing ? '...' : 'Share'}
                                    </Button>
                                </>
                            ) : (
                                <>
                                    {/* Regenerate button — hidden for benchmarks */}
                                    {/* Benchmarks are standardized workouts for comparison and should not be regenerated. */}
                                    {/* Identified by: pageTitle === 'Benchmark' (direct start) OR pageSubtitle === 'Benchmark' (after customization) */}
                                    {regenerationCount < 2 && pageTitle !== 'Benchmark' && pageSubtitle !== 'Benchmark' && (
                                        <Button
                                            onClick={handleRegenerateClick}
                                            variant="outline"
                                            disabled={isRegenerating}
                                            className="flex-1 border-cp-yellow text-cp-yellow hover:bg-cp-yellow/10 text-xs md:text-sm h-10 md:h-12"
                                        >
                                            <RefreshCw size={16} className="mr-1.5 md:mr-2" />
                                            Regenerate ({2 - regenerationCount})
                                        </Button>
                                    )}
                                    <Button
                                        onClick={() => setIsCompletionModalOpen(true)}
                                        className="flex-1 bg-green-600 hover:bg-green-700 text-white border-none text-xs md:text-sm h-10 md:h-12"
                                    >
                                        <CheckCircle size={16} className="mr-1.5 md:mr-2" />
                                        Complete
                                    </Button>
                                    <Button
                                        onClick={handleOpenSaveModal}
                                        variant="outline"
                                        className="flex-1 text-xs md:text-sm h-10 md:h-12"
                                    >
                                        <Save size={16} className="mr-1.5 md:mr-2" />
                                        Save
                                    </Button>
                                </>
                            )}
                        </div>
                        {shareUrl && (
                            <div className="flex items-center gap-2 bg-zinc-800/80 border border-zinc-700 rounded-lg px-3 py-2 text-sm text-zinc-300">
                                <span className="flex-1 truncate text-xs">{shareUrl}</span>
                                <button
                                    onClick={() => navigator.clipboard.writeText(shareUrl)}
                                    className="shrink-0 text-zinc-400 hover:text-white transition-colors"
                                    title="Copy link"
                                >
                                    <Copy size={14} />
                                </button>
                                <button
                                    onClick={() => setShareUrl(null)}
                                    className="shrink-0 text-zinc-500 hover:text-white transition-colors"
                                >
                                    <X size={14} />
                                </button>
                            </div>
                        )}
                        </div>
                    </div>

                    {/* Markdown Content (hidden on small screens - shown in mobile panel) */}
                    <div className="hidden lg:block prose prose-invert max-w-none bg-zinc-900/50 rounded-2xl border border-zinc-800/50 p-6 lg:p-8">
                        <MarkdownRenderer content={workout.data!.markdownContent} />
                    </div>
                </div>

                {/* Right Column: Tools (Timer & Chat) */}
                <div className="lg:col-span-1 lg:sticky lg:top-24">
                    {/* Mobile segmented control - visible only on small screens */}
                    <div className="block lg:hidden">
                        <div className="mb-4">
                            <SegmentedControl
                                options={[
                                    { key: 'workout', label: 'Workout' },
                                    { key: 'timer', label: 'Timer' },
                                    { key: 'chat', label: 'Chat' },
                                ]}
                                value={activeMobilePanel}
                                onChange={(k) => setActiveMobilePanel(k as 'workout' | 'timer' | 'chat')}
                                className="w-full"
                            />
                        </div>

                        {/* Mobile panels: show only selected one */}
                        {activeMobilePanel === 'workout' && (
                            <div className="bg-zinc-900 rounded-2xl border border-zinc-800 p-4">
                                <div className="prose prose-invert max-w-none">
                                    <MarkdownRenderer content={workout.data!.markdownContent} />
                                </div>
                            </div>
                        )}

                        {activeMobilePanel === 'timer' && (
                            <div className="bg-zinc-900 rounded-2xl border border-zinc-800 overflow-hidden shadow-2xl">
                                <WorkoutTimer config={workout.data!.timerConfig} />
                            </div>
                        )}

                        {activeMobilePanel === 'chat' && (
                            <div className="mt-6">
                                {isPreviewMode ? (
                                    <div className="bg-zinc-900 rounded-2xl border border-zinc-800 p-6 text-center">
                                        <div className="w-12 h-12 bg-zinc-800 rounded-full flex items-center justify-center mx-auto mb-4 text-zinc-600">
                                            <MessageSquare size={24} />
                                        </div>
                                        <h3 className="text-white font-bold mb-2">AI Coach</h3>
                                        <p className="text-zinc-500 text-sm">
                                            Enhance the workout to unlock AI coaching, strategy tips, and Q&A.
                                        </p>
                                    </div>
                                ) : (
                                    <WorkoutChat
                                        key={workout.data?.id || sessionId || 'temp'}
                                        workoutData={workout.data!}
                                        chatKey={workout.data?.id ? `chat:${workout.data.id}` : `chat:temp:${sessionId || 'temp'}`}
                                        onUpdateWorkout={handleUpdateWorkout}
                                    />
                                )}
                            </div>
                        )}
                    </div>

                    {/* Desktop: show Timer + Chat in right column as before */}
                    <div className="hidden lg:block space-y-6">
                        <div className="bg-zinc-900 rounded-2xl border border-zinc-800 overflow-hidden shadow-2xl">
                            <WorkoutTimer config={workout.data!.timerConfig} />
                        </div>

                        {isPreviewMode ? (
                            <div className="bg-zinc-900 rounded-2xl border border-zinc-800 p-6 text-center">
                                <div className="w-12 h-12 bg-zinc-800 rounded-full flex items-center justify-center mx-auto mb-4 text-zinc-600">
                                    <MessageSquare size={24} />
                                </div>
                                <h3 className="text-white font-bold mb-2">AI Coach</h3>
                                <p className="text-zinc-500 text-sm">
                                    Enhance the workout to unlock AI coaching, strategy tips, and Q&A.
                                </p>
                            </div>
                        ) : (
                            <WorkoutChat
                                key={workout.data?.id || sessionId || 'temp'}
                                workoutData={workout.data!}
                                chatKey={workout.data?.id ? `chat:${workout.data.id}` : `chat:temp:${sessionId || 'temp'}`}
                                onUpdateWorkout={handleUpdateWorkout}
                            />
                        )}
                    </div>
                </div>

            </main>

            {/* Save Modal */}
            {
                isSaveModalOpen && (
                    <div className="fixed inset-0 bg-black/80 backdrop-blur-sm z-[100] flex items-center justify-center p-4">
                        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 w-full max-w-md shadow-2xl">
                            <div className="flex justify-between items-center mb-6">
                                <h3 className="text-xl font-bold text-white">Save Workout</h3>
                                <button onClick={() => setIsSaveModalOpen(false)} className="text-zinc-400 hover:text-white">
                                    <X size={24} />
                                </button>
                            </div>

                            <div className="mb-6">
                                <label className="block text-sm font-medium text-zinc-400 mb-2">Workout Title</label>
                                <input
                                    type="text"
                                    value={saveTitle}
                                    onChange={(e) => setSaveTitle(e.target.value)}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-xl px-4 py-3 text-white focus:outline-none focus:border-cp-yellow focus:ring-1 focus:ring-cp-yellow"
                                    placeholder="Enter a name for this workout..."
                                    autoFocus
                                />
                            </div>

                            {saveError && (
                                <div className="mb-4 p-3 bg-red-500/10 border border-red-500/20 rounded-lg text-red-400 text-sm">
                                    {saveError}
                                </div>
                            )}

                            <div className="flex gap-3 justify-end">
                                <Button variant="ghost" onClick={() => { setIsSaveModalOpen(false); setSaveError(null); }}>
                                    Cancel
                                </Button>
                                <Button onClick={handleSaveWorkout} disabled={isSaving || !saveTitle.trim()}>
                                    {isSaving ? 'Saving...' : 'Save Workout'}
                                </Button>
                            </div>
                        </div>
                    </div>
                )
            }
            {/* Regenerate quota confirmation (2nd regeneration costs a weekly slot) */}
            <ConfirmationModal
                isOpen={showRegenConfirm}
                onClose={() => setShowRegenConfirm(false)}
                onConfirm={handleRegenerate}
                title="Use a weekly generation?"
                message={
                    <p>
                        This regeneration will use <span className="font-bold text-white">1 of your weekly generations</span>.
                        You won't be able to regenerate this workout again after this.
                    </p>
                }
                confirmText="Regenerate anyway"
                cancelText="Keep this workout"
            />
            {/* Completion Modal */}
            <CompletionModal
                isOpen={isCompletionModalOpen}
                onClose={() => { setIsCompletionModalOpen(false); setCompleteError(null); }}
                onSave={handleCompleteWorkout}
                workoutType={workout.data?.timerConfig.type || 'FOR_TIME'}
                workoutTitle={workout.data?.title || 'Workout'}
                error={completeError}
            />
        </div >
    );
}

export default CustomWorkout;
