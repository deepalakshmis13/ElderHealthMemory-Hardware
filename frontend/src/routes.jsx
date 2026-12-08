import {
  AudioLines, Cpu, FileText, HeartPulse, History, LayoutGrid, Mic, Pill, ScanLine, UsersRound,
} from 'lucide-react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { useAuth } from './auth/AuthContext';
import ProtectedRoute from './auth/ProtectedRoute';
import { homeFor } from './auth/roles';
import { FullPageSpinner } from './components/Spinner';
import AppLayout from './layouts/AppLayout';
import { Workspace } from './layouts/PatientWorkspace';
import Login from './pages/auth/Login';
import Register from './pages/auth/Register';
import CaretakerDashboard from './pages/caretaker/Dashboard';
import NewPatient from './pages/caretaker/NewPatient';
import Devices, { PatientDevices } from './pages/caretaker/Devices';
import Medications from './pages/caretaker/Medications';
import Patients from './pages/caretaker/Patients';
import { CareTeamTab, DoseHistoryTab } from './pages/caretaker/PatientTabs';
import Prescriptions from './pages/caretaker/Prescriptions';
import PatientDetail from './pages/caretaker/PatientDetail';
import GuardianDashboard from './pages/guardian/Dashboard';
import GuardianPatientView, { GuardianMedicines } from './pages/guardian/PatientView';
import PatientHome from './pages/patient/Home';
import {
  BreathingPage, FamilyVoicePage, JournalPage, MessagePage, MoodPage, PatientCareTeam, PatientHistory,
  PatientMedicines, PatientProfilePage, PatientSchedule,
} from './pages/patient/Pages';
import PatientWellbeing from './pages/patient/Wellbeing';
import AcceptInvite from './pages/shared/AcceptInvite';
import AccountPage from './pages/shared/AccountPage';
import AlertsPage from './pages/shared/AlertsPage';
import PatientHub from './pages/shared/PatientHub';
import VoiceReminders from './pages/shared/VoiceReminders';
import WellbeingOverview from './pages/shared/WellbeingOverview';
import Forbidden from './pages/Forbidden';
import NotFound from './pages/NotFound';

const manages = (p) => p.my_access.can_manage;
const perm = (...keys) => (p) => keys.some((k) => p.my_access.permissions[k]);

// Secondary navigation inside one patient (paths relative to the patient's base URL).
const CARETAKER_TABS = [
  { path: '', label: 'Overview', icon: LayoutGrid },
  { path: 'medications', label: 'Medicines', icon: Pill },
  { path: 'prescriptions', label: 'Prescriptions', icon: FileText, show: manages },
  { path: 'doses', label: 'Dose History', icon: History },
  { path: 'wellbeing', label: 'Wellbeing', icon: HeartPulse, show: manages },
  { path: 'voice', label: 'Voice Reminders', icon: AudioLines, show: manages },
  { path: 'devices', label: 'Devices', icon: Cpu, show: manages },
  { path: 'care-team', label: 'Care Team', icon: UsersRound, show: manages },
];

const GUARDIAN_TABS = [
  { path: '', label: 'Overview', icon: LayoutGrid },
  { path: 'medicines', label: 'Medicines', icon: Pill, show: perm('view_medications', 'view_adherence') },
  { path: 'wellbeing', label: 'Wellbeing', icon: HeartPulse, show: perm('view_mood', 'view_journal') },
  { path: 'voice', label: 'Voice Messages', icon: Mic, show: perm('record_voice') },
];

function RootRedirect() {
  const { status, user } = useAuth();
  if (status === 'loading') return <FullPageSpinner />;
  return <Navigate to={status === 'authenticated' ? homeFor(user.account_type) : '/login'} replace />;
}

