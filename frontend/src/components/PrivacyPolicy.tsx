import { Link } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { useConfig } from '../context/ConfigContext';

function SelfHostedPrivacyNotice() {
    return (
        <div className="space-y-8 text-zinc-300 leading-relaxed">
            <section>
                <h2 className="text-2xl font-bold text-white mb-4">Self-Hosted Privacy Notice</h2>
                <p>
                    This CrossPilot instance is <strong>self-hosted</strong>. It is operated by this
                    instance's administrator, not by the CrossPilot SaaS. This notice describes how
                    data is handled on this instance.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">Where Your Data Lives</h2>
                <p>
                    All application data — your account, profile, generated workouts, workout
                    history, and chat conversations with the AI coach — is stored locally in this
                    instance's <strong>SQLite or PostgreSQL database</strong>, hosted wherever the
                    instance administrator runs it. No data is sent to CrossPilot SaaS servers, and
                    this instance has no connection to <code>crosspilot.app</code>.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">Third-Party AI Provider</h2>
                <p className="mb-3">
                    To generate personalized workouts and coaching advice, workout prompts (your
                    profile data and workout requests) are sent to the <strong>AI provider
                    configured by this instance's administrator</strong> — for example Google
                    Gemini, OpenAI, or a self-hosted OpenAI-compatible endpoint such as Ollama.
                </p>
                <p>
                    No workout prompts or profile data are sent to CrossPilot SaaS servers. For
                    details on which AI provider this instance uses and how that provider handles
                    your data, contact the instance administrator.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">Who Controls Your Data</h2>
                <p>
                    The operator of this instance is the data controller for all content stored in
                    it. If you have questions about this notice, want to exercise your data rights
                    (access, correction, deletion), or want to know which AI provider is
                    configured, contact the administrator of this instance.
                </p>
            </section>
        </div>
    );
}

