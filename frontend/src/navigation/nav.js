import {
  AudioLines, Bell, CalendarClock, Cpu, HeartHandshake, HeartPulse, History, House, LayoutDashboard,
  MessageCircleHeart, Mic, NotebookPen, Pill, ScanLine, Settings, Smile, Sun, UserRound, Users, UsersRound, Wind,
} from 'lucide-react';

/**
 * Sidebar navigation per role. Each item: { to, label, icon, end?, badge?, when? }.
 * `badge: 'alerts'` shows the unread alert count; `when(ctx)` hides an item the
 * user has no permission for (ctx.patients = GET /api/patients). Sign out is
 * added by the layout under ACCOUNT for every role.
 */
export const NAV = {
  caretaker: [
    { section: 'Workspace', items: [{ to: '/caretaker', label: 'Overview', icon: LayoutDashboard, end: true }] },
    {
      section: 'Care management',
      items: [
        { to: '/caretaker/patients', label: 'Patients', icon: Users },
        { to: '/caretaker/medicines', label: 'Medicines & Schedules', icon: Pill },
        { to: '/caretaker/prescriptions', label: 'Prescription Scanner', icon: ScanLine },
      ],
    },
    {
      section: 'Wellbeing & safety',
      items: [
        { to: '/caretaker/wellbeing', label: 'Wellbeing', icon: HeartPulse },
        { to: '/caretaker/alerts', label: 'Alerts & Notifications', icon: Bell, badge: 'alerts' },
      ],
    },
    {
      section: 'Connected care',
      items: [
        { to: '/caretaker/voice', label: 'Family Voice Reminders', icon: AudioLines },
        { to: '/caretaker/devices', label: 'Devices', icon: Cpu },
      ],
    },
    {
      section: 'Account',
      items: [
        { to: '/caretaker/care-team', label: 'Care Team', icon: UsersRound },
        { to: '/caretaker/settings', label: 'Settings', icon: Settings },
      ],
    },
  ],
  patient: [
    { section: 'My home', items: [{ to: '/patient', label: 'Home', icon: House, end: true }] },
    {
      section: 'My health',
      items: [
        { to: '/patient/medicines', label: 'My Medicines', icon: Pill },
        { to: '/patient/schedule', label: 'Today’s Schedule', icon: CalendarClock },
        { to: '/patient/history', label: 'Dose History', icon: History },
      ],
    },
    {
      section: 'My wellbeing',
      items: [
        { to: '/patient/mood', label: 'Mood Check-in', icon: Smile },
        { to: '/patient/journal', label: 'Journal & Voice Notes', icon: NotebookPen },
        { to: '/patient/breathing', label: 'Breathing Exercises', icon: Wind },
        { to: '/patient/message', label: 'Daily Positive Message', icon: Sun },
      ],
    },
    {
      section: 'My family',
      items: [
        { to: '/patient/voice-messages', label: 'Family Voice Messages', icon: MessageCircleHeart },
        { to: '/patient/care-team', label: 'My Care Team', icon: HeartHandshake },
      ],
    },
    { section: 'Account', items: [{ to: '/patient/profile', label: 'My Profile', icon: UserRound }] },
  ],
  guardian: [
    {
      section: 'Overview',
      items: [
        { to: '/guardian', label: 'Home', icon: House, end: true },
        { to: '/guardian/patients', label: 'Linked Patients', icon: Users },
      ],
    },
    {
      section: 'Health updates',
      items: [
        { to: '/guardian/medicines', label: 'Medicines & Adherence', icon: Pill },
        {
          to: '/guardian/wellbeing', label: 'Wellbeing Updates', icon: HeartPulse,
          when: ({ patients }) => patients.some((p) => p.my_access.permissions.view_mood || p.my_access.permissions.view_journal),
        },
      ],
    },
    {
      section: 'Family connection',
      items: [
        { to: '/guardian/voice', label: 'Record Voice Messages', icon: Mic },
        { to: '/guardian/alerts', label: 'Notifications', icon: Bell, badge: 'alerts' },
      ],
    },
    { section: 'Account', items: [{ to: '/guardian/profile', label: 'My Profile', icon: UserRound }] },
  ],
};

/** Where the header's profile menu points for each role. */
export const PROFILE_PATH = { caretaker: '/caretaker/settings', guardian: '/guardian/profile', patient: '/patient/profile' };
