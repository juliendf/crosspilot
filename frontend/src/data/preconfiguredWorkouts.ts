import { GeneratedWorkout } from '../types';
import { parseMarkdownWorkout } from '../utils/markdownLoader';

// Load all markdown files from the workouts directory
const workoutFiles = import.meta.glob('./workouts/*.md', { query: '?raw', import: 'default', eager: true });

const parsedWorkouts = Object.values(workoutFiles).map((content) => {
    return parseMarkdownWorkout(content as string);
});

export const MAIN_WORKOUTS: GeneratedWorkout[] = parsedWorkouts.filter(w => w.category === 'main');
export const ADDITIONAL_WORKOUTS: GeneratedWorkout[] = parsedWorkouts.filter(w => w.category === 'additional');