function HostedPrivacyPolicy() {
    return (
        <div className="space-y-8 text-zinc-300 leading-relaxed">
            <section>
                <h2 className="text-2xl font-bold text-white mb-4">1. Introduction</h2>
                <p>
                    Welcome to CrossPilot ("we," "our," or "us"). We are committed to protecting your personal information and your right to privacy. This Privacy Policy explains how we collect, use, disclose, and safeguard your information when you use our AI-powered hybrid performance coaching application.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">2. Information We Collect</h2>

                <h3 className="text-xl font-semibold text-white mt-6 mb-3">2.1 Personal Information</h3>
                <p className="mb-3">When you create an account, we collect:</p>
                <ul className="list-disc list-inside space-y-2 ml-4">
                    <li>Email address</li>
                    <li>Name</li>
                    <li>Age and gender (optional)</li>
                    <li>Fitness level and training goals</li>
                    <li>Physical limitations and injury information (optional)</li>
                </ul>

                <h3 className="text-xl font-semibold text-white mt-6 mb-3">2.2 Workout Data</h3>
                <p className="mb-3">We store:</p>
                <ul className="list-disc list-inside space-y-2 ml-4">
                    <li>Generated workout sessions</li>
                    <li>Workout completion history</li>
                    <li>Performance scores and ratings</li>
                    <li>Chat conversations with the AI coach</li>
                </ul>

                <h3 className="text-xl font-semibold text-white mt-6 mb-3">2.3 Usage Data</h3>
                <p className="mb-3">We automatically collect:</p>
                <ul className="list-disc list-inside space-y-2 ml-4">
                    <li>Device information (browser type, operating system)</li>
                    <li>Usage statistics (number of workouts generated, features used)</li>
                    <li>Rate limiting data (to enforce tier limits)</li>
                </ul>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">3. How We Use Your Information</h2>
                <p className="mb-3">We use your information to:</p>
                <ul className="list-disc list-inside space-y-2 ml-4">
                    <li>Provide and personalize AI-generated workouts</li>
                    <li>Deliver contextual coaching advice through our AI coach</li>
                    <li>Track your workout history and progress</li>
                    <li>Enforce rate limits based on your subscription tier</li>
                    <li>Improve our AI models and service quality</li>
                    <li>Send important service updates (we do not send marketing emails without consent)</li>
                    <li>Ensure security and prevent fraud</li>
                </ul>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">4. Third-Party Services</h2>
                <p className="mb-3">We use the following third-party services:</p>

                <div className="space-y-4 ml-4">
                    <div>
                        <h4 className="font-semibold text-white">AI Provider (e.g. Google Gemini)</h4>
                        <p className="text-sm text-zinc-400">AI workout generation and coaching</p>
                    </div>
                    <div>
                        <h4 className="font-semibold text-white">Cloud Hosting Provider</h4>
                        <p className="text-sm text-zinc-400">Hosting and infrastructure</p>
                    </div>
                </div>

                <p className="mt-4">
                    These services have their own privacy policies. Your workout prompts and profile data are sent to the configured AI provider to generate personalized workouts.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">5. Data Storage and Security</h2>
                <p className="mb-3">
                    Your data is stored securely in our SQL database (PostgreSQL) with industry-standard encryption. We implement appropriate technical and organizational measures to protect your personal information against unauthorized access, alteration, disclosure, or destruction.
                </p>
                <p>
                    However, no method of transmission over the internet is 100% secure. While we strive to protect your data, we cannot guarantee absolute security.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">6. Your Rights (GDPR)</h2>
                <p className="mb-3">If you are in the European Economic Area, you have the right to:</p>
                <ul className="list-disc list-inside space-y-2 ml-4">
                    <li><strong>Access:</strong> Request a copy of your personal data</li>
                    <li><strong>Rectification:</strong> Update or correct your information</li>
                    <li><strong>Erasure:</strong> Request deletion of your account and data</li>
                    <li><strong>Portability:</strong> Receive your data in a machine-readable format</li>
                    <li><strong>Objection:</strong> Object to processing of your data</li>
                    <li><strong>Restriction:</strong> Request limitation of data processing</li>
                </ul>
                <p className="mt-4">
                    To exercise these rights, please contact us at the email below.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">7. Data Retention</h2>
                <p>
                    We retain your personal information for as long as your account is active or as needed to provide services. If you delete your account, we will delete your personal data within 30 days, except where we are required to retain it for legal compliance.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">8. Children's Privacy</h2>
                <p>
                    Our service is not intended for users under 16 years of age. We do not knowingly collect personal information from children under 16. If you believe we have collected information from a child, please contact us immediately.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">9. Changes to This Policy</h2>
                <p>
                    We may update this Privacy Policy from time to time. We will notify you of significant changes by posting the new policy on this page and updating the "Last updated" date.
                </p>
            </section>

            <section>
                <h2 className="text-2xl font-bold text-white mb-4">10. Contact Us</h2>
                <p className="mb-3">
                    If you have questions about this Privacy Policy or wish to exercise your rights, please contact us at:
                </p>
                <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-6">
                    <p className="font-semibold text-white">CrossPilot</p>
                    <p className="text-zinc-400">Email: privacy@crosspilot.app</p>
                </div>
            </section>
        </div>
    );
}

function PrivacyPolicy() {
    const { config } = useConfig();
    const isSelfHosted = config?.showLandingPage === false;

    return (
        <div className="min-h-screen bg-black text-white selection:bg-cp-yellow selection:text-black">
            {/* Header */}
            <nav className="fixed top-0 w-full z-50 bg-black/80 backdrop-blur-md border-b border-white/10">
                <div className="max-w-4xl mx-auto px-6 h-20 flex items-center justify-between">
                    <Link to="/" className="flex items-center gap-2 text-zinc-400 hover:text-white transition-colors">
                        <ArrowLeft size={20} />
                        <span className="text-sm font-medium">Back to Home</span>
                    </Link>
                    <span className="text-2xl font-black tracking-tighter italic">
                        CROSS<span className="text-cp-yellow">PILOT</span>
                    </span>
                </div>
            </nav>

            {/* Content */}
            <div className="max-w-4xl mx-auto px-6 pt-32 pb-20">
                <h1 className="text-4xl md:text-5xl font-black mb-4">Privacy Policy</h1>
                <p className="text-zinc-400 mb-12">Last updated: January 29, 2026</p>

                {isSelfHosted ? <SelfHostedPrivacyNotice /> : <HostedPrivacyPolicy />}
            </div>
        </div>
    );
}

export default PrivacyPolicy;
