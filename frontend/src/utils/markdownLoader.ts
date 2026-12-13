import { GeneratedWorkout, TimerType } from '../types';

export const parseMarkdownWorkout = (markdown: string): GeneratedWorkout & { category: 'main' | 'additional' } => {
    const frontmatterRegex = /^---\n([\s\S]*?)\n---\n([\s\S]*)$/;
    const match = markdown.match(frontmatterRegex);

    if (!match) {
        throw new Error('Invalid markdown format: Missing frontmatter');
    }

    const frontmatterRaw = match[1];
    const content = match[2];

    const frontmatter: Record<string, string> = {};
    frontmatterRaw.split('\n').forEach(line => {
        const [key, ...valueParts] = line.split(':');
        if (key && valueParts.length > 0) {
            let value = valueParts.join(':').trim();
            // Remove quotes if present
            if (value.startsWith('"') && value.endsWith('"')) {
                value = value.slice(1, -1);
            }
            frontmatter[key.trim()] = value;
        }
    });

    return {
        title: frontmatter.title,
        category: frontmatter.category as 'main' | 'additional',
        markdownContent: content.trim(),
        timerConfig: {
            type: frontmatter.type as TimerType,
            durationMinutes: frontmatter.durationMinutes ? parseInt(frontmatter.durationMinutes) : undefined,
        },
        coachNotes: frontmatter.coachNotes,
    };
};
