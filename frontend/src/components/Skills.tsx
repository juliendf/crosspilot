import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { MOVEMENTS, CATEGORY_LABELS, MovementCategory, Movement } from '../data/movements';
import Navbar from './Navbar';

import { Dumbbell, Zap, Anchor, Target, Activity, ChevronRight, Wind, Waves, Move, HeartPulse, Footprints, ArrowUp, StretchHorizontal, RotateCw } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

const ICON_MAP: Record<string, LucideIcon> = {
    Dumbbell,
    Zap,
    Anchor,
    Target,
    Activity,
    Wind,
    Waves,
    Move,
    HeartPulse,
    Footprints,
    ArrowUp,
    StretchHorizontal,
    RotateCw
};

interface MobilitySession {
    id: string;
    name: string;
    description: string;
    iconName: string;
    prompt: string;
}

const MOBILITY_SESSIONS: MobilitySession[] = [
    {
        id: 'deep_squat',
        name: 'Deep Squat',
        description: 'Unlock your hips and ankles for a better squat depth.',
        iconName: 'ArrowUp',
        prompt: 'Mobility session for a hybrid athlete focused on squat depth. Use timed intervals with transitions — no open-ended holds. Target: hip internal/external rotation (pigeon, 90/90), ankle dorsiflexion (banded ankle drill, wall ankle drill), thoracic extension (foam roller, cat-cow). End with a deep squat hold test.'
    },
    {
        id: 'overhead',
        name: 'Overhead',
        description: 'Improve shoulder range of motion and thoracic extension.',
        iconName: 'RotateCw',
        prompt: 'Mobility session for a hybrid athlete targeting overhead ROM and shoulder health. Use timed intervals with transitions — no open-ended holds. Include: lat stretch with band (timed), wall slides (timed reps), thoracic foam roll (timed per segment), overhead banded distraction. Context: athlete does ski erg and needs shoulder stability for race movements. End with overhead squat or wall angel test.'
    },
    {
        id: 'front_rack',
        name: 'Front Rack',
        description: 'Relieve wrist and elbow pressure for cleans and front squats.',
        iconName: 'StretchHorizontal',
        prompt: 'Mobility session for a hybrid athlete focused on front rack position — wrists, elbows, lats. Use timed intervals with transitions — no open-ended holds. Include: wrist circles (timed), tricep stretch over foam roller (timed), lat band stretch (timed), PNF for forearm/lat (3s contract, 10s stretch). Context: athlete does heavy sandbag carries. End with bodyweight front rack hold test.'
    },
    {
        id: 'posterior_chain',
        name: 'Posterior Chain',
        description: 'Loosen up tight hamstrings and lower back.',
        iconName: 'Activity',
        prompt: 'Mobility session for a hybrid athlete targeting posterior chain recovery. Use timed intervals with transitions — no open-ended holds. Include: supine hamstring stretch (banded, timed), pigeon/figure-4 glute stretch (timed per side), child\'s pose with lat reach (timed), sciatic nerve glide (30s active oscillation). Context: athlete runs 4-8km per session and does heavy sled work. End with forward fold range-of-motion baseline.'
    },
    {
        id: 'runners_relief',
        name: 'Runner\'s Relief',
        description: 'Recovery for hips, calves, and feet after long runs.',
        iconName: 'Footprints',
        prompt: 'Mobility session for a hybrid athlete focused on running recovery — hips, calves, achilles, plantar fascia. Use timed intervals with transitions — no open-ended holds. Include: hip flexor kneeling stretch (timed per side), calf stretch against wall (timed), plantar fascia roll with ball (timed), ankle circles (timed). Context: athlete runs multiple km per session in race simulations. End with single-leg calf raise test each side.'
    },
    {
        id: 'full_body_flow',
        name: 'Full Body Flow',
        description: 'General daily movement practice to feel good.',
        iconName: 'HeartPulse',
        prompt: 'Full body mobility flow for a hybrid athlete — active recovery, not a workout. Use timed intervals with breath resets — no static holds over 20 seconds. Flow through: ankles, knees, hips, spine, shoulders — one joint complex per round with controlled circular/oscillating movement. Cue nasal breathing and 4-count exhales throughout. End with supine diaphragmatic breathing.'
    }
];

