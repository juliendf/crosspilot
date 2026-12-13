import { useNavigate } from 'react-router-dom';
import { MAIN_WORKOUTS, ADDITIONAL_WORKOUTS } from '../data/preconfiguredWorkouts';
import { GeneratedWorkout } from '../types';
import { ChevronRight, Trophy, Dumbbell, Timer, Flame } from 'lucide-react';
import Navbar from './Navbar';

const Benchmarks = () => {
    const navigate = useNavigate();

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const handleSelectWorkout = (workout: GeneratedWorkout) => {
        navigate('/app/custom', {
            state: {
                workout,
                coachMode: true,
                pageTitle: 'Benchmark',
                pageSubtitle: 'Config'
            }
        });
    };

    const WorkoutCard = ({ workout, isMain = false }: { workout: GeneratedWorkout, isMain?: boolean }) => (
        <button
            onClick={() => handleSelectWorkout(workout)}
            className="group relative overflow-hidden text-left transition-all duration-300 hover:-translate-y-1 bg-zinc-900 border border-zinc-800 hover:border-cp-yellow/50 rounded-2xl p-6"
        >
            <div className="relative z-10">
                <div className="flex justify-between items-start mb-4">
                    <div className={`rounded-lg flex items-center justify-center transition-colors ${isMain ? 'w-12 h-12 bg-zinc-800 text-white group-hover:bg-cp-yellow group-hover:text-black' : 'w-10 h-10 bg-zinc-800 text-zinc-400'}`}>
                        {isMain ? <Trophy size={24} /> : <Dumbbell size={20} />}
                    </div>
                    <div className="px-3 py-1 rounded-full text-xs font-bold tracking-wider uppercase bg-zinc-800 text-zinc-300">
                        {workout.timerConfig.type.replace('_', ' ')}
                    </div>
                </div>

                <h3 className="font-black uppercase tracking-tight mb-2 text-2xl text-white">
                    {workout.title}
                </h3>

                <p className="line-clamp-2 mb-6 text-zinc-400 text-sm">
                    {workout.coachNotes}
                </p>

                <div className="flex items-center text-cp-yellow font-bold text-sm uppercase tracking-wider group-hover:gap-2 transition-all">
                    Start Workout <ChevronRight size={16} />
                </div>
            </div>

            {/* Background Gradient Effect */}
            <div className="absolute inset-0 bg-gradient-to-br from-cp-yellow/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-500" />
        </button>
    );

    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
            <Navbar onLogout={handleLogout} />

            <main className="max-w-7xl mx-auto px-4 md:px-6">
                {/* Hero Section */}
                <header className="mb-12">
                    <h1 className="text-3xl md:text-5xl font-black tracking-tighter mb-2 text-white uppercase italic">
                        Select Your <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">Battle</span>
                    </h1>
                    <p className="text-zinc-400 text-lg">
                        Choose from official Hyrox race simulations or specialized benchmark workouts to test your limits.
                    </p>
                </header>

                {/* Main Workouts */}
                <section className="mb-16">
                    <div className="flex items-center gap-3 mb-8">
                        <Flame className="text-cp-yellow" size={24} />
                        <h2 className="text-2xl font-bold text-white uppercase tracking-wide">Main Events</h2>
                    </div>
                    <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
                        {MAIN_WORKOUTS.map((workout, index) => (
                            <WorkoutCard key={index} workout={workout} isMain={true} />
                        ))}
                    </div>
                </section>

                {/* Additional Workouts */}
                <section>
                    <div className="flex items-center gap-3 mb-8">
                        <Timer className="text-zinc-500" size={24} />
                        <h2 className="text-2xl font-bold text-zinc-300 uppercase tracking-wide">Benchmarks & Qualifiers</h2>
                    </div>
                    <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-4">
                        {ADDITIONAL_WORKOUTS.map((workout, index) => (
                            <WorkoutCard key={index} workout={workout} />
                        ))}
                    </div>
                </section>
            </main>
        </div>
    );
};

export default Benchmarks;