export default function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<RootRedirect />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forbidden" element={<Forbidden />} />

      <Route element={<ProtectedRoute roles={['caretaker']} />}>
        <Route element={<AppLayout />}>
          <Route path="/caretaker" element={<CaretakerDashboard />} />
          <Route path="/caretaker/patients" element={<Patients />} />
          <Route path="/caretaker/patients/new" element={<NewPatient />} />
          <Route path="/caretaker/medicines" element={
            <PatientHub icon={Pill} title="Medicines & Schedules" path="medications"
              subtitle="Medicines, dose times and today’s doses for each patient." />} />
          <Route path="/caretaker/prescriptions" element={
            <PatientHub icon={ScanLine} title="Prescription Scanner" path="prescriptions" allowed={manages}
              subtitle="Upload a prescription and get medicine-name suggestions you confirm yourself."
              noneText="Only the managing caretaker can use prescriptions." />} />
          <Route path="/caretaker/wellbeing" element={
            <PatientHub icon={HeartPulse} title="Wellbeing" path="wellbeing" allowed={manages}
              subtitle="Mood check-ins, shared journal entries and gentle prompts for attention."
              noneText="You do not manage any patients." />} />
          <Route path="/caretaker/voice" element={
            <PatientHub icon={AudioLines} title="Family Voice Reminders" path="voice" allowed={manages}
              subtitle="Record, approve and assign family voice messages for the reminder device."
              noneText="You do not manage any patients." />} />
          <Route path="/caretaker/care-team" element={
            <PatientHub icon={UsersRound} title="Care Team" path="care-team" allowed={manages}
              subtitle="Invite family members, link the patient’s own account and set permissions."
              noneText="You do not manage any patients." />} />
          <Route path="/caretaker/devices" element={<Devices />} />
          <Route path="/caretaker/alerts" element={<AlertsPage />} />
          <Route path="/caretaker/settings" element={<AccountPage title="Settings" />} />
          <Route path="/caretaker/patients/:patientId" element={
            <Workspace base={(id) => `/caretaker/patients/${id}`} rootCrumb={{ label: 'Patients', to: '/caretaker/patients' }}
              tabs={CARETAKER_TABS} switcherFilter={manages} />}>
            <Route index element={<PatientDetail />} />
            <Route path="medications" element={<Medications />} />
            <Route path="prescriptions" element={<Prescriptions />} />
            <Route path="doses" element={<DoseHistoryTab />} />
            <Route path="wellbeing" element={<WellbeingOverview />} />
            <Route path="voice" element={<VoiceReminders />} />
            <Route path="devices" element={<PatientDevices />} />
            <Route path="care-team" element={<CareTeamTab />} />
          </Route>
        </Route>
      </Route>
      <Route element={<ProtectedRoute roles={['guardian']} />}>
        <Route element={<AppLayout />}>
          <Route path="/guardian" element={<GuardianDashboard />} />
          <Route path="/guardian/patients" element={
            <PatientHub icon={UsersRound} title="Linked Patients" path="" subtitle="Family members whose care team you belong to." />} />
          <Route path="/guardian/medicines" element={
            <PatientHub icon={Pill} title="Medicines & Adherence" path="medicines" allowed={perm('view_medications', 'view_adherence')}
              subtitle="Medicines and doses, as shared with you by the caretaker."
              noneText="The caretaker has not shared medicines with you yet." />} />
          <Route path="/guardian/wellbeing" element={
            <PatientHub icon={HeartPulse} title="Wellbeing Updates" path="wellbeing" allowed={perm('view_mood', 'view_journal')}
              subtitle="Mood check-ins and journal entries the patient chose to share."
              noneText="You do not have permission to see wellbeing updates." />} />
          <Route path="/guardian/voice" element={
            <PatientHub icon={Mic} title="Record Voice Messages" path="voice" allowed={perm('record_voice')}
              subtitle="Record a short message that plays on the reminder device at medicine time."
              noneText="The caretaker has not allowed you to record voice messages yet." />} />
          <Route path="/guardian/alerts" element={<AlertsPage />} />
          <Route path="/guardian/profile" element={<AccountPage title="My Profile" />} />
          <Route path="/guardian/patients/:patientId" element={
            <Workspace base={(id) => `/guardian/patients/${id}`} rootCrumb={{ label: 'Linked Patients', to: '/guardian/patients' }}
              tabs={GUARDIAN_TABS} switcherFilter={() => true} />}>
            <Route index element={<GuardianPatientView />} />
            <Route path="medicines" element={<GuardianMedicines />} />
            <Route path="wellbeing" element={<WellbeingOverview />} />
            <Route path="voice" element={<VoiceReminders />} />
          </Route>
        </Route>
      </Route>
      <Route element={<ProtectedRoute roles={['patient']} />}>
        <Route element={<AppLayout />}>
          <Route path="/patient" element={<PatientHome />} />
          <Route path="/patient/medicines" element={<PatientMedicines />} />
          <Route path="/patient/schedule" element={<PatientSchedule />} />
          <Route path="/patient/history" element={<PatientHistory />} />
          <Route path="/patient/mood" element={<MoodPage />} />
          <Route path="/patient/journal" element={<JournalPage />} />
          <Route path="/patient/breathing" element={<BreathingPage />} />
          <Route path="/patient/message" element={<MessagePage />} />
          <Route path="/patient/voice-messages" element={<FamilyVoicePage />} />
          <Route path="/patient/care-team" element={<PatientCareTeam />} />
          <Route path="/patient/profile" element={<PatientProfilePage />} />
          <Route path="/patient/wellbeing" element={<PatientWellbeing />} />
        </Route>
      </Route>
      {/* Any signed-in account; the backend checks the invitation belongs to it. */}
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route path="/invite" element={<AcceptInvite />} />
        </Route>
      </Route>

      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
