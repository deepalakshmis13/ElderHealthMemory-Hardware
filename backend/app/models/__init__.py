from app.models.alert import Alert
from app.models.audit_log import AuditLog
from app.models.auth_session import AuthSession
from app.models.device import Device, DeviceEvent
from app.models.dose import AdherenceEvent, DoseRecord
from app.models.invitation import Invitation
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.patient_membership import PatientMembership
from app.models.prescription import Prescription, PrescriptionExtraction
from app.models.schedule import Schedule
from app.models.user import User
from app.models.voice import VoiceRecording
from app.models.wellbeing import JournalEntry, MoodCheckin, WellbeingActivity, WellbeingFlag

DOCUMENT_MODELS = [
    User, PatientMembership, AuthSession, Patient, Invitation, AuditLog,
    Medication, Schedule, DoseRecord, AdherenceEvent, Alert,
    Device, DeviceEvent,
    Prescription, PrescriptionExtraction,
    VoiceRecording,
    MoodCheckin, JournalEntry, WellbeingActivity, WellbeingFlag,
]

__all__ = [
    "AdherenceEvent", "Alert", "AuditLog", "AuthSession", "Device", "DeviceEvent", "DoseRecord", "Invitation",
    "Medication", "Patient", "PatientMembership", "Prescription", "PrescriptionExtraction", "Schedule", "User", "VoiceRecording",
    "MoodCheckin", "JournalEntry", "WellbeingActivity", "WellbeingFlag", "DOCUMENT_MODELS",
]