const Skills = () => {
    const navigate = useNavigate();
    const [activeTab, setActiveTab] = useState<'technical' | 'mobility'>('technical');
    const [activeCategory, setActiveCategory] = useState<MovementCategory | 'all'>('all');

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const handleMovementClick = (movement: Movement) => {
        const categoryPrompts: Record<MovementCategory, string> = {
            carries: `Technical skill session focused on ${movement.name}. This is technique development, not conditioning. Content: movement prep (grip warm-up, scapular activation, loaded carry posture), then alternating a loaded carry drill and an active rest/reset drill. Include: grip positions and cues, posture faults (forward lean, shrugging), load progression across sets, transition speed practice, and a brief benchmark carry at the end (e.g., max distance in 60s at target race weight).`,

            jumps: `Technical skill session focused on ${movement.name}. Power mechanics — takeoff, landing, and rhythm, not max conditioning. Content: plyometric prep (ankle rolls, banded hip activation, short approach jumps), then alternating a technique drill (standing broad jump, step-down from box) and active recovery (walk back, breathe). Include: triple extension cues, landing mechanics (soft knee, hip hinge), progressions from sub-max to race-pace effort, and a benchmark at the end (max reps, controlled form).`,

            pulls: `Technical skill session focused on ${movement.name}. Mechanics and positioning. Content: posterior chain activation (band pull-throughs, hip hinge practice), then alternating a loaded pull drill at short distance (10-15m) and active recovery (walk back, reset posture). Include: rope grip technique, hip drive vs arm pull distinction, foot placement and lean angle cues, common faults (bent arms initiating, losing posture at fatigue), and a timed benchmark pull at the end.`,

            machines: `Technical skill session focused on ${movement.name}. Technique refinement for hybrid athletes racing on this machine. Content: machine-specific prep (lat activation, hip hinge, breathing practice), then alternating a short technique interval (10 strokes at 75% effort, full attention to mechanics) and active recovery (step off, light stretch). Include: drive sequence cues, damper/drag setting guidance, common faults (early arm pull, incomplete drive, rushed recovery), race-pace stroke rate targets, and a benchmark piece at the end.`,

            pushes: `Technical skill session focused on ${movement.name}. Mechanics — force application and position, not a metcon. Content: leg drive activation and hip prep, then alternating a focused technique drill (short push at moderate load / wall ball at controlled pace) and active recovery. Include: low hip position and shin angle cues (sled push), squat depth and throw release point cues (wall balls), breathing pattern, fatigue management cues for late in a race, and a benchmark at the end.`,

            ground: `Technical skill session focused on ${movement.name}. Movement efficiency — better movement, not harder. Content: mobility prep (hip flexor, thoracic, ankle), then alternating a paced technique drill (10-15 controlled reps) and active recovery. Include: step-down vs jump-down options (burpees), torso position and knee tracking cues (lunges), breathing cadence during high-rep sets, pacing strategy for race volumes, and a benchmark at the end (max reps, form held).`,
        };
        const prompt = categoryPrompts[movement.category];

        navigate('/app/custom', {
            state: {
                initialValues: {
                    customInstructions: prompt,
                    structure: 'EMOM',
                    intensity: 4,
                    duration: 45
                },
                coachMode: true,
                pageTitle: 'Skills Session',
                pageSubtitle: movement.name
            }
        });
    };

    const handleMobilityClick = (session: MobilitySession) => {
        navigate('/app/custom', {
            state: {
                initialValues: {
                    customInstructions: session.prompt,
                    structure: 'EMOM',
                    intensity: 3,
                    duration: 30
                },
                coachMode: true,
                pageTitle: 'Session Mobility',
                pageSubtitle: session.name
            }
        });
    };

    // Filter movements based on active category
    const displayedMovements = activeCategory === 'all'
        ? MOVEMENTS
        : MOVEMENTS.filter(m => m.category === activeCategory);



    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
            <Navbar onLogout={handleLogout} />

            <main className="max-w-7xl mx-auto px-4 md:px-6">
                {/* Hero Section */}
                <header className="mb-12">
                    <h1 className="text-3xl md:text-5xl font-black tracking-tighter mb-2 text-white uppercase italic">
                        Skills <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">& Mobility</span>
                    </h1>
                    <p className="text-zinc-400 text-lg">
                        Master the movements or recover for your next battle. Choose your focus.
                    </p>
                </header>

                {/* Main Tabs */}
                <div className="flex justify-start mb-12">
                    <div className="bg-zinc-900 p-1 rounded-full inline-flex">
                        <button
                            onClick={() => setActiveTab('technical')}
                            className={`px-8 py-3 rounded-full text-sm font-bold uppercase tracking-wider transition-all ${activeTab === 'technical'
                                ? 'bg-zinc-800 text-white shadow-lg'
                                : 'text-zinc-500 hover:text-zinc-300'
                                }`}
                        >
                            Skills
                        </button>
                        <button
                            onClick={() => setActiveTab('mobility')}
                            className={`px-8 py-3 rounded-full text-sm font-bold uppercase tracking-wider transition-all ${activeTab === 'mobility'
                                ? 'bg-cp-yellow text-black shadow-lg'
                                : 'text-zinc-500 hover:text-zinc-300'
                                }`}
                        >
                            Mobility
                        </button>
                    </div>
                </div>

                {activeTab === 'technical' ? (
                    <div className="animate-in fade-in slide-in-from-bottom-4 duration-500">
                        {/* Category Tabs for Technical */}
                        <div className="flex flex-wrap justify-start gap-2 mb-8">
                            <button
                                onClick={() => setActiveCategory('all')}
                                className={`px-4 py-2 rounded-full text-xs font-bold uppercase tracking-wider transition-all ${activeCategory === 'all'
                                    ? 'bg-zinc-100 text-black'
                                    : 'bg-zinc-900 text-zinc-400 hover:bg-zinc-800 hover:text-white'
                                    }`}
                            >
                                All
                            </button>
                            {Object.entries(CATEGORY_LABELS).map(([key, label]) => (
                                <button
                                    key={key}
                                    onClick={() => setActiveCategory(key as MovementCategory)}
                                    className={`px-4 py-2 rounded-full text-xs font-bold uppercase tracking-wider transition-all ${activeCategory === key
                                        ? 'bg-zinc-100 text-black'
                                        : 'bg-zinc-900 text-zinc-400 hover:bg-zinc-800 hover:text-white'
                                        }`}
                                >
                                    {label}
                                </button>
                            ))}
                        </div>

                        {/* Movements Grid */}
                        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                            {displayedMovements.length === 0 && (
                                <p className="text-zinc-500 col-span-full text-center py-12">No movements found.</p>
                            )}
                            {displayedMovements.map((movement) => {
                                const IconComponent = ICON_MAP[movement.iconName];
                                return (
                                    <button
                                        key={movement.id}
                                        onClick={() => handleMovementClick(movement)}
                                        className="group relative overflow-hidden text-left transition-all duration-300 hover:-translate-y-1 bg-zinc-900 border border-zinc-800 hover:border-cp-yellow/50 rounded-2xl p-8 flex flex-col h-full"
                                    >
                                        <div className="relative z-10 flex flex-col h-full">
                                            <div className="flex justify-between items-start mb-6">
                                                <div className="w-14 h-14 rounded-2xl bg-zinc-950 border border-zinc-800 flex items-center justify-center text-white group-hover:bg-cp-yellow group-hover:text-black transition-colors">
                                                    {IconComponent && <IconComponent size={28} />}
                                                </div>
                                                <div className="px-3 py-1 rounded-full text-[10px] font-bold tracking-wider uppercase bg-zinc-950 text-zinc-400 border border-zinc-800">
                                                    {CATEGORY_LABELS[movement.category]}
                                                </div>
                                            </div>

                                            <h3 className="text-2xl font-black text-white uppercase tracking-tight mb-3">
                                                {movement.name}
                                            </h3>

                                            <p className="text-zinc-400 text-base leading-relaxed mb-8 flex-grow">
                                                {movement.description}
                                            </p>

                                            <div className="flex items-center text-cp-yellow font-bold text-sm uppercase tracking-wider group-hover:gap-2 transition-all mt-auto">
                                                Start Workout <ChevronRight size={16} />
                                            </div>
                                        </div>

                                        {/* Background Gradient */}
                                        <div className="absolute inset-0 bg-gradient-to-br from-cp-yellow/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500" />
                                    </button>
                                );
                            })}
                        </div>
                    </div>
                ) : (
                    <div className="animate-in fade-in slide-in-from-bottom-4 duration-500">
                        {/* Mobility Grid */}
                        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                            {MOBILITY_SESSIONS.map((session) => {
                                const IconComponent = ICON_MAP[session.iconName];
                                return (
                                    <button
                                        key={session.id}
                                        onClick={() => handleMobilityClick(session)}
                                        className="group relative overflow-hidden text-left transition-all duration-300 hover:-translate-y-1 bg-zinc-900 border border-zinc-800 hover:border-cp-yellow/50 rounded-2xl p-8 flex flex-col h-full"
                                    >
                                        <div className="relative z-10 flex flex-col h-full">
                                            <div className="mb-6 w-14 h-14 rounded-2xl bg-zinc-950 border border-zinc-800 flex items-center justify-center text-cp-yellow group-hover:scale-110 transition-transform">
                                                {IconComponent && <IconComponent size={28} />}
                                            </div>

                                            <h3 className="text-2xl font-black text-white uppercase tracking-tight mb-3">
                                                {session.name}
                                            </h3>

                                            <p className="text-zinc-400 text-base leading-relaxed mb-8 flex-grow">
                                                {session.description}
                                            </p>

                                            <div className="flex items-center text-cp-yellow font-bold text-sm uppercase tracking-wider group-hover:gap-2 transition-all mt-auto">
                                                Start Workout <ChevronRight size={16} />
                                            </div>
                                        </div>

                                        {/* Background Gradient */}
                                        <div className="absolute inset-0 bg-gradient-to-br from-cp-yellow/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500" />
                                    </button>
                                );
                            })}
                        </div>
                    </div>
                )}
            </main>
        </div>
    );
};

export default Skills;
