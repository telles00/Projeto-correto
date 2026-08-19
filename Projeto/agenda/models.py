from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

APPOINTMENT_DURATION = timedelta(minutes=30)
def is_within_availability(doctor, start_dt):
    """Returns True if the doctor has no defined windows (unrestricted),
    or if start_dt through start_dt+duration fits inside one of their windows."""
    windows = doctor.availability.filter(weekday=start_dt.weekday())
    if not doctor.availability.exists():
        return True
    end_dt = start_dt + APPOINTMENT_DURATION
    start_t, end_t = start_dt.time(), end_dt.time()
    return windows.filter(start_time__lte=start_t, end_time__gte=end_t).exists()


class User(AbstractUser):
    class Role(models.TextChoices):
        PATIENT = "patient", "Patient"
        DOCTOR = "doctor", "Doctor"

    class Convenio(models.TextChoices):
        UNIMED = "unimed", "Unimed Integral Nacional"
        BRADESCO = "bradesco", "Bradesco Saúde"
        PARTICULAR = "particular", "Particular"

    role = models.CharField(max_length=10, choices=Role.choices)
    phone = models.CharField(max_length=20, blank=True)
    cpf = models.CharField(max_length=14, blank=True, unique=True, null=True)
    convenio = models.CharField(max_length=20, choices=Convenio.choices, blank=True)
    is_active_patient = models.BooleanField(default=True)
    
class DoctorProfile(models.Model):
    user = models.OneToOneField(
        User, on_delete=models.CASCADE,
        limit_choices_to={"role": "doctor"},
        related_name="doctor_profile",
    )
    specialty = models.CharField(max_length=100)
    bio = models.TextField(blank=True)

    def __str__(self):
        return f"Dr. {self.user.get_full_name() or self.user.username}"

class Appointment(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        RESCHEDULED = "rescheduled", "Rescheduled"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"

    class AppointmentType(models.TextChoices):
        GENERAL = "general", "Consulta Geral"
        RETURN = "return", "Retorno"
        EXAM = "exam", "Exame"
        PROCEDURE = "procedure", "Procedimento"


    patient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="appointments"
    )
    doctor = models.ForeignKey(
        DoctorProfile, on_delete=models.CASCADE, related_name="appointments"
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED)
    reason = models.CharField(max_length=255, blank=True)
    appointment_type = models.CharField(max_length=20, choices=AppointmentType.choices, default=AppointmentType.GENERAL)
    cancellation_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_time"]
        constraints = [
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F("start_time")), name="end_after_start"),
        ]

    def __str__(self):
        return f"{self.patient} with {self.doctor} at {self.start_time}"

    def is_upcoming(self):
        return self.start_time > timezone.now() and self.status in (
            self.Status.SCHEDULED, self.Status.RESCHEDULED
        )

    def can_be_modified(self):
        return self.is_upcoming() and (self.start_time - timezone.now()).total_seconds() > 86400


class AppointmentHistory(models.Model):
    appointment = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name="history")
    action = models.CharField(max_length=20)  # "booked", "rescheduled", "cancelled", "completed"
    old_start_time = models.DateTimeField(null=True, blank=True)
    new_start_time = models.DateTimeField(null=True, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    changed_at = models.DateTimeField(auto_now_add=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-changed_at"]


class DoctorAvailability(models.Model):
    class Weekday(models.IntegerChoices):
        MONDAY = 0, "Segunda-feira"
        TUESDAY = 1, "Terça-feira"
        WEDNESDAY = 2, "Quarta-feira"
        THURSDAY = 3, "Quinta-feira"
        FRIDAY = 4, "Sexta-feira"
        SATURDAY = 5, "Sábado"
        SUNDAY = 6, "Domingo"

    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="availability")
    weekday = models.IntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        ordering = ["weekday", "start_time"]
        constraints = [
            models.CheckConstraint(condition=models.Q(end_time__gt=models.F("start_time")), name="availability_end_after_start"),
        ]

    def __str__(self):
        return f"{self.doctor} — {self.get_weekday_display()} {self.start_time}–{self.end_time}"